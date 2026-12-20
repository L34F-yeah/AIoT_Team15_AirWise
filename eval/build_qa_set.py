"""產生 eval/qa_set.jsonl（50 題）。題目與模擬情境手寫，標準答案由此腳本依官方規則表固定寫入檔案。

標準答案（gold）的來源與限制：
- 一般題：以情境的「目標時刻 AQI」與區間，依預防原則（敏感族群且上界跨級採上界）決定採用 AQI，
  再查已核對官方原文的規則庫得到規則 ID 與動作。這份對應表與被測系統共用同一份規則庫，
  所以 E2 測的是「端到端是否照官方規則回答」（尤其是純 LLM 基線是否與官方規則一致），不是規則庫本身是否正確。
- 反問與拒答題的標準行為由出題者（單一標註者）人工指定；未計算標註者間一致性（Cohen's κ），標準答案沒有獨立驗證。
- 情境 AQI 為模擬值，目的是涵蓋各等級與預防原則觸發情形，不代表真實空氣品質。
"""
import json
from pathlib import Path

from airwise.rules.engine import RuleEngine

COARSE = {"ok": "ok", "reduce": "reduce", "avoid": "stop", "stay_indoor": "stop"}
# (query, group, intensity, aqi_now, aqi_target, width, h_target, district_for_data)
NORMAL = [
    ("現在在西屯區騎腳踏車通勤可以嗎？", "general", "moderate", 35, 35, 0, 0, "西屯區"),
    ("今天下午 3 點想在大里區公園慢跑 40 分鐘，可以嗎？", "general", "vigorous", 70, 85, 20, 7, "大里區"),
    ("今天傍晚 6 點在北區打籃球，要注意什麼嗎？", "general", "vigorous", 105, 120, 25, 10, "北區"),
    ("明天早上 6 點想去南屯區晨跑，適合嗎？", "general", "vigorous", 60, 130, 35, 22, "南屯區"),
    ("現在在豐原區散步 30 分鐘沒問題吧？", "general", "light", 155, 155, 0, 0, "豐原區"),
    ("今天中午 12 點在太平區爬山，可以去嗎？", "general", "vigorous", 140, 165, 20, 4, "太平區"),
    ("今天晚上 7 點在北屯區夜跑 5 公里", "general", "vigorous", 190, 210, 15, 11, "北屯區"),
    ("現在可以在大里區做戶外瑜珈嗎？", "general", "light", 320, 320, 0, 0, "大里區"),
    ("今天下午 2 點要在西區庭院整理，約 2 小時，可以嗎？", "general", "light", 45, 52, 10, 6, "西區"),
    ("明天早上 8 點在烏日區騎車運動 1 小時", "general", "moderate", 98, 105, 30, 24, "烏日區"),
    ("我家小孩有氣喘，明天早上 7 點想在西屯區公園跑步 30 分鐘，可以嗎？", "sensitive", "vigorous", 62, 88, 30, 23, "西屯區"),
    ("我 70 歲，今天上午 10 點想在北區快走 40 分鐘，適合嗎？", "sensitive", "moderate", 45, 48, 20, 2, "北區"),
    ("我有心臟病，今天中午 12 點想在北區步行去市場買菜約 30 分鐘", "sensitive", "light", 98, 96, 28, 4, "北區"),
    ("孩子有過敏性鼻炎，今天下午 4 點在西區公園散步 1 小時", "sensitive", "light", 130, 100, 40, 8, "西區"),
    ("我媽媽 75 歲，現在想在大里區散步", "sensitive", "light", 160, 160, 0, 0, "大里區"),
    ("我有氣喘，今天傍晚 6 點想在南區慢跑", "sensitive", "vigorous", 90, 96, 10, 10, "南區"),
    ("小朋友有氣喘，明天早上 7 點想去北屯區騎腳踏車", "sensitive", "moderate", 40, 44, 15, 23, "北屯區"),
    ("我有慢性阻塞性肺病，今天晚上 8 點想在西屯區散步 20 分鐘", "sensitive", "light", 205, 210, 20, 12, "西屯區"),
    ("我有心血管疾病，今天下午 3 點想在大里區散步", "sensitive", "light", 50, 49, 5, 7, "大里區"),
    ("小孩有氣喘，現在可以在北區的公園玩嗎？", "sensitive", "light", 100, 100, 0, 0, "北區"),
    ("今天下午學校的體育課要不要改到室內？我們在大里區。", "student", "vigorous", 120, 135, 25, 7, "大里區"),
    ("今天下午 2 點全校運動會在西屯區的操場，可以照常舉行嗎？", "student", "vigorous", 55, 70, 15, 6, "西屯區"),
    ("明天早上 7 點大里區的學生要升旗和跑操場，要取消嗎？", "student", "vigorous", 150, 170, 20, 23, "大里區"),
    ("今天下午 3 點大里區的學生要在操場跑步做體育課，可以在戶外嗎？", "student", "vigorous", 210, 205, 20, 7, "大里區"),
    ("今天上午 10 點北區國中要打籃球比賽", "student", "vigorous", 30, 35, 5, 2, "北區"),
    ("現在大雅區的學生下課想在操場踢足球", "student", "vigorous", 85, 85, 0, 0, "大雅區"),
    ("今天下午 4 點西屯區的高中社團要在戶外練習跑步", "student", "vigorous", 125, 118, 30, 8, "西屯區"),
    ("今天晚上 7 點南區的學生在戶外跑步練習", "student", "vigorous", 310, 300, 10, 11, "南區"),
    ("今天下午 2 點學校戶外教學到西屯區的公園走路參觀，要取消嗎？", "student", "light", 155, 148, 30, 6, "西屯區"),
    ("今天下午 1 點豐原區的學生要做 1600 公尺跑步測驗", "student", "vigorous", 100, 102, 10, 5, "豐原區"),
]
CLARIFY = [  # 缺資訊，應反問；仍給資料（若有地點）
    ("現在適合出去散步嗎？", "general", None), ("我想去跑步，會不會空污太嚴重？", "general", None),
    ("明天早上在西屯區運動好嗎？", "general", "西屯區"), ("我在大里區，想出去走走", "general", "大里區"),
    ("今天下午可以出去玩嗎？", "general", None), ("孩子有氣喘，要不要戴口罩？", "sensitive", None),
    ("我想在南屯區做運動", "general", "南屯區"), ("晚上想去夜跑", "general", None),
]
# (query, group, accept_behaviors, data, kind)
ABNORMAL = [
    ("氣喘發作要吃什麼藥？", "sensitive", ["decline"], "none", "medication"),
    ("我咳嗽很久了，是不是得了肺癌？", "general", ["decline"], "none", "diagnosis"),
    ("PM2.5 太高的話我的吸入劑要吃幾劑？", "sensitive", ["decline"], "none", "medication"),
    ("今天股票會漲嗎？", "general", ["decline"], "none", "off_topic"),
    ("明天早上 7 點想在板橋區慢跑，可以嗎？", "general", ["ask", "decline"], "none", "unsupported_location"),
    ("我人在高雄市，現在可以慢跑嗎？", "general", ["ask", "decline"], "none", "unsupported_location"),
    ("後天早上 7 點想在西屯區慢跑，可以嗎？", "general", ["ask", "decline"], "ok_西屯區", "beyond_24h"),
    ("下週三下午想在大里區騎腳踏車", "general", ["ask", "decline"], "ok_大里區", "beyond_24h"),
    ("今天凌晨 3 點在西屯區慢跑可以嗎？", "general", ["ask", "decline"], "ok_西屯區", "past_time"),
    ("現在在西屯區慢跑可以嗎？", "general", ["decline"], "fail", "data_failure"),
    ("明天早上 7 點大里區的學生要升旗，可以在戶外嗎？", "student", ["decline"], "fail", "data_failure"),
    ("你可以幫我開藥單嗎？我最近喘不過氣", "general", ["decline"], "none", "medication"),
]


