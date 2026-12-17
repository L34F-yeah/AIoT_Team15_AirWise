"""④ Data Acquisition：測站歷史資料（環境部開放資料）。

`year_month` 參數對 aqx_p_432 / aqx_p_488 無效（會被忽略），但兩者都可用
`filters=sitename,EQ,<測站>` 加上 offset 翻頁取得「該測站全部歷史」：

- aqx_p_488：官方公布的逐時 AQI 與各污染物平均值（預測目標，直接使用官方 AQI，不自行計算）。
- aqx_p_15：逐時污染物濃度與氣象觀測（測站 × 測項 × 日期一列、每小時一欄），作為預測特徵。

    python -m airwise.tools.history --stations 西屯 忠明 大里
"""
from __future__ import annotations

import argparse
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv

load_dotenv()
API_BASE = "https://data.moenv.gov.tw/api/v2"
DATASETS = ("aqx_p_488", "aqx_p_15")
PAGE = 1000
MAX_PAGES = 400
RAW_DIR = Path(__file__).resolve().parents[3] / "data" / "raw"
HOUR_COLS = [f"monitorvalue{h:02d}" for h in range(24)]
DEFAULT_STATIONS = ["西屯", "忠明", "大里"]

# 保留的測項（itemengname）：預測 AQI 所需污染物 + 氣象觀測
KEEP_ITEMS = ["PM2.5", "PM10", "O3", "NO2", "SO2", "CO", "NO", "NOx",
              "AMB_TEMP", "RH", "WS_HR", "WD_HR", "RAINFALL"]


def fetch_station_rows(site: str, dataset: str = "aqx_p_15", retries: int = 3) -> list[dict]:
    """下載單一測站在指定資料集的全部歷史資料列。"""
    key = os.getenv("MOENV_API_KEY")
    if not key:
        raise RuntimeError("請在 .env 設定 MOENV_API_KEY")
    rows: list[dict] = []
    for page in range(MAX_PAGES):
        params = {"api_key": key, "format": "json", "limit": PAGE, "offset": page * PAGE,
                  "filters": f"sitename,EQ,{site}"}
        for attempt in range(retries):
            try:
                resp = requests.get(f"{API_BASE}/{dataset}", params=params, timeout=90)
                resp.raise_for_status()
                data = resp.json()
                break
            except (requests.RequestException, ValueError):
                if attempt == retries - 1:
                    raise
                time.sleep(2 * (attempt + 1))
        batch = data.get("records", []) if isinstance(data, dict) else data
        if not isinstance(batch, list) or not batch:
            break
        rows.extend(batch)
        if len(batch) < PAGE:
            break
    else:
        raise RuntimeError(f"{site}/{dataset} 超過 {MAX_PAGES} 頁仍未結束，資料可能不完整")
    return rows


def to_hourly(rows: list[dict] | pd.DataFrame) -> pd.DataFrame:
    """把「一列一天、24 個小時欄」轉成「一列一小時、一欄一測項」。

    **monitorvalueHH 對應 (HH+1):00**：實測與 aqx_p_488 的逐時 PM2.5 比對（西屯、忠明、大里，
    2023–2025 共 26,304 小時），位移 +1 小時後 100% 相等，位移 0 小時僅約 12%。因此 monitorvalue00
    記在 01:00，monitorvalue23 記在隔天 00:00，使兩個資料集的時間戳一致。
    無法轉成數字的值一律成為 NaN（實測原始資料只有 "x" 與空白兩種，沒有「數字加旗標」的格式）；
    雨量的 "NR"（無降雨）視為 0。
    """
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame()
    df = df[df["itemengname"].isin(KEEP_ITEMS)].drop_duplicates(["itemengname", "monitordate"])
    # 日期格式可能是 2026-12-16、2024/9/9 00:00 等，用正規表示式取年月日
    ymd = df["monitordate"].astype(str).str.extract(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})").astype(float)
    day = pd.to_datetime({"year": ymd[0], "month": ymd[1], "day": ymd[2]}, errors="coerce")
    long = (df.assign(day=day).dropna(subset=["day"])
            .melt(id_vars=["itemengname", "day"], value_vars=HOUR_COLS, var_name="h", value_name="v"))
    long["time"] = long["day"] + pd.to_timedelta(long["h"].str[-2:].astype(int) + 1, unit="h")
    long["v"] = pd.to_numeric(long["v"].replace({"NR": "0"}), errors="coerce")
    wide = long.pivot_table(index="time", columns="itemengname", values="v", aggfunc="first").sort_index()
    # 補齊連續的逐時索引：全空的小時會被 pivot 丟掉，但時間序列需要明確的缺口
    return wide.reindex(pd.date_range(wide.index.min(), wide.index.max(), freq="h"))


# aqx_p_488 的數值欄位（官方 AQI 與各污染物平均值）
AQI_COLS = ["aqi", "pm2.5", "pm2.5_avg", "pm10", "pm10_avg", "o3", "o3_8hr",
            "co", "co_8hr", "so2", "no2", "windspeed", "winddirec"]


def to_aqi_hourly(rows: list[dict] | pd.DataFrame) -> pd.DataFrame:
    """aqx_p_488（一列一小時）轉成連續的逐時表，欄位為官方 AQI 與污染物平均值。"""
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame()
    df["time"] = pd.to_datetime(df["datacreationdate"].astype(str).str.strip(), format="mixed", errors="coerce")
    df = df.dropna(subset=["time"]).drop_duplicates("time", keep="last").set_index("time").sort_index()
    out = df[[c for c in AQI_COLS if c in df.columns]].apply(pd.to_numeric, errors="coerce")
    out = out.mask(out < 0)  # 官方以 -1 表示無效值（濃度與 AQI 不可能為負）
    return out.reindex(pd.date_range(out.index.min(), out.index.max(), freq="h"))


def download_station(site: str, datasets: tuple[str, ...] = DATASETS, out_dir: Path = RAW_DIR) -> dict[str, pd.DataFrame]:
    """下載單一測站的資料並存到 data/raw/，回傳 {資料集: 逐時表}。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    result = {}
    for ds in datasets:
        rows = fetch_station_rows(site, ds)
        pd.DataFrame(rows).to_csv(out_dir / f"{ds}_{site}.csv", index=False, encoding="utf-8-sig")
        hourly = to_aqi_hourly(rows) if ds == "aqx_p_488" else to_hourly(rows)
        hourly.to_csv(out_dir / (f"aqi_{site}.csv" if ds == "aqx_p_488" else f"hourly_{site}.csv"),
                      encoding="utf-8-sig")
        result[ds] = hourly
    return result


def main() -> None:
    p = argparse.ArgumentParser(description="下載測站歷史資料到 data/raw/")
    p.add_argument("--stations", nargs="+", default=DEFAULT_STATIONS)
    p.add_argument("--datasets", nargs="+", default=list(DATASETS), choices=DATASETS)
    a = p.parse_args()
    with ThreadPoolExecutor(max_workers=len(a.stations)) as ex:
        results = list(ex.map(lambda s: download_station(s, tuple(a.datasets)), a.stations))
    for site, res in zip(a.stations, results):
        for ds, df in res.items():
            if df.empty:
                print(f"{site}/{ds}: 沒有資料")
            else:
                print(f"{site}/{ds}: {len(df)} 小時，{df.index.min():%Y-%m-%d} → {df.index.max():%Y-%m-%d}")


if __name__ == "__main__":
    main()
