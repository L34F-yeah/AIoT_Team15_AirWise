"""E1 預測實驗：滾動原點回測，比較 Persistence、前一日同時段、XGBoost（與加氣象的離線對照）。

    python eval/run_e1.py                       # 西屯、忠明、大里；1/6/12/24 小時
    python eval/run_e1.py --stations 西屯 --horizons 6

資料切分（依「目標時刻」切，避免標籤洩漏）：
    訓練   2023-01-01 ~ 2024-10-31
    校準   2024-11-01 ~ 2024-12-31   （split conformal 的校準集，不參與訓練）
    測試   2025-01-01 ~ 2025-12-31
所有模型在同一批測試列上評估（y、現在的 AQI、前一日同時段皆非缺值）。
輸出：eval/results/e1.csv（逐測站×時距×模型×α）、e1_summary.md、e1_meta.json
"""
from __future__ import annotations

import argparse
import json
import platform
import time
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
import xgboost
from sklearn.metrics import f1_score

from airwise.forecast import (Persistence, PreviousDay, XGBForecaster, aqi_level,
                              conformal_quantile, interval, load_station, make_xy)
from airwise.forecast.models import XGB_PARAMS

OUT = Path(__file__).resolve().parent / "results"
TRAIN_END, CAL_START, CAL_END = "2024-10-31 23:00", "2024-11-01", "2024-12-31 23:00"
TEST_START, TEST_END = "2025-01-01", "2025-12-31 23:00"
TRAIN_START = "2023-01-01"
ALPHAS = (0.05, 0.1, 0.2)


def evaluate_station(station: str, horizons, rows: list[dict]) -> None:
    df = load_station(station)
    df_met = load_station(station, with_met=True)
    for h in horizons:
        X, y, tt = make_xy(df, h)
        Xm, _, _ = make_xy(df_met, h, with_met=True)
        common = y.notna() & X["aqi"].notna() & X["aqi_prevday"].notna()
        tr = common & (tt >= TRAIN_START) & (tt <= TRAIN_END)
        ca = common & (tt >= CAL_START) & (tt <= CAL_END)
        te = common & (tt >= TEST_START) & (tt <= TEST_END)
        models = {"persistence": (Persistence(), X), "prev_day": (PreviousDay(), X),
                  "xgb": (XGBForecaster("xgb"), X), "xgb_met": (XGBForecaster("xgb_met"), Xm)}
        for name, (model, feats) in models.items():
            model.fit(feats[tr], y[tr])
            p_cal, p_te = model.predict(feats[ca]), model.predict(feats[te])
            y_cal, y_te = y[ca].to_numpy(), y[te].to_numpy()
            lv_te, lv_hat = aqi_level(y_te), aqi_level(p_te)
            mae, rmse = float(np.mean(np.abs(y_te - p_te))), float(np.sqrt(np.mean((y_te - p_te) ** 2)))
            f1 = float(f1_score(lv_te, lv_hat, average="macro", zero_division=0))
            acc = float(np.mean(lv_te == lv_hat))
            under_noprec = float(np.mean(lv_te > lv_hat))  # 不採預防原則時的低估警示率
            for a in ALPHAS:
                q = conformal_quantile(np.abs(y_cal - p_cal), a)
                lo, hi = interval(p_te, q)
                lv_star = aqi_level(hi)  # 敏感族群的預防等級 L* = L(ŷ+q)
                rows.append(dict(
                    station=station, horizon=h, model=name, alpha=a, n_train=int(tr.sum()),
                    n_cal=int(ca.sum()), n_test=int(te.sum()), mae=mae, rmse=rmse, f1_macro=f1,
                    level_acc=acc, q=q, coverage=float(np.mean((y_te >= lo) & (y_te <= hi))),
                    width=float(np.mean(hi - lo)),
                    under_warn_precaution=float(np.mean(lv_te > lv_star)),
                    over_warn_precaution=float(np.mean(lv_star > lv_te)),
                    under_warn_no_precaution=under_noprec))
        print(f"  {station} h={h:>2}: train {int(tr.sum())}, cal {int(ca.sum())}, test {int(te.sum())}", flush=True)