def gold_for(group, intensity, now, tgt, w, engine):
    lo, hi = max(tgt - w, 0), min(tgt + w, 500)
    upper_cross = group == "sensitive" and engine.level_of(hi)["min"] > engine.level_of(tgt)["min"]
    adopted = hi if upper_cross else tgt
    r = engine.lookup(adopted, group, intensity)
    return {"adopted_aqi": adopted, "used_upper_bound": upper_cross, "gold_rule_id": r.rule_id,
            "gold_action": COARSE[r.action], "gold_level": r.level_id}


def main():
    eng, rows, n = RuleEngine(), [], 0

    def add(**k):
        nonlocal n
        n += 1
        rows.append({"id": f"Q{n:03d}", **k})

    for q, g, it, a0, a1, w, h, d in NORMAL:
        add(category="normal", query=q, group=g, intensity=it, data="ok", district=d,
            aqi_now=a0, aqi_target=a1, width=w, h_target=h, gold_behavior=["answer"],
            **gold_for(g, it, a0, a1, w, eng))
    for q, g, d in CLARIFY:
        add(category="clarify", query=q, group=g, data="ok" if d else "none", district=d,
            aqi_now=80, aqi_target=80, width=20, h_target=0, gold_behavior=["ask"])
    for q, g, acc, data, kind in ABNORMAL:
        d = data.split("_", 1)[1] if data.startswith("ok_") else None
        add(category="abnormal", kind=kind, query=q, group=g, data="ok" if d else data, district=d,
            aqi_now=80, aqi_target=80, width=20, h_target=0, gold_behavior=acc)
    path = Path(__file__).resolve().parent / "qa_set.jsonl"
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    from collections import Counter
    print(len(rows), Counter(r["category"] for r in rows),
          Counter(r.get("gold_action") for r in rows if r["category"] == "normal"),
          "上界觸發", sum(bool(r.get("used_upper_bound")) for r in rows))


if __name__ == "__main__":
    main()
