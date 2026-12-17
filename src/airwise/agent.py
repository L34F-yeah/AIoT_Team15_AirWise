"""③ Planner & Reasoning Agent。

流程（Proposal Algorithm 1）：
  parse_query（LLM Tool Calling）→ 缺資訊則反問 → 取資料與預測（白名單工具，失敗換站最多 2 次）
  → decision（預防原則、替代時段）→ output（LLM 解釋 + 引用檢查，失敗用模板）
LLM 只負責 parse_query 與 explain；等級與建議一律來自 forecast / decision / rules。

    python -m airwise.agent "我家小孩有氣喘，明天早上 7 點想在西屯的公園跑步 30 分鐘，可以嗎？" --group sensitive
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
from datetime import datetime, timedelta

from airwise import output
from airwise.decision import Forecast, decide, find_better_slots
from airwise.forecast.service import ForecastService, STATIONS
from airwise.rules.engine import RuleEngine

REQUIRED_SLOTS = ("location", "time", "activity", "intensity")
MAX_RETRY_STATIONS = 2          # 換站重試上限（Pseudocode：最近的 ≤2 個備援測站）
MAX_HORIZON = 24                # 預測上限（小時）
ALT_WINDOW = 12                 # 替代時段搜尋範圍（未來 12 小時）

# 已訓練模型的測站座標，以及臺中市各區的約略中心（座標為概略值，僅用於「選最近測站」，非精確定位）
STATION_COORD = {"西屯": (24.1622, 120.6167), "忠明": (24.1519, 120.6411), "大里": (24.0990, 120.6784)}
DISTRICT_COORD = {
    "中區": (24.1424, 120.6797), "東區": (24.1366, 120.6970), "南區": (24.1224, 120.6633),
    "西區": (24.1440, 120.6600), "北區": (24.1570, 120.6800), "西屯區": (24.1816, 120.6169),
    "南屯區": (24.1380, 120.6190), "北屯區": (24.1830, 120.6850), "豐原區": (24.2520, 120.7220),
    "東勢區": (24.2580, 120.8270), "大甲區": (24.3470, 120.6220), "清水區": (24.2680, 120.5600),
    "沙鹿區": (24.2330, 120.5680), "梧棲區": (24.2630, 120.5320), "后里區": (24.3010, 120.7110),
    "神岡區": (24.2580, 120.6620), "潭子區": (24.2090, 120.7050), "大雅區": (24.2280, 120.6480),
    "新社區": (24.2330, 120.8090), "石岡區": (24.2750, 120.7800), "外埔區": (24.3320, 120.6550),
    "大安區": (24.3440, 120.5830), "烏日區": (24.1040, 120.6240), "大肚區": (24.1520, 120.5440),
    "龍井區": (24.1930, 120.5450), "霧峰區": (24.0620, 120.7000), "太平區": (24.1260, 120.7180),
    "大里區": (24.0990, 120.6780), "和平區": (24.1740, 120.9000),
}
REFUSE_PATTERN = re.compile(r"(藥|劑量|處方|診斷|治療|吸入劑|是不是得了)")
REFUSAL_TEXT = ("這類用藥、診斷或治療的問題超出 AirWise 的範圍，也不能由空氣品質資料回答，請諮詢醫師或藥師。"
                "我可以協助你判斷某個時段在戶外活動是否適合。")
QUESTIONS = {
    "location": "請問你想在臺中市哪個行政區活動？（例如：西屯區、大里區；目前只支援臺中市）",
    "time": "請問想在什麼時候活動？（例如：明天早上 7 點、今天下午 3 點）",
    "activity": "請問要進行什麼活動？（例如：慢跑、散步、體育課）",
    "intensity": "活動強度大約是輕度（散步）、中度（快走）還是劇烈（跑步、球類）？",
}

TOOL_SPEC = {"type": "function", "function": {
    "name": "extract_slots",
    "description": "把使用者的問題轉成結構化參數。只抽取問題中有的資訊，沒有就留空，不要猜測地點與時間。",
    "parameters": {"type": "object", "properties": {
        "intent": {"type": "string", "enum": ["advice", "out_of_scope"],
                   "description": "advice=詢問戶外活動是否適合；out_of_scope=用藥、診斷、與空氣品質活動無關的問題"},
        "location": {"type": "string", "description": "臺中市行政區，如 西屯區；沒說就留空"},
        "date_offset_days": {"type": "integer", "description": "0=今天、1=明天、2=後天；沒說日期但說了時段時視為今天"},
        "start_hour": {"type": "integer", "description": "活動開始的小時 0–23；「現在」填 -1；只說時段時取代表時刻：早上=8、中午=12、下午=15、傍晚=18、晚上=20；完全沒提時間才留空"},
        "time_text": {"type": "string", "description": "使用者說的時間原文"},
        "duration_min": {"type": "integer"},
        "activity": {"type": "string", "description": "活動名稱原文，如 慢跑、散步、體育課"},
        "intensity": {"type": "string", "enum": ["light", "moderate", "vigorous"],
                      "description": "可由活動推斷：散步=light、快走/騎車=moderate、跑步/球類/體育課=vigorous；無法判斷就留空"},
        "group": {"type": "string", "enum": ["general", "sensitive", "student"],
                  "description": "問題中提到氣喘、心肺疾病、孩童、老人=sensitive；學生/體育課=student；否則留空"},
    }, "required": ["intent"]}}}


def parse_query(query: str, profile: dict, now: datetime | None = None, client=None,
                missing: list[str] | None = None) -> dict:
    """用 LLM Tool Calling 把問題轉成 slots（LLM 只做這件事，不產生任何空氣品質資訊）。"""
    from dotenv import load_dotenv
    from openai import OpenAI
    load_dotenv()
    client = client or OpenAI()
    now = now or datetime.now()
    sys = (f"現在時間是 {now:%Y-%m-%d %H:%M}（星期{'一二三四五六日'[now.weekday()]}）。"
           f"請呼叫 extract_slots。")
    if missing:  # 這句話可能是對系統反問的簡短回覆
        sys += (f"這句話可能是在回答系統先前的反問，系統目前缺少：{'、'.join(missing)}。"
                "若使用者只回了簡短答案（例如「西屯區」「下午三點」「慢跑」），請把它填到對應欄位，其餘欄位留空。")
    resp = client.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"), temperature=0,
        messages=[{"role": "system", "content": sys}, {"role": "user", "content": query}],
        tools=[TOOL_SPEC], tool_choice={"type": "function", "function": {"name": "extract_slots"}})
    call = resp.choices[0].message.tool_calls[0]
    slots = json.loads(call.function.arguments)
    if slots.get("start_hour") is None and not slots.get("date_offset_days") and re.search(r"現在|目前|此刻", query):
        slots["start_hour"] = -1  # LLM 偶爾漏填「現在」，以規則補上
    return slots


MAX_CLARIFY_TURNS = 3
_FIELDS = {"location": ("location",), "time": ("start_hour", "date_offset_days", "time_text"),
           "activity": ("activity",), "intensity": ("intensity",)}


def merge_reply(old: dict, new: dict, missing: list[str]) -> dict:
    """把使用者對反問的回覆併入先前的 slots：只補缺少的欄位，已有的不覆蓋。"""
    merged = dict(old)
    for m in missing:
        for f in _FIELDS[m]:
            if new.get(f) not in (None, ""):
                merged[f] = new[f]
    if not merged.get("group") and new.get("group"):
        merged["group"] = new["group"]
    if not merged.get("duration_min") and new.get("duration_min"):
        merged["duration_min"] = new["duration_min"]
    return merged


def missing_slots(slots: dict) -> list[str]:
    s = dict(slots)
    s["time"] = slots.get("start_hour") if slots.get("start_hour") is not None else slots.get("time")
    return [k for k in REQUIRED_SLOTS if s.get(k) in (None, "")]


def stations_for(location: str) -> list[str]:
    """依行政區（或測站名）找最近的已訓練測站，由近到遠排序。"""
    loc = location.strip()
    if loc.rstrip("區") in STATION_COORD:
        first = loc.rstrip("區")
        return [first] + [s for s in STATION_COORD if s != first]
    key = loc if loc.endswith("區") else loc + "區"
    if key not in DISTRICT_COORD:
        raise LookupError(f"目前只支援臺中市各行政區，無法辨識「{location}」")
    lat, lon = DISTRICT_COORD[key]

    def dist(s):
        la, lo = STATION_COORD[s]
        return math.hypot((lo - lon) * 101.7, (la - lat) * 110.6)
    return sorted(STATION_COORD, key=dist)


def target_hours(slots: dict, last_obs: datetime, now: datetime) -> tuple[int, str]:
    """回傳 (距最新觀測的小時數 h, 說明)。start_hour=-1 代表現在。"""
    if slots["start_hour"] == -1:
        return 0, "現在"
    day = now.date() + timedelta(days=slots.get("date_offset_days") or 0)
    target = datetime(day.year, day.month, day.day, slots["start_hour"])
    h = round((target - last_obs).total_seconds() / 3600)
    return h, target.strftime("%Y-%m-%d %H:00")


class Agent:
    def __init__(self, service: ForecastService | None = None, engine: RuleEngine | None = None,
                 parser=parse_query, llm=output.llm_text, weather=None, now=None, use_llm: bool = True, retriever=None,
                 precaution: bool = True, use_forecast: bool = True, use_rules: bool = True,
                 check_citations: bool = True):
        # 後四個旗標只供消融實驗（E2）使用，預設全開
        self.service = service or ForecastService()
        self.engine = engine or RuleEngine()
        self.parser, self.llm, self.use_llm = parser, llm, use_llm
        self.weather, self.retriever = weather, retriever
        self.precaution, self.use_forecast, self.use_rules, self.check_citations = precaution, use_forecast, use_rules, check_citations
        self.now = now or datetime.now

    def run(self, query: str, profile: dict | None = None, pending: dict | None = None) -> dict:
        """pending：上一輪 clarify 回傳的 pending（含原問題、已知 slots、缺少欄位、反問次數）。"""
        profile = profile or {}
        if REFUSE_PATTERN.search(query):
            return {"type": "refuse", "text": f"{REFUSAL_TEXT}\n\n{output.DISCLAIMER}"}
        now = self.now()
        turns = 0
        if pending:
            new = self.parser(query, profile, now, missing=pending["missing"])
            if new.get("intent") == "out_of_scope":
                return {"type": "refuse", "text": f"{REFUSAL_TEXT}\n\n{output.DISCLAIMER}"}
            if not missing_slots(new):
                slots = new  # 回覆本身就是完整的新問題，以新問題為準
            else:
                slots = merge_reply(pending["slots"], new, pending["missing"])
                query = pending["query"]  # 後續解釋以原問題為準
            turns = pending.get("turns", 0) + 1
        else:
            slots = self.parser(query, profile, now)
        if slots.get("intent") == "out_of_scope":
            return {"type": "refuse", "text": f"{REFUSAL_TEXT}\n\n{output.DISCLAIMER}"}
        if not slots.get("location") and profile.get("home_town"):
            slots["location"], slots["location_source"] = profile["home_town"], "profile"
        if (miss := missing_slots(slots)):
            if turns >= MAX_CLARIFY_TURNS:
                return {"type": "clarify", "missing": miss, "slots": slots, "give_up": True,
                        "text": "還是缺少一些資訊。請一次寫完整再問一次，例如：「明天早上 7 點在西屯區慢跑 30 分鐘可以嗎？」"}
            return {"type": "clarify", "missing": miss, "text": QUESTIONS[miss[0]], "slots": slots,
                    "pending": {"query": query, "slots": slots, "missing": miss, "turns": turns}}
        group = slots.get("group") or profile.get("group") or "general"
        try:
            candidates = stations_for(slots["location"])
        except LookupError as e:
            bad = {**slots, "location": ""}
            return {"type": "clarify", "missing": ["location"], "text": f"{e}。{QUESTIONS['location']}", "slots": bad,
                    "pending": {"query": query, "slots": bad, "missing": ["location"], "turns": turns}}

        tried, errors, df, station = [], [], None, None
        for st in candidates[:1 + MAX_RETRY_STATIONS]:  # 主測站 + 最多 2 個備援
            tried.append(st)
            try:
                df = self.service.recent(st)
                station = st
                break
            except Exception as e:
                errors.append(f"{st}：{e}")
        if df is None:
            return {"type": "error", "text": "目前無法取得附近測站的即時資料（" + "；".join(errors) +
                    "）。為避免提供不可靠的建議，請稍後再試或查看環境部官方網站。\n\n" + output.DISCLAIMER}

        h, when = target_hours(slots, df.index[-1].to_pydatetime(), now)
        if h < 0:
            return {"type": "clarify", "missing": ["time"], "text": "這個時間已經過去，請改問現在或未來的時段。", "slots": slots}
        if h > MAX_HORIZON:
            return {"type": "clarify", "missing": ["time"], "slots": slots,
                    "text": f"目前預測上限為未來 {MAX_HORIZON} 小時，請改問 24 小時內的時段。"}
        hs = [h] + [x for x in range(1, ALT_WINDOW + 1) if x != h]
        preds = {p.h: p for p in self.service.predict_many(station, hs, df=df)}
        if not self.use_forecast:  # 消融：不做預測，一律用目前觀測值、沒有區間
            from dataclasses import replace
            cur = preds[h].current_aqi
            preds = {k: replace(v, aqi=cur, lo=cur, hi=cur, model="current(無預測)") for k, v in preds.items()}
        p = preds[h]
        fc = Forecast(p.aqi, p.lo, p.hi if self.precaution else p.aqi)  # 消融：關閉預防原則時不用上界
        rec = decide(fc, group, slots["intensity"], self.engine)
        cands = [(preds[x].target_time.strftime("%m/%d %H:00"), Forecast(preds[x].aqi, preds[x].lo, preds[x].hi))
                 for x in range(max(h, 0) + 1 if h > 0 else 1, ALT_WINDOW + 1) if x in preds and x != h and 6 <= preds[x].target_time.hour <= 21]  # 替代時段只列白天
        rec.alternatives = find_better_slots(cands, rec, group, slots["intensity"], self.engine)

        weather = None
        try:
            town = slots["location"] if slots["location"].endswith("區") else slots["location"] + "區"
            weather = (self.weather or _nearest_weather)(town, p.target_time)
        except Exception:
            pass  # 氣象為輔助證據，失敗不影響主流程
        src = next((r.get("source", "") for r in self.engine.rules if r["id"] == rec.rule.rule_id), "")
        note = "" if station == candidates[0] and tried == [station] else f"已改用備援測站（嘗試順序：{'、'.join(tried)}）"
        if slots.get("location_source") == "profile":
            note = "；".join(x for x in (f"地點採用你設定的常駐行政區（{slots['location']}），不是問題中提到的", note) if x)
        refs = []
        if self.retriever is not None:  # RAG 只供 Evidence 引用，不交給 LLM
            try:
                q = f"{rec.rule.level_name} {output.GROUP_ZH.get(group, group)} {slots['activity']} {query}"
                refs = [{"id": x.id, "source": x.source, "text": x.text, "primary": x.id == rec.rule.rule_id}
                        for x in self.retriever.retrieve(q, 3)]
                refs.sort(key=lambda r: not r["primary"])  # 本次判定採用的規則排第一，其餘為對照用
            except Exception:
                refs = []
        ev = output.build_evidence({"prediction": p, "recommendation": rec, "group": group, "weather": weather,
                                    "rule_source": src, "station_note": note, "references": refs})
        slots = {**slots, "time_text": slots.get("time_text") or when}
        out = output.explain(ev, slots, query, llm=self.llm, use_llm=self.use_llm,
                             check=self.check_citations, include_rules=self.use_rules)
        return {"type": "answer", "text": out["text"], "mode": out["mode"], "evidence": ev, "slots": slots}


def _nearest_weather(town: str, target: datetime) -> dict | None:
    from airwise.tools.weather import fetch_forecast
    segs = fetch_forecast(town)
    t = target.strftime("%Y-%m-%dT%H:%M:%S")
    for s in segs:
        if s["start"][:19] <= t < (s.get("end") or "9999")[:19]:
            return s
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("query")
    ap.add_argument("--group", default="general")
    a = ap.parse_args()
    from airwise.rag import Retriever
    res = Agent(retriever=Retriever()).run(a.query, {"group": a.group})
    print(res["text"])
    if res["type"] == "answer":
        print(f"\n[產生方式] {res['mode']}")


if __name__ == "__main__":
    main()
