"""Agent 主流程測試：全部用假資料與假 LLM，不連網。"""
from datetime import datetime

import pandas as pd
import pytest

from airwise import output
from airwise.agent import Agent, missing_slots, stations_for, target_hours
from airwise.decision import Forecast, decide, find_better_slots
from airwise.forecast.service import Prediction

NOW = datetime(2026, 12, 17, 14, 30)
ORIGIN = datetime(2026, 12, 17, 14, 0)


class FakeService:
    def __init__(self, fail=(), aqi_by_h=None):
        self.fail, self.calls, self.aqi_by_h = set(fail), [], aqi_by_h or {}

    def recent(self, st):
        self.calls.append(st)
        if st in self.fail:
            raise LookupError("資料過期")
        return pd.DataFrame({"aqi": [50.0]}, index=pd.DatetimeIndex([ORIGIN]))

    def predict_many(self, st, hours, df=None):
        out = []
        for h in hours:
            a = self.aqi_by_h.get(h, 90.0)
            t = pd.Timestamp(ORIGIN) + pd.Timedelta(hours=h)
            out.append(Prediction(st, h, a, a - 15, a + 30, "persistence", 0.1, ORIGIN, t.to_pydatetime(), 50.0))
        return out


def parser(slots):
    return lambda q, p, now=None, **kw: dict(slots)


FULL = {"intent": "advice", "location": "西屯區", "start_hour": 15, "date_offset_days": 0,
        "activity": "跑步", "intensity": "vigorous", "time_text": "今天下午 3 點"}


def agent(slots=FULL, service=None, llm=None, **kw):
    return Agent(service=service or FakeService(), parser=parser(slots), llm=llm, now=lambda: NOW,
                 weather=lambda t, d: None, **kw)


def test_clarify_missing_location():
    r = agent({**FULL, "location": ""}).run("現在適合散步嗎", {})
    assert r["type"] == "clarify" and r["missing"] == ["location"]


def test_refuse_medication_without_calling_llm():
    def boom(*a, **k):
        raise AssertionError("不應呼叫 LLM")
    r = Agent(service=FakeService(), parser=boom, now=lambda: NOW).run("氣喘要吃什麼藥", {})
    assert r["type"] == "refuse" and output.DISCLAIMER in r["text"]


def test_out_of_scope_intent_refused():
    assert agent({"intent": "out_of_scope"}).run("幫我診斷", {})["type"] == "refuse"


def test_precaution_uses_upper_bound_for_sensitive():
    a = agent({**FULL, "group": "sensitive"}, use_llm=False)
    r = a.run("q", {})
    ev = r["evidence"]
    assert r["type"] == "answer" and ev["used_upper_bound"] is True
    assert ev["used_aqi"] == "120" and ev["rule_id"] == "R-L3-sensitive"  # 90+30 跨到 L3


def test_general_uses_point_forecast():
    r = agent(use_llm=False).run("q", {"group": "general"})
    assert r["evidence"]["used_upper_bound"] is False and r["evidence"]["level_id"] == "L2"


def test_fallback_station_retry_limit():
    svc = FakeService(fail={"西屯", "忠明"})
    r = agent(service=svc, use_llm=False).run("q", {})
    assert r["type"] == "answer" and svc.calls == ["西屯", "忠明", "大里"]
    assert "備援測站" in r["evidence"]["station_distance_note"]


def test_all_stations_fail_gives_safe_error():
    r = agent(service=FakeService(fail={"西屯", "忠明", "大里"}), use_llm=False).run("q", {})
    assert r["type"] == "error" and output.DISCLAIMER in r["text"]


def test_beyond_24h_clarifies():
    r = agent({**FULL, "date_offset_days": 3}, use_llm=False).run("q", {})
    assert r["type"] == "clarify"


def test_citation_failure_falls_back_to_template():
    bad = lambda facts, q: "AQI 是 999，等級 良好，R-L1-all"
    r = agent(llm=bad).run("q", {})
    assert r["type"] == "answer" and r["mode"].startswith("template（引用檢查失敗")
    assert "999" not in r["text"] and output.DISCLAIMER in r["text"]


def test_llm_exception_falls_back_to_template():
    def boom(f, q):
        raise RuntimeError("api down")
    r = agent(llm=boom).run("q", {})
    assert r["mode"].startswith("template（LLM 失敗")


def test_valid_llm_text_accepted_and_disclaimer_appended():
    def good(facts, q):
        return "預測 AQI 為 90，屬於普通，規則 ID R-L2-general。"
    r = agent(llm=good).run("q", {"group": "general"})
    assert r["mode"] == "llm" and output.DISCLAIMER in r["text"]


def test_citation_check_rules():
    ev = {"rule_id": "R-L2-general", "level_name": "普通", "alternatives": []}
    facts = "預測 AQI：90（區間 75–120） 規則 ID：R-L2-general 07:00 降雨機率 10.0%"
    assert output.citation_check("AQI 90，普通，R-L2-general，7點，降雨10%", ev, facts)[0]
    assert not output.citation_check("AQI 91，普通，R-L2-general", ev, facts)[0]
    assert not output.citation_check("AQI 90，普通，R-L3-sensitive", ev, facts)[0]
    assert not output.citation_check("AQI 90，普通", ev, facts)[0]
    assert not output.citation_check("AQI 90，普通，良好，R-L2-general", ev, facts)[0]


