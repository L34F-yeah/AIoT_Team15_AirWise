"""⑤ 線上預測服務：訓練並儲存各時距模型，推論時用測站最近的逐時資料預測 t+h 的 AQI 與 conformal 區間。

依 E1 結果（DESIGN §11）決定：h ≤ 11 用 Persistence（XGBoost 在短時距較差、區間覆蓋也不足），
h ≥ 12 用 XGBoost（訓練時距格點 12/18/24，推論取最近格點）。此選擇為看完 E1 後所做，文件已註明。

部署訓練與 E1 不同：E1 為了評估而固定切分；部署模型用「最近 180 天」當校準集、之前全部當訓練集。

    python -m airwise.forecast.service --train           # 訓練並存到 data/models/
    python -m airwise.forecast.service --predict 西屯 --hours 3
"""
from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import requests
from dotenv import load_dotenv

from airwise.forecast.features import (_clean, add_horizon_features, build_features, load_station)
from airwise.forecast.models import XGBForecaster, conformal_quantile
from airwise.tools.history import API_BASE, to_aqi_hourly

load_dotenv()
MODEL_DIR = Path(__file__).resolve().parents[3] / "data" / "models"
STATIONS = ["西屯", "忠明", "大里"]
XGB_GRID = (12, 18, 24)
PERSISTENCE_MAX_H = 11
CAL_DAYS = 180
MAX_STALE_HOURS = 3  # 最新有效 AQI 距今超過此時數視為資料過期
DEFAULT_ALPHA = 0.1
RECENT_ROWS = 120    # lag 48 + 滾動 24 小時所需


@dataclass
class Prediction:
    station: str
    h: int
    aqi: float
    lo: float
    hi: float
    model: str
    alpha: float
    data_time: datetime  # 最後一筆有效觀測時間（origin）
    target_time: datetime
    current_aqi: float


def _grid_h(h: int) -> int:
    return min(XGB_GRID, key=lambda g: (abs(g - h), g))


def train_station(station: str, model_dir: Path = MODEL_DIR) -> dict:
    df = load_station(station)
    df = df[df["aqi"].notna()]
    cal_start = df.index.max() - pd.Timedelta(days=CAL_DAYS)
    meta = {"station": station, "cal_start": str(cal_start), "data_end": str(df.index.max()),
            "persistence_q": {}, "xgb": {}}
    for h in range(1, PERSISTENCE_MAX_H + 1):  # Persistence 的校準殘差
        res = (df["aqi"].shift(-h) - df["aqi"]).abs()
        res = res[(df.index + pd.Timedelta(hours=h)) >= cal_start].dropna()
        meta["persistence_q"][h] = {str(a): conformal_quantile(res.to_numpy(), a) for a in (0.05, 0.1, 0.2)}
    X0 = build_features(df)
    for h in XGB_GRID:
        X = add_horizon_features(X0, df, h)
        y = df["aqi"].shift(-h)
        tt = pd.Series(X.index + pd.Timedelta(hours=h), index=X.index)
        ok = y.notna() & X["aqi"].notna() & X["aqi_prevday"].notna()
        tr, ca = ok & (tt < cal_start), ok & (tt >= cal_start)
        m = XGBForecaster("xgb").fit(X[tr], y[tr])
        res = np.abs(y[ca].to_numpy() - m.predict(X[ca]))
        meta["xgb"][h] = {"model": m, "n_train": int(tr.sum()), "n_cal": int(ca.sum()),
                          "q": {str(a): conformal_quantile(res, a) for a in (0.05, 0.1, 0.2)}}
    model_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(meta, model_dir / f"{station}.joblib")
    return meta


def fetch_recent(station: str, n: int = RECENT_ROWS) -> pd.DataFrame:
    """取測站最近 n 筆 aqx_p_488 逐時資料（連續逐時表，已清理欄位名稱）。"""
    key = os.getenv("MOENV_API_KEY")
    if not key:
        raise RuntimeError("請在 .env 設定 MOENV_API_KEY")
    resp = requests.get(f"{API_BASE}/aqx_p_488", timeout=30, params={
        "api_key": key, "format": "json", "limit": n, "sort": "datacreationdate desc",
        "filters": f"sitename,EQ,{station}"})
    resp.raise_for_status()
    data = resp.json()
    rows = data.get("records", []) if isinstance(data, dict) else data
    if not rows:
        raise LookupError(f"測站「{station}」沒有最近資料")
    return _clean(to_aqi_hourly(rows))


class ForecastService:
    def __init__(self, model_dir: Path = MODEL_DIR, recent_fetcher=fetch_recent, now=None):
        self.model_dir = model_dir
        self.fetch = recent_fetcher
        self.now = now or datetime.now
        self._meta: dict[str, dict] = {}

    def _load(self, station: str) -> dict:
        if station not in self._meta:
            path = self.model_dir / f"{station}.joblib"
            if not path.exists():
                raise FileNotFoundError(f"沒有測站「{station}」的模型，請先執行 python -m airwise.forecast.service --train")
            self._meta[station] = joblib.load(path)
        return self._meta[station]

    def recent(self, station: str) -> pd.DataFrame:
        df = self.fetch(station)
        valid = df["aqi"].dropna()
        if valid.empty:
            raise LookupError(f"測站「{station}」最近沒有有效 AQI")
        age = (pd.Timestamp(self.now()) - valid.index[-1]) / pd.Timedelta(hours=1)
        if age > MAX_STALE_HOURS:
            raise LookupError(f"測站「{station}」最新有效資料（{valid.index[-1]}）已過期 {age:.0f} 小時")
        return df.loc[:valid.index[-1]]

    def predict_many(self, station: str, hours: list[int], alpha: float = DEFAULT_ALPHA,
                     df: pd.DataFrame | None = None) -> list[Prediction]:
        meta = self._load(station)
        df = self.recent(station) if df is None else df
        origin = df.index[-1]
        cur = float(df["aqi"].iloc[-1])
        X0 = build_features(df).iloc[[-1]]
        out = []
        for h in hours:
            if h <= 0:
                out.append(Prediction(station, 0, cur, cur, cur, "observed", alpha, origin.to_pydatetime(),
                                      origin.to_pydatetime(), cur))
                continue
            if h > max(XGB_GRID):
                raise ValueError(f"預測時距上限為 {max(XGB_GRID)} 小時")
            if h <= PERSISTENCE_MAX_H:
                yhat, q, name = cur, meta["persistence_q"][h][str(alpha)], "persistence"
            else:
                g = _grid_h(h)
                X = add_horizon_features(X0, df, g)
                m = meta["xgb"][g]
                yhat, q, name = float(m["model"].predict(X)[0]), m["q"][str(alpha)], f"xgb(h={g})"
            out.append(Prediction(station, h, yhat, max(yhat - q, 0), min(yhat + q, 500), name, alpha,
                                  origin.to_pydatetime(), (origin + pd.Timedelta(hours=h)).to_pydatetime(), cur))
        return out

    def predict(self, station: str, h: int, alpha: float = DEFAULT_ALPHA) -> Prediction:
        return self.predict_many(station, [h], alpha)[0]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--train", action="store_true")
    p.add_argument("--predict")
    p.add_argument("--hours", type=int, default=3)
    a = p.parse_args()
    if a.train:
        for s in STATIONS:
            m = train_station(s)
            print(f"{s}: 校準起點 {m['cal_start']}，xgb n_train={[v['n_train'] for v in m['xgb'].values()]}")
    if a.predict:
        print(ForecastService().predict(a.predict, a.hours))


if __name__ == "__main__":
    main()
