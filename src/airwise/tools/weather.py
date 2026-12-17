"""④ Data Acquisition：中央氣象署鄉鎮天氣預報（臺中市 F-D0047-075）。

此資料集是「未來 1 週、每 12 小時一段」的預報（共 14 段），不是逐時預報。
需要環境變數 CWA_API_KEY（氣象資料開放平臺「取得授權碼」）。
API 文件：https://opendata.cwa.gov.tw/dist/opendata-swagger.html

    python -m airwise.tools.weather --town 西屯區
"""
from __future__ import annotations

import argparse
import os
import time

import requests
from dotenv import load_dotenv

load_dotenv()
DATASET_ID = "F-D0047-075"  # 臺中市未來 1 週鄉鎮天氣預報
API_URL = f"https://opendata.cwa.gov.tw/api/v1/rest/datastore/{DATASET_ID}"
CACHE_TTL = 30 * 60  # 預報每 6 小時才更新，快取 30 分鐘即可

# 氣象署元素名稱 → (輸出欄位, ElementValue 裡的鍵)
ELEMENTS = {
    "平均溫度": ("temp", "Temperature"),
    "平均相對濕度": ("rh", "RelativeHumidity"),
    "風速": ("wind_speed", "WindSpeed"),
    "風向": ("wind_dir", "WindDirection"),
    "12小時降雨機率": ("rain_prob", "ProbabilityOfPrecipitation"),
    "天氣現象": ("weather", "Weather"),
}
_NUMERIC = {"temp", "rh", "wind_speed", "rain_prob"}
_cache: dict[str, tuple[float, list[dict]]] = {}


def _to_number(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None  # 氣象署以 "-" 表示無資料


def parse_forecast(payload: dict) -> list[dict]:
    """把 API 回應整理成時間段清單，每段含 start、end 與溫度、濕度、風、降雨機率、天氣。"""
    locations = payload.get("records", {}).get("Locations", [])
    if not locations or not locations[0].get("Location"):
        return []
    segments: dict[str, dict] = {}
    for element in locations[0]["Location"][0].get("WeatherElement", []):
        if element.get("ElementName") not in ELEMENTS:
            continue
        field, key = ELEMENTS[element["ElementName"]]
        for t in element.get("Time", []):
            start = t.get("StartTime") or t.get("DataTime")
            if start is None:
                continue
            seg = segments.setdefault(start, {"start": start, "end": t.get("EndTime")})
            value = (t.get("ElementValue") or [{}])[0].get(key)
            seg[field] = _to_number(value) if field in _NUMERIC else value
    return sorted(segments.values(), key=lambda s: s["start"])


def fetch_forecast(town: str, use_cache: bool = True) -> list[dict]:
    """回傳指定鄉鎮（例如「西屯區」）未來一週的預報時間段。"""
    cached = _cache.get(town)
    if use_cache and cached and time.time() - cached[0] < CACHE_TTL:
        return cached[1]
    key = os.getenv("CWA_API_KEY")
    if not key:
        raise RuntimeError("請在 .env 設定 CWA_API_KEY")
    resp = requests.get(API_URL, params={"Authorization": key, "format": "JSON", "LocationName": town},
                        timeout=30)
    resp.raise_for_status()
    payload = resp.json()
    if not payload.get("success"):
        raise RuntimeError(f"氣象署 API 回應失敗：{payload.get('result') or payload}")
    segments = parse_forecast(payload)
    if not segments:
        raise LookupError(f"氣象署查無鄉鎮「{town}」的預報（需含「區」字，例如 西屯區）")
    _cache[town] = (time.time(), segments)
    return segments


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--town", default="西屯區")
    p.add_argument("--n", type=int, default=6, help="印出前幾段")
    a = p.parse_args()
    for s in fetch_forecast(a.town)[: a.n]:
        print(f"{s['start']} → {s['end']}  {s.get('weather')}  {s.get('temp')}°C  "
              f"濕度 {s.get('rh')}%  風 {s.get('wind_dir')} {s.get('wind_speed')} m/s  "
              f"降雨機率 {s.get('rain_prob')}%")


if __name__ == "__main__":
    main()
