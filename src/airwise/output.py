"""⑧ Output：Evidence、模板回答、LLM 解釋與引用檢查。

原則（CLAUDE.md）：
- LLM 只把「已決定好的結果」轉成自然語言，不能自己產生 AQI 數值、等級或建議。
- LLM 文字必須通過 `citation_check`，失敗就改用模板回答（`template_answer`）。
- 每個回答都附 Evidence 與免責聲明（由程式附加，不經 LLM）。
"""
from __future__ import annotations

import os
import re

DISCLAIMER = "本回答依環境部 AQI 活動建議與模型預測產生，不能取代醫療專業意見；若有不適請諮詢醫師。"
GROUP_ZH = {"general": "一般民眾", "sensitive": "敏感族群", "student": "學生"}
_NUM = re.compile(r"\d+(?:\.\d+)?")


def _f(x: float) -> str:
    return f"{x:.0f}"


def build_evidence(ctx: dict) -> dict:
    """把一次決策用到的資料整理成可追溯的 Evidence（全部來自 tools/forecast/rules，不含 LLM 輸出）。"""
    p, rec, rule_src = ctx["prediction"], ctx["recommendation"], ctx.get("rule_source", "")
    ev = {
        "station": p.station, "station_distance_note": ctx.get("station_note", ""),
        "data_time": p.data_time.strftime("%Y-%m-%d %H:%M"),
        "target_time": p.target_time.strftime("%Y-%m-%d %H:%M"),
        "current_aqi": _f(p.current_aqi), "forecast_aqi": _f(p.aqi), "lo": _f(p.lo), "hi": _f(p.hi),
        "alpha": p.alpha, "model": p.model,
        "level_id": rec.rule.level_id, "level_name": rec.rule.level_name,
        "used_aqi": _f(rec.used_aqi), "used_upper_bound": rec.used_upper_bound,
        "rule_id": rec.rule.rule_id, "advice": rec.rule.advice, "action": rec.rule.action,
        "rule_verified": rec.rule.verified, "rule_source": rule_src,
        "references": ctx.get("references", []), "group": ctx["group"], "weather": ctx.get("weather"), "alternatives": rec.alternatives,
    }
    return ev


def facts_text(ev: dict, slots: dict, include_rules: bool = True) -> str:
    """交給 LLM 的唯一事實來源；引用檢查也以此文字內出現的數字為準。"""
    lines = [
        f"使用者族群：{GROUP_ZH.get(ev['group'], ev['group'])}",
        f"活動：{slots.get('activity', '')}（強度 {slots.get('intensity', '')}）" + (f"，約 {slots['duration_min']} 分鐘" if slots.get('duration_min') else '') + f"；時間：{slots.get('time_text', '')}",
        f"測站：{ev['station']}；資料時間：{ev['data_time']}；目標時間：{ev['target_time']}",
        f"目前 AQI：{ev['current_aqi']}；預測 AQI：{ev['forecast_aqi']}"
        f"（{int((1 - ev['alpha']) * 100)}% 區間 {ev['lo']}–{ev['hi']}）；預測方法：{ev['model']}",
        f"決策採用 AQI：{ev['used_aqi']}" + ("（敏感族群預防原則：採區間上界）" if ev["used_upper_bound"] else ""),
    ]
    if include_rules:
        lines += [f"等級：{ev['level_name']}；規則 ID：{ev['rule_id']}", f"官方活動建議（原文）：{ev['advice']}"]
    if ev.get("weather"):
        w = ev["weather"]
        lines.append(f"氣象署預報：氣溫 {w.get('temp')}°C、降雨機率 {w.get('rain_prob')}%")
    for a in ev["alternatives"]:
        lines.append(f"替代時段：{a['slot']}，預測 AQI {_f(a['aqi'])}（{a['level_name']}，規則 {a['rule_id']}）")
    return "\n".join(lines)


def template_answer(ev: dict, slots: dict) -> str:
    """不經 LLM 的確定性回答；引用檢查失敗或 LLM 失敗時使用。"""
    group = GROUP_ZH.get(ev["group"], ev["group"])
    s = [f"【結論】{group}在 {ev['target_time']} 於{ev['station']}測站附近{slots.get('activity', '活動')}："
         f"預測 AQI {ev['forecast_aqi']}（{int((1 - ev['alpha']) * 100)}% 區間 {ev['lo']}–{ev['hi']}），"
         f"採用等級「{ev['level_name']}」。"]
    if ev["used_upper_bound"]:
        s.append(f"因屬敏感族群且預測上界跨到較高等級，依預防原則以區間上界 AQI {ev['used_aqi']} 判斷等級。")
    s.append(f"【官方建議】{ev['advice']}")
    if ev["alternatives"]:
        s.append("【替代時段】" + "；".join(
            f"{a['slot']}（預測 AQI {_f(a['aqi'])}，{a['level_name']}）" for a in ev["alternatives"]))
    return "\n".join(s)


