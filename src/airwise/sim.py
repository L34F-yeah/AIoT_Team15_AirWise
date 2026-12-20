"""示範用的模擬測站服務（只供 Demo 影片使用，不是實測資料）。

啟動介面時設定環境變數 AIRWISE_DEMO_SIM=1，app/main.py 會改用這個服務與固定時間
（2026-12-17 09:00），讓高 AQI 與預防原則能穩定重現。畫面上會顯示「模擬情境」提示。
"""
from __future__ import annotations

from datetime import datetime

import pandas as pd

from airwise.forecast.service import Prediction

DEMO_NOW = datetime(2026, 12, 17, 9, 0)
DEMO_ORIGIN = datetime(2026, 12, 17, 8, 0)
# 測站 → (目前 AQI, 目標時刻 AQI, 目標距現在的小時數, 區間半寬)
DEMO_CURVES = {"西屯": (62, 88, 23, 30), "大里": (120, 135, 7, 25), "忠明": (48, 52, 10, 20)}


class DemoService:
    """與 ForecastService 相同的介面：recent() 與 predict_many()。"""

    def recent(self, station: str) -> pd.DataFrame:
        now_aqi = DEMO_CURVES[station][0]
        return pd.DataFrame({"aqi": [float(now_aqi)]}, index=pd.DatetimeIndex([DEMO_ORIGIN]))

    def predict_many(self, station: str, hours: list[int], df=None) -> list[Prediction]:
        a0, a1, ht, w = DEMO_CURVES[station]
        out = []
        for h in hours:
            a = a0 if h <= 0 else a0 + (a1 - a0) * min(h / ht, 1.0)
            ww = 0 if h <= 0 else w
            t = pd.Timestamp(DEMO_ORIGIN) + pd.Timedelta(hours=h)
            out.append(Prediction(station, h, a, max(a - ww, 0), min(a + ww, 500), "simulated", 0.1,
                                  DEMO_ORIGIN, t.to_pydatetime(), float(a0)))
        return out