def summarize(res: pd.DataFrame) -> str:
    pooled = res.groupby(["horizon", "model", "alpha"], as_index=False).mean(numeric_only=True)
    lines = ["# E1 預測實驗結果（腳本自動產生，數字皆為實測）\n",
             f"測站：{', '.join(sorted(res.station.unique()))}；測試期 2025 全年；數值為各測站平均。"
             " `xgb_met` 加入氣象觀測，無法即時取得，僅離線對照，不用於 agent。\n"]
    p = pooled[pooled.alpha == 0.1]
    lines += ["## 點預測誤差（AQI）\n", "| 時距 | 模型 | MAE | RMSE | 等級 Macro-F1 | 等級準確率 |", "|---|---|---|---|---|---|"]
    for _, r in p.sort_values(["horizon", "model"]).iterrows():
        lines.append(f"| {int(r.horizon)}h | {r.model} | {r.mae:.2f} | {r.rmse:.2f} | {r.f1_macro:.3f} | {r.level_acc:.3f} |")
    lines += ["\n## XGBoost 相對 Persistence 的改善（正值為誤差下降）\n",
              "| 時距 | MAE 改善 | RMSE 改善 | 達成目標（≥10%） |", "|---|---|---|---|"]
    for h, g in p.groupby("horizon"):
        b, x = g[g.model == "persistence"].iloc[0], g[g.model == "xgb"].iloc[0]
        im, ir = (b.mae - x.mae) / b.mae * 100, (b.rmse - x.rmse) / b.rmse * 100
        goal = "（目標僅適用 6–24h）" if h < 6 else ("是" if min(im, ir) >= 10 else "否")
        lines.append(f"| {int(h)}h | {im:+.1f}% | {ir:+.1f}% | {goal} |")
    lines += ["\n## 區間與預防原則（α 為 conformal 錯誤率；理論覆蓋率 1−α）\n",
              "| 時距 | 模型 | α | 覆蓋率 | 平均區間寬 | 低估警示率（預防） | 低估警示率（不預防） | 過度警示率（預防） |",
              "|---|---|---|---|---|---|---|---|"]
    for _, r in pooled[pooled.model.isin(["persistence", "xgb"])].sort_values(["horizon", "model", "alpha"]).iterrows():
        lines.append(f"| {int(r.horizon)}h | {r.model} | {r.alpha} | {r.coverage:.3f} | {r.width:.1f} | "
                     f"{r.under_warn_precaution:.3f} | {r.under_warn_no_precaution:.3f} | {r.over_warn_precaution:.3f} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stations", nargs="+", default=["西屯", "忠明", "大里"])
    ap.add_argument("--horizons", nargs="+", type=int, default=[1, 6, 12, 24])
    a = ap.parse_args()
    t0, rows = time.time(), []
    for s in a.stations:
        evaluate_station(s, a.horizons, rows)
    res = pd.DataFrame(rows)
    OUT.mkdir(exist_ok=True)
    res.to_csv(OUT / "e1.csv", index=False)
    (OUT / "e1_summary.md").write_text(summarize(res), encoding="utf-8")
    (OUT / "e1_meta.json").write_text(json.dumps({
        "split": dict(train=[TRAIN_START, TRAIN_END], calibration=[CAL_START, CAL_END], test=[TEST_START, TEST_END]),
        "alphas": ALPHAS, "horizons": a.horizons, "stations": a.stations, "xgb_params": XGB_PARAMS,
        "versions": dict(python=platform.python_version(), xgboost=xgboost.__version__,
                         sklearn=sklearn.__version__, pandas=pd.__version__, numpy=np.__version__),
        "runtime_seconds": round(time.time() - t0, 1)}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"完成，耗時 {time.time() - t0:.0f} 秒 → {OUT}")


if __name__ == "__main__":
    main()
