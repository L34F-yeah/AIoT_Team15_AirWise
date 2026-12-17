"""⑤ Analytics Engine：預測模型與 split conformal 區間。

統一介面：模型 `predict(X) -> ŷ`；區間由 `conformal_quantile()` 與 `interval()` 產生。
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

XGB_PARAMS = dict(n_estimators=300, learning_rate=0.05, max_depth=5, subsample=0.8,
                  colsample_bytree=0.8, min_child_weight=5, tree_method="hist",
                  random_state=42, n_jobs=4)


class Persistence:
    """基線 1：下一時段 = 現在值。"""
    name = "persistence"

    def fit(self, X, y):
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return X["aqi"].to_numpy(dtype=float)


class PreviousDay:
    """基線 2：前一日同時段（t+h−24 小時的 AQI）。h=24 時等同 Persistence。"""
    name = "prev_day"

    def fit(self, X, y):
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return X["aqi_prevday"].to_numpy(dtype=float)


class XGBForecaster:
    """主模型：XGBoost 直接預測（每個時距一個模型），參數固定、不以測試集調參。"""

    def __init__(self, name: str = "xgb", **overrides):
        from xgboost import XGBRegressor
        self.name = name
        self.model = XGBRegressor(**{**XGB_PARAMS, **overrides})
        self.columns: list[str] | None = None

    def fit(self, X: pd.DataFrame, y: pd.Series):
        self.columns = list(X.columns)
        self.model.fit(X[self.columns], y)
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.clip(self.model.predict(X[self.columns]), 0, 500)


def conformal_quantile(abs_residuals: np.ndarray, alpha: float) -> float:
    """split conformal：校準殘差絕對值的第 ⌈(n+1)(1−α)⌉ 小者（論文式 (2)）。樣本不足時回傳 ∞。"""
    r = np.sort(np.asarray(abs_residuals, dtype=float))
    r = r[~np.isnan(r)]
    k = math.ceil((len(r) + 1) * (1 - alpha))
    return float(r[k - 1]) if 1 <= k <= len(r) else math.inf


def interval(y_hat: np.ndarray, q: float) -> tuple[np.ndarray, np.ndarray]:
    return np.maximum(y_hat - q, 0), np.minimum(y_hat + q, 500)
