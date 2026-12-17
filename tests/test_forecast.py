"""預測模組測試：特徵不洩漏未來、conformal 分位數、等級函數與規則引擎一致。"""
import math

import numpy as np
import pandas as pd
import pytest

from airwise.forecast.features import BASE_COLS, aqi_level, build_features, make_xy
from airwise.forecast.models import (Persistence, PreviousDay, XGBForecaster,
                                     conformal_quantile, interval)
from airwise.rules.engine import RuleEngine


def _df(n=400, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-01", periods=n, freq="h")
    d = pd.DataFrame({c: rng.uniform(5, 80, n) for c in BASE_COLS}, index=idx)
    d["winddirec"] = rng.uniform(0, 360, n)
    return d


@pytest.mark.parametrize("h", [1, 6, 24])
def test_features_never_use_the_future(h):
    full = _df()
    t0 = full.index[300]
    Xf, _, _ = make_xy(full, h)
    Xt, _, _ = make_xy(full.loc[:t0], h)  # 只給 ≤ t0 的資料
    a, b = Xf.loc[t0].astype(float), Xt.loc[t0].astype(float)
    pd.testing.assert_series_equal(a, b, check_names=False)


def test_target_is_h_hours_ahead_and_prevday_is_correct():
    d = _df()
    X, y, tt = make_xy(d, 6)
    t = d.index[100]
    assert y.loc[t] == d["aqi"].iloc[106]
    assert tt.loc[t] == t + pd.Timedelta(hours=6)
    assert X.loc[t, "aqi_prevday"] == d["aqi"].iloc[100 + 6 - 24]  # t+h−24
    X24, _, _ = make_xy(d, 24)
    assert (X24["aqi_prevday"].dropna() == d["aqi"].loc[X24["aqi_prevday"].dropna().index]).all()


def test_baselines():
    d = _df()
    X, _, _ = make_xy(d, 6)
    assert np.array_equal(Persistence().predict(X), d["aqi"].to_numpy())
    assert np.allclose(PreviousDay().predict(X)[30:], X["aqi_prevday"].to_numpy()[30:])


def test_aqi_level_matches_rule_engine():
    eng = RuleEngine()
    vals = np.arange(0, 520, 0.5)
    expected = [int(eng.level_of(v)["id"][1:]) for v in vals]
    assert aqi_level(vals).tolist() == expected
    assert math.isnan(aqi_level([np.nan])[0])


def test_conformal_quantile_definition():
    r = np.arange(1, 101, dtype=float)       # n=100
    assert conformal_quantile(r, 0.1) == 91   # ceil(101*0.9)=91 → 第 91 小
    assert conformal_quantile(r, 0.2) == 81   # ceil(101*0.8)=81
    assert math.isinf(conformal_quantile(np.arange(1, 5.0), 0.1))  # n=4：k=5>n → ∞
    assert conformal_quantile([np.nan, 3, 1, 2], 0.5) == 2  # 忽略 NaN；n=3 → ceil(4*0.5)=2


def test_conformal_coverage_on_exchangeable_data():
    rng = np.random.default_rng(1)
    cal, test = np.abs(rng.normal(size=5000)), np.abs(rng.normal(size=20000))
    q = conformal_quantile(cal, 0.1)
    assert abs((test <= q).mean() - 0.9) < 0.01


def test_interval_is_clipped():
    lo, hi = interval(np.array([5.0, 495.0]), 20)
    assert lo.tolist() == [0, 475] and hi.tolist() == [25, 500]


def test_xgb_fits_and_is_deterministic():
    d = _df(600)
    X, y, _ = make_xy(d, 6)
    ok = y.notna() & X["aqi_lag48"].notna()
    a = XGBForecaster(n_estimators=20).fit(X[ok], y[ok]).predict(X[ok])
    b = XGBForecaster(n_estimators=20).fit(X[ok], y[ok]).predict(X[ok])
    assert np.array_equal(a, b) and a.min() >= 0
