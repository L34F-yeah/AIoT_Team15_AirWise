"""規則庫與決策的測試。"""
import pytest

from airwise.decision import Forecast, decide
from airwise.rules.engine import RuleEngine

engine = RuleEngine()


def test_every_level_group_has_a_rule_and_all_verified():
    for aqi in (25, 75, 125, 175, 250, 400):
        for group in ("general", "sensitive", "student"):
            for intensity in ("light", "moderate", "vigorous"):
                assert engine.lookup(aqi, group, intensity).advice
    assert all(r["verified"] for r in engine.rules)
    assert all(r.get("source") for r in engine.rules)


@pytest.mark.parametrize("aqi,level", [(0, "L1"), (50, "L1"), (51, "L2"), (100, "L2"), (101, "L3"),
                                       (150, "L3"), (151, "L4"), (200, "L4"), (201, "L5"), (300, "L5"),
                                       (301, "L6"), (500, "L6")])
def test_level_boundaries(aqi, level):
    assert engine.level_of(aqi)["id"] == level


def test_student_falls_back_to_general_when_no_student_rule():
    assert engine.lookup(40, "student", "vigorous").rule_id == "R-L1-all"
    assert engine.lookup(80, "student", "light").rule_id == "R-L2-general"


def test_official_wording_is_exact():
    assert engine.lookup(128, "sensitive", "vigorous").advice.startswith("有心臟、呼吸道及心血管疾病患者、孩童及老年人，建議減少體力消耗活動及戶外活動")
    assert engine.lookup(220, "student", "light").advice == "學生應立即停止戶外活動，並將課程調整於室內進行。"


def test_precaution_uses_upper_bound_only_for_sensitive():
    fc = Forecast(aqi=98, lo=83, hi=113)  # 論文實例：ŷ=98 為 L2，上界 113 為 L3
    s = decide(fc, "sensitive", "vigorous")
    assert s.used_upper_bound and s.rule.rule_id == "R-L3-sensitive"
    g = decide(fc, "general", "vigorous")
    assert not g.used_upper_bound and g.rule.level_id == "L2"