def evidence_block(ev: dict) -> str:
    lines = [f"- 測站：{ev['station']}　資料時間：{ev['data_time']}（目前 AQI {ev['current_aqi']}）",
             f"- 預測：{ev['target_time']} AQI {ev['forecast_aqi']}，區間 {ev['lo']}–{ev['hi']}（方法：{ev['model']}）",
             f"- 規則 ID：{ev['rule_id']}{'' if ev['rule_verified'] else '（尚未核對官方原文）'}",
             f"- 文件來源：{ev['rule_source'] or '環境部 AQI 活動建議'}"]
    if ev.get("references"):
        lines.append("- 檢索到的官方指引段落：" + "、".join(r["id"] for r in ev["references"]))
    if ev.get("station_distance_note"):
        lines.append(f"- 備註：{ev['station_distance_note']}")
    return "\n".join(lines)


def citation_check(text: str, ev: dict, facts: str) -> tuple[bool, list[str]]:
    """檢查 LLM 文字：(1) 數字都出現在事實文字內；(2) 只引用本次的規則 ID；(3) 有提到等級與規則 ID。"""
    problems = []
    allowed = {float(n) for n in _NUM.findall(facts)}  # 以數值比較，"07"="7"、"10.0"="10"
    extra = sorted({n for n in _NUM.findall(text) if float(n) not in allowed})
    if extra:
        problems.append(f"出現事實文字沒有的數字：{extra}")
    ids = set(re.findall(r"R-L\d-[a-z]+", text))
    ok_ids = {ev["rule_id"]} | {a["rule_id"] for a in ev["alternatives"]}  # 替代時段各有自己的規則，也是工具產生的
    if ids - ok_ids:
        problems.append(f"引用了非本次決策的規則：{sorted(ids - ok_ids)}")
    if ev["rule_id"] not in text:
        problems.append("沒有引用規則 ID")
    if ev["level_name"] not in text:
        problems.append("沒有提到 AQI 等級名稱")
    other = [lv for lv in ("良好", "普通", "非常不健康", "危害", "對所有族群不健康", "對敏感族群不健康")
             if lv != ev["level_name"] and lv in text and lv not in ev["level_name"]
             and not any(lv in a["level_name"] for a in ev["alternatives"])]
    if other:
        problems.append(f"提到非本次等級的名稱：{other}")
    return (not problems), problems


SYSTEM = ("你是空氣品質健康顧問。只能根據使用者提供的【事實】回答，用繁體中文、3–6 句。"
          "規則：1) 不得自行產生任何 AQI 數值、等級或建議，所有數字必須與事實完全相同；「預測 AQI」只能寫預測值，「決策採用 AQI」要說明是預防原則採用的區間上界，不可把它說成預測值；"
          "2) 必須明確寫出等級名稱與規則 ID（例如 R-L3-sensitive）；3) 官方建議要忠實轉述，不可加減或加入用藥、診斷建議；"
          "4) 有替代時段就簡述；不要用「良好」「普通」等 AQI 等級詞描述天氣或其他事物；5) 不要寫免責聲明（系統會附加）。")


SYSTEM_NO_RULES = ("你是空氣品質健康顧問。根據使用者提供的【事實】（AQI 預測值與區間）與你對台灣 AQI 活動建議的了解，"
                   "用繁體中文 3–6 句回答是否適合活動。所有 AQI 數字必須與事實完全相同，不要自編數值；不要寫免責聲明。")


def llm_text(facts: str, question: str, model: str | None = None) -> str:
    from openai import OpenAI
    from dotenv import load_dotenv
    load_dotenv()
    client = OpenAI()
    resp = client.chat.completions.create(
        model=model or os.getenv("OPENAI_MODEL", "gpt-4.1-mini"), temperature=0,
        messages=[{"role": "system", "content": SYSTEM if "規則 ID" in facts else SYSTEM_NO_RULES},
                  {"role": "user", "content": f"使用者問題：{question}\n\n【事實】\n{facts}"}])
    return resp.choices[0].message.content.strip()


def explain(ev: dict, slots: dict, question: str, llm=llm_text, use_llm: bool = True,
            check: bool = True, include_rules: bool = True) -> dict:
    """回傳 {text, mode}；mode = llm | template（含原因）。"""
    facts = facts_text(ev, slots, include_rules)
    check = check and include_rules  # 沒有規則時無從檢查規則 ID
    mode, body = "template", None
    if use_llm:
        try:
            cand = llm(facts, question)
            ok, problems = citation_check(cand, ev, facts) if check else (True, [])
            if ok:
                body, mode = cand, "llm"
            else:
                mode = "template（引用檢查失敗：" + "；".join(problems) + "）"
        except Exception as e:  # LLM 不可用也要能回答
            mode = f"template（LLM 失敗：{type(e).__name__}）"
    body = body or template_answer(ev, slots)
    return {"text": f"{body}\n\n【依據】\n{evidence_block(ev)}\n\n{DISCLAIMER}", "mode": mode}
