"""⑤ Analytics Engine：特徵工程。

預測設定：在時間點 t（origin）已知所有 ≤ t 的資料，預測 t+h 小時的官方 AQI。

**部署特徵只使用 aqx_p_488 的欄位**（官方 AQI、各污染物、風速風向）加上時間特徵，
因為這些資料即時可得（每小時更新），訓練與線上推論可以用同一套資料，沒有線上線下不一致。
aqx_p_15 的氣象觀測（氣溫、濕度、雨量）每日才更新，無法即時取得，只用於離線的 `with_met=True`
對照模型，回答「氣象特徵是否有幫助」，不進入 agent。
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

RAW_DIR = Path(__file__).resolve().parents[3] / "data" / "raw"

# aqx_p_488 欄位（句點改底線，避免特徵名稱問題）
BASE_COLS = ["aqi", "pm2_5", "pm2_5_avg", "pm10", "pm10_avg", "o3", "o3_8hr",
             "co", "co_8hr", "so2", "no2", "windspeed", "winddirec"]
MET_COLS = ["AMB_TEMP", "RH", "WS_HR", "RAINFALL"]  # 來自 aqx_p_15，僅離線對照模型使用
AQI_LAGS = (1, 2, 3, 6, 12, 24, 48)
PM25_LAGS = (1, 3, 6, 24)
LEVEL_BOUNDS = np.array([51, 101, 151, 201, 301])  # 與 knowledge/aqi_rules.yaml 的 min 一致


def aqi_level(a) -> np.ndarray:
    """AQI → 等級 1–6（與 RuleEngine.level_of 一致：先四捨五入，再比較）。NaN 維持 NaN。"""
    a = np.asarray(a, dtype=float)
    lv = np.searchsorted(LEVEL_BOUNDS, np.maximum(np.round(a), 0), side="right") + 1
    return np.where(np.isnan(a), np.nan, lv)


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [c.replace(".", "_") for c in df.columns]
    return df


def load_station(station: str, with_met: bool = False, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    """讀取 data/raw/ 的逐時資料（需先執行 python data/download.py）。"""
    path = raw_dir / f"aqi_{station}.csv"
    if not path.exists():
        raise FileNotFoundError(f"找不到 {path}，請先執行 python data/download.py")
    df = _clean(pd.read_csv(path, index_col=0, parse_dates=True))
    hourly = pd.read_csv(raw_dir / f"hourly_{station}.csv", index_col=0, parse_dates=True)
    df = _backfill_pollutants(df, hourly)
    if with_met:
        df = df.join(hourly[MET_COLS].reindex(df.index))
    return df


# aqx_p_488 的 pm10/o3/o3_8hr/co/so2 在 2025-04-01 前整欄為空（實測）。
# aqx_p_15 的同名污染物與 aqx_p_488 在重疊期完全一致（PM2.5/PM10/SO2/CO 100%，O3/NO2 差 ≤1 為四捨五入），
# 因此用它回補，讓訓練期與測試／線上推論的特徵一致。
_BACKFILL = {"pm10": "PM10", "o3": "O3", "co": "CO", "so2": "SO2", "no2": "NO2"}


def _backfill_pollutants(df: pd.DataFrame, hourly: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col, src in _BACKFILL.items():
        if src in hourly:
            fill = hourly[src].reindex(df.index)
            df[col] = df[col].fillna(fill) if col in df else fill
    # o3_8hr：重疊期實測用 O3 滾動 8 小時平均重算，±1 內一致率 99.9%（min_periods=6）
    calc = df["o3"].rolling(8, min_periods=6).mean().round()
    df["o3_8hr"] = df["o3_8hr"].fillna(calc) if "o3_8hr" in df else calc
    return df


def _cyc(values: pd.Series | pd.Index, period: float, name: str) -> dict[str, np.ndarray]:
    ang = 2 * np.pi * np.asarray(values, dtype=float) / period
    return {f"{name}_sin": np.sin(ang), f"{name}_cos": np.cos(ang)}


def build_features(df: pd.DataFrame, with_met: bool = False) -> pd.DataFrame:
    """每一列是一個 origin 時間 t，欄位只用 ≤ t 的資料。"""
    X = pd.DataFrame(index=df.index)
    for c in BASE_COLS:
        X[c] = df[c] if c in df else np.nan
    wd = X.pop("winddirec")
    X["wd_sin"], X["wd_cos"] = np.sin(np.deg2rad(wd)), np.cos(np.deg2rad(wd))
    for k in AQI_LAGS:
        X[f"aqi_lag{k}"] = df["aqi"].shift(k)
    for k in PM25_LAGS:
        X[f"pm25_lag{k}"] = df["pm2_5"].shift(k)
    X["aqi_mean6"] = df["aqi"].rolling(6, min_periods=3).mean()
    X["aqi_mean24"] = df["aqi"].rolling(24, min_periods=12).mean()
    X["aqi_max24"] = df["aqi"].rolling(24, min_periods=12).max()
    X["aqi_std24"] = df["aqi"].rolling(24, min_periods=12).std()
    X["pm25_mean24"] = df["pm2_5"].rolling(24, min_periods=12).mean()
    X["aqi_d1"] = df["aqi"] - df["aqi"].shift(1)
    X["aqi_d3"] = df["aqi"] - df["aqi"].shift(3)
    for k, v in _cyc(df.index.hour, 24, "hour").items():
        X[k] = v
    for k, v in _cyc(df.index.month, 12, "month").items():
        X[k] = v
    if with_met:
        for c in MET_COLS:
            X[c] = df[c]
        X["rain_sum6"] = df["RAINFALL"].rolling(6, min_periods=3).sum()
    return X


def add_horizon_features(X: pd.DataFrame, df: pd.DataFrame, h: int) -> pd.DataFrame:
    """加入與預測時距 h 有關的特徵：目標時刻的時間特徵，以及「前一日同時段」的 AQI。"""
    X = X.copy()
    tgt = X.index + pd.Timedelta(hours=h)
    for k, v in _cyc(tgt.hour, 24, "thour").items():
        X[k] = v
    X["tdow"] = tgt.day_of_week
    # 目標時刻的前一天同一小時 = t + h − 24，只有 h ≤ 24 時才已知（h=24 時等於 t 當下）
    X["aqi_prevday"] = df["aqi"].shift(24 - h) if h <= 24 else np.nan
    return X


def make_xy(df: pd.DataFrame, h: int, with_met: bool = False):
    """回傳 (X, y, target_time)。y = t+h 時的官方 AQI；X 每列只含 ≤ t 的資訊。"""
    X = add_horizon_features(build_features(df, with_met), df, h)
    y = df["aqi"].shift(-h)
    target_time = X.index + pd.Timedelta(hours=h)
    return X, y, pd.Series(target_time, index=X.index)
