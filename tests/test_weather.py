"""氣象預報解析的測試（不需要網路與金鑰）。"""
from airwise.tools.weather import parse_forecast


def _payload(elements):
    return {"success": "true", "records": {"Locations": [{"Location": [
        {"LocationName": "西屯區", "WeatherElement": elements}]}]}}


def _el(name, key, values):
    return {"ElementName": name, "Time": [
        {"StartTime": f"2026-12-17T{h:02d}:00:00+08:00", "EndTime": f"2026-12-18T{h:02d}:00:00+08:00",
         "ElementValue": [{key: v}]} for h, v in values]}


def test_parse_merges_elements_by_start_time():
    segs = parse_forecast(_payload([
        _el("平均溫度", "Temperature", [(6, "23"), (18, "26")]),
        _el("12小時降雨機率", "ProbabilityOfPrecipitation", [(6, "30"), (18, "-")]),
        _el("天氣現象", "Weather", [(6, "陰時多雲"), (18, "多雲")]),
    ]))
    assert [s["start"][11:13] for s in segs] == ["06", "18"]
    assert segs[0]["temp"] == 23.0 and segs[0]["rain_prob"] == 30.0
    assert segs[1]["rain_prob"] is None  # "-" 代表無資料
    assert segs[1]["weather"] == "多雲"


def test_unknown_elements_ignored_and_empty_payload():
    assert parse_forecast(_payload([_el("紫外線指數", "UVIndex", [(6, "4")])])) == []
    assert parse_forecast({"records": {"Locations": []}}) == []
    assert parse_forecast({}) == []
