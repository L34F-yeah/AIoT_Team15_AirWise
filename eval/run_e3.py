"""E3：LLM 盲評（取代原提案的線上問卷）。

A = AirWise 完整回答（含建議、預測區間、Evidence）。
B = App 風格回答：只有目前 AQI、等級與官方健康影響一句話（模擬「環境即時通」類 App，非真實截圖）。
評審模型 ≠ 產生回答的模型，temperature 0；每題 A/B 位置互換各評一次。

重要限制（結果解讀必讀）：
1. 這是 LLM 評審，不是真人偏好；
2. 情境的 AQI 為「模擬值」（涵蓋 L1–L5 各等級），不是模型的實際預測，目的是讓各等級都被測到；
   因此本實驗只比較「回答形式與內容」，不能用來說明預測準確度（那是 E1）；
3. AirWise 回答較長且含依據，LLM 評審可能偏好較長回答。

    python eval/run_e3.py [--judge gpt-4.1]
"""
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from openai import OpenAI

from airwise import output
from airwise.agent import Agent
from airwise.forecast.service import Prediction
from airwise.rules.engine import RuleEngine

load_dotenv(".env")
HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
NOW = datetime(2026, 12, 17, 9, 0)   # 固定「現在」，讓「明天」「今天下午」可重現
ORIGIN = datetime(2026, 12, 17, 8, 0)


class SimService:
    """模擬測站：目前 AQI 與目標時刻 AQI 由情境指定，中間線性內插；區間為 ±width。"""

    def __init__(self, sc: dict, hours_target: int | None = None):
        self.sc = sc

    def recent(self, st):
        return pd.DataFrame({"aqi": [float(self.sc["aqi_now"])]}, index=pd.DatetimeIndex([ORIGIN]))

    def predict_many(self, st, hours, df=None):
        a0, a1, w = self.sc["aqi_now"], self.sc["aqi_target"], self.sc["width"]
        out = []
        for h in hours:
            a = a0 + (a1 - a0) * min(h, 24) / 24 if h > 0 else a0
            ww = w if h > 0 else 0
            t = pd.Timestamp(ORIGIN) + pd.Timedelta(hours=h)
            out.append(Prediction(st, h, a, max(a - ww, 0), a + ww, "simulated", 0.1, ORIGIN, t.to_pydatetime(), a0))
        return out


def app_style_answer(aqi_now: float, engine: RuleEngine) -> str:
    lv = engine.level_of(aqi_now)
    return f"目前 AQI：{aqi_now:.0f}\n空氣品質：{lv['name']}\n{lv['health_impact']}"


JUDGE_SYS = ("你是公正的評審。使用者問了一個空氣品質與戶外活動的問題，下面是兩份回答（回答 1、回答 2）。"
             "請站在提問者的立場評估：哪一份更能幫你決定要不要活動。只輸出 JSON："
             '{"preferred": "1"|"2"|"tie", "decision_confidence_1": 1-5, "decision_confidence_2": 1-5, '
             '"clarity_1": 1-5, "clarity_2": 1-5, "reason": "一句話理由"}。'
             "decision_confidence = 讀完後你有多大信心做出決定；clarity = 資訊是否清楚好懂。")


