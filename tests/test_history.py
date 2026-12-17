"""歷史資料轉換的測試（不需要網路與金鑰）。"""
import math

from airwise.tools.history import HOUR_COLS, to_hourly


def _row(item: str, date: str, values: dict[int, str]) -> dict:
    row = {"sitename": "西屯", "itemengname": item, "monitordate": date}
    for h, col in enumerate(HOUR_COLS):
        row[col] = values.get(h, "")
    return row


def test_to_hourly_pivots_days_into_hours():
    rows = [_row("PM2.5", "2023-01-01 ", {0: "10", 1: "12.5"}),
            _row("O3", "2023-01-01 ", {0: "30"})]
    df = to_hourly(rows)
    assert str(df.index[0]) == "2023-01-01 01:00:00"  # monitorvalue00 記在 01:00
    assert df.loc["2023-01-01 02:00", "PM2.5"] == 12.5
    assert df.loc["2023-01-01 01:00", "O3"] == 30
    assert len(df) == 2


def test_missing_values_become_nan_and_index_is_continuous():
    df = to_hourly([_row("PM2.5", "2023/1/2 00:00", {0: "5", 1: "", 2: "x", 3: "7"})])
    assert df.loc["2023-01-02 01:00", "PM2.5"] == 5
    assert df.loc["2023-01-02 04:00", "PM2.5"] == 7
    assert all(math.isnan(df.loc[f"2023-01-02 0{h}:00", "PM2.5"]) for h in (2, 3))
    assert len(df) == 4  # 缺口仍保留在索引裡


def test_no_rain_is_zero_and_duplicates_dropped():
    r = _row("RAINFALL", "2023-01-01", {0: "NR"})
    df = to_hourly([r, dict(r)])
    assert df.loc["2023-01-01 01:00", "RAINFALL"] == 0


def test_unused_items_and_empty_input():
    assert "COND" not in to_hourly([_row("COND", "2023-01-01", {0: "1"}), _row("PM2.5", "2023-01-01", {0: "1"})]).columns
    assert to_hourly([]).empty


def test_to_aqi_hourly_dedupes_and_fills_gaps():
    from airwise.tools.history import to_aqi_hourly
    rows = [{"datacreationdate": "2026-12-17 10:00", "aqi": "40", "pm2.5": "9", "unit": "x"},
            {"datacreationdate": "2026/12/17 12:00", "aqi": "50", "pm2.5": ""},
            {"datacreationdate": "2026-12-17 12:00", "aqi": "52", "pm2.5": "12"}]  # 重複的時間取最後一筆
    df = to_aqi_hourly(rows)
    assert len(df) == 3 and "unit" not in df.columns
    assert df.loc["2026-12-17 12:00", "aqi"] == 52
    assert df["aqi"].isna().tolist() == [False, True, False]  # 11:00 是缺口


def test_negative_values_are_invalid():
    from airwise.tools.history import to_aqi_hourly
    df = to_aqi_hourly([{"datacreationdate": "2026-12-17 10:00", "aqi": "-1", "pm2.5": "9"}])
    assert df["aqi"].isna().all() and df["pm2.5"].iloc[0] == 9