def test_find_better_slots_only_lower_levels():
    cur = decide(Forecast(120, 100, 140), "general", "vigorous")  # L3
    cands = [("a", Forecast(60, 50, 70)), ("b", Forecast(130, 120, 140)), ("c", Forecast(40, 30, 50))]
    names = [s["slot"] for s in find_better_slots(cands, cur, "general", "vigorous")]
    assert names == ["c", "a"]


def test_helpers():
    assert missing_slots({"location": "x", "activity": "y", "intensity": "light"}) == ["time"]
    assert missing_slots({"location": "x", "start_hour": -1, "activity": "y", "intensity": "light"}) == []
    assert stations_for("西屯區")[0] == "西屯" and stations_for("大里區")[0] == "大里"
    assert stations_for("太平區")[0] == "大里"
    with pytest.raises(LookupError):
        stations_for("板橋區")
    assert target_hours({"start_hour": 15, "date_offset_days": 1}, ORIGIN, NOW)[0] == 25
    assert target_hours({"start_hour": -1}, ORIGIN, NOW)[0] == 0


def test_rag_references_in_evidence():
    from airwise.rag import Retriever, load_passages, lexical_retrieve
    r = agent(use_llm=False, retriever=Retriever(use_chroma=False)).run("氣喘孩子跑步", {"group": "sensitive"})
    ids = [x["id"] for x in r["evidence"]["references"]]
    assert ids and "檢索到的官方指引段落" in r["text"]
    top = lexical_retrieve("敏感族群 對敏感族群不健康 氣喘", load_passages(), 3)
    assert any(p.id == "R-L3-sensitive" for p in top)


def seq_parser(*outputs):
    it = iter(outputs)
    return lambda q, p, now=None, **kw: dict(next(it))


def test_home_town_fills_missing_location():
    r = agent({**FULL, "location": ""}, use_llm=False).run("現在適合散步嗎", {"home_town": "大里區"})
    assert r["type"] == "answer" and r["evidence"]["station"] == "大里"
    assert "常駐行政區" in r["evidence"]["station_distance_note"]


def test_clarify_then_reply_merges_slots():
    first = {**FULL, "location": ""}
    a = Agent(service=FakeService(), parser=seq_parser(first, {"intent": "advice", "location": "西屯區"}),
              now=lambda: NOW, weather=lambda t, d: None, use_llm=False)
    r1 = a.run("今天下午 3 點跑步", {})
    assert r1["type"] == "clarify" and r1["pending"]["missing"] == ["location"]
    r2 = a.run("西屯區", {}, pending=r1["pending"])
    assert r2["type"] == "answer" and r2["slots"]["activity"] == "跑步" and r2["slots"]["start_hour"] == 15


def test_reply_that_is_a_new_full_question_replaces_old():
    first = {**FULL, "location": ""}
    new = {**FULL, "location": "大里區", "activity": "散步", "intensity": "light"}
    a = Agent(service=FakeService(), parser=seq_parser(first, new), now=lambda: NOW,
              weather=lambda t, d: None, use_llm=False)
    r1 = a.run("q", {})
    r2 = a.run("改問：今天下午 3 點在大里散步", {}, pending=r1["pending"])
    assert r2["type"] == "answer" and r2["slots"]["activity"] == "散步"


def test_clarify_gives_up_after_limit():
    empty = {"intent": "advice"}
    a = Agent(service=FakeService(), parser=seq_parser(empty, empty, empty, empty, empty), now=lambda: NOW, use_llm=False)
    r = a.run("嗯", {})
    for _ in range(3):
        assert r["type"] == "clarify" and not r.get("give_up")
        r = a.run("嗯", {}, pending=r["pending"])
    assert r["give_up"] is True and "pending" not in r


def test_unknown_district_reply_asks_again_with_pending():
    first = {**FULL, "location": ""}
    a = Agent(service=FakeService(), parser=seq_parser(first, {"intent": "advice", "location": "板橋區"}),
              now=lambda: NOW, use_llm=False)
    r1 = a.run("q", {})
    r2 = a.run("板橋區", {}, pending=r1["pending"])
    assert r2["type"] == "clarify" and "臺中市" in r2["text"] and r2["pending"]["missing"] == ["location"]


def test_alternatives_search_next_12_hours_even_if_target_is_later():
    # 目標在 20 小時後 AQI 很高；未來 12 小時內白天有較低的時段，應被列為替代
    aqi = {h: (60.0 if 1 <= h <= 12 else 130.0) for h in range(0, 25)}
    r = agent({**FULL, "start_hour": 4, "date_offset_days": 1, "group": "general"},
              service=FakeService(aqi_by_h=aqi), use_llm=False).run("q", {})
    assert r["type"] == "answer" and r["evidence"]["alternatives"], r["text"]


def test_citation_check_allows_alternative_slot_rule_ids():
    ev = {"rule_id": "R-L3-sensitive", "level_name": "對敏感族群不健康",
          "alternatives": [{"rule_id": "R-L2-sensitive", "level_name": "普通"}]}
    facts = "預測 AQI：88 規則 ID：R-L3-sensitive 替代時段 09:00 AQI 63 規則 R-L2-sensitive"
    ok, _ = output.citation_check("AQI 88，對敏感族群不健康，R-L3-sensitive；09:00 為普通（R-L2-sensitive）", ev, facts)
    assert ok
    bad, _ = output.citation_check("AQI 88，對敏感族群不健康，R-L3-sensitive，R-L6-general", ev, facts)
    assert not bad