def judge(client, model: str, question: str, first: str, second: str) -> dict:
    r = client.chat.completions.create(
        model=model, temperature=0, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": JUDGE_SYS},
                  {"role": "user", "content": f"問題：{question}\n\n=== 回答 1 ===\n{first}\n\n=== 回答 2 ===\n{second}"}])
    return json.loads(r.choices[0].message.content)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default="gpt-4.1")
    a = ap.parse_args()
    gen_model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    if a.judge == gen_model:
        raise SystemExit("評審模型必須與產生回答的模型不同")
    client, engine = OpenAI(), RuleEngine()
    scenarios = [json.loads(l) for l in open(HERE / "e3_scenarios.jsonl", encoding="utf-8") if l.strip()]
    rows = []
    for sc in scenarios:
        ag = Agent(service=SimService(sc), now=lambda: NOW, weather=lambda t, d: None)
        res = ag.run(sc["query"], {"group": sc["group"]})
        if res["type"] != "answer":
            print(f"{sc['id']}: agent 回傳 {res['type']}，略過：{res['text'][:40]}")
            continue
        A, B = res["text"], app_style_answer(sc["aqi_now"], engine)
        for order in ("AB", "BA"):
            first, second = (A, B) if order == "AB" else (B, A)
            j = judge(client, a.judge, sc["query"], first, second)
            pick = {"1": order[0], "2": order[1], "tie": "tie"}.get(str(j["preferred"]), "tie")
            sw = (lambda k: j[f"{k}_1"] if order == "AB" else j[f"{k}_2"], lambda k: j[f"{k}_2"] if order == "AB" else j[f"{k}_1"])
            rows.append({"id": sc["id"], "group": sc["group"], "level": res["evidence"]["level_id"], "order": order,
                         "pick": pick, "pick_position": j["preferred"], "conf_A": sw[0]("decision_confidence"),
                         "conf_B": sw[1]("decision_confidence"), "clarity_A": sw[0]("clarity"),
                         "clarity_B": sw[1]("clarity"), "reason": j["reason"], "airwise_mode": res["mode"],
                         "len_A": len(A), "len_B": len(B)})
        print(f"{sc['id']} 完成（{res['mode'][:20]}）")
    df = pd.DataFrame(rows)
    OUT.mkdir(exist_ok=True)
    df.to_csv(OUT / "e3.csv", index=False, encoding="utf-8-sig")

    piv = df.pivot(index="id", columns="order", values="pick")
    consistent = (piv["AB"] == piv["BA"])
    n = len(piv)
    meta = {"generator_model": gen_model, "judge_model": a.judge, "temperature": 0, "n_scenarios": n,
            "run_at": time.strftime("%Y-%m-%d %H:%M:%S"), "fixed_now": str(NOW)}
    pref = df["pick"].value_counts(normalize=True).to_dict()
    pos_first = float((df["pick_position"].astype(str) == "1").mean())
    md = [f"# E3 LLM 盲評結果（腳本自動產生）\n",
          f"產生回答：{gen_model}；評審：{a.judge}（temperature 0）；情境 {n} 題 × 位置互換 2 次 = {len(df)} 次評分。",
          "**這是 LLM 評審，不是真人偏好；情境 AQI 為模擬值。** 詳見 `eval/run_e3.py` 檔頭限制。\n",
          "| 指標 | 數值 |", "| --- | --- |",
          f"| 偏好 AirWise（A） | {pref.get('A', 0):.1%} |", f"| 偏好 App 風格（B） | {pref.get('B', 0):.1%} |",
          f"| 平手 | {pref.get('tie', 0):.1%} |",
          f"| 兩種位置順序結論一致的題數 | {int(consistent.sum())}/{n}（{consistent.mean():.1%}） |",
          f"| 選「回答 1」的比例（位置偏誤，無偏應約 50%） | {pos_first:.1%} |",
          f"| 決策信心（1–5）A / B | {df.conf_A.mean():.2f} / {df.conf_B.mean():.2f} |",
          f"| 資訊清楚度（1–5）A / B | {df.clarity_A.mean():.2f} / {df.clarity_B.mean():.2f} |",
          f"| 平均字數 A / B | {df.len_A.mean():.0f} / {df.len_B.mean():.0f} |",
          f"| AirWise 回答經 LLM 且通過引用檢查 | {(df.drop_duplicates('id').airwise_mode == 'llm').sum()}/{n} |", "",
          "## 依 AQI 等級分組（偏好 AirWise 的比例）\n", "| 等級 | 偏好 A | 次數 |\n| --- | --- | --- |\n" + "\n".join(
              f"| {lv} | {(g['pick'] == 'A').mean():.0%} | {len(g)} |" for lv, g in df.groupby("level"))]
    (OUT / "e3_summary.md").write_text("\n".join(md), encoding="utf-8")
    (OUT / "e3_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
