"""Per-file baseline selection (ASHRAE Guideline 14 style).

Candidates, all leak-free 12-fold monthly out-of-fold (a month is never predicted by a model
that saw it):

* ``v2_huber`` – detector_v2.run_oof_12m (trimmed Huber per regime/hour), the default.
* ``hgb``      – HistGradientBoostingRegressor on hour, weekday, regime, temperature, 24-h
                 causal mean temperature and occupancy; two-stage trimmed (hours with
                 residual z > 3.5 are dropped and the model refitted).
* ``avg``      – the mean of the two.

The candidate with the lowest CV(RMSE) on hours that the default engine did not flag is used.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _features(df: pd.DataFrame, regime: np.ndarray) -> np.ndarray:
    temp = df["temp"].to_numpy(float)
    csum = np.cumsum(np.insert(temp, 0, 0.0))
    i = np.arange(len(temp))
    lo = np.maximum(0, i - 23)
    t24 = (csum[i + 1] - csum[lo]) / (i - lo + 1)
    reg = pd.Series(regime).map({"İş saatı": 0, "Qeyri-iş saatı": 1, "Qeyri-iş günü": 2}).fillna(1).to_numpy()
    return np.column_stack([df["h"].to_numpy(), df["dow"].to_numpy(), reg, temp, t24, df["occ"].to_numpy(float)])


def _sigma(y, pred, regime, hours, mask):
    rel = (y - pred) / np.maximum(pred, 1.0)
    out = np.empty(len(y))
    for reg in np.unique(regime):
        rm = regime == reg
        v = rel[mask & rm]
        dflt = max(1.4826 * float(np.median(np.abs(v - np.median(v)))), 0.02) if v.size else 0.05
        for h in np.unique(hours[rm]):
            m = rm & (hours == h)
            v = rel[mask & m]
            s = max(1.4826 * float(np.median(np.abs(v - np.median(v)))), 0.02) if v.size >= 12 else dflt
            out[m] = s
    return np.maximum(1.0, np.maximum(pred, 1.0) * out)


def hgb_oof(df: pd.DataFrame, regime: np.ndarray, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    from sklearn.ensemble import HistGradientBoostingRegressor

    from .causes import single_thread

    with single_thread():
        return _hgb_oof(df, regime, seed, HistGradientBoostingRegressor)


def _hgb_oof(df, regime, seed, HistGradientBoostingRegressor):
    X = _features(df, regime)
    y = df["kwh"].to_numpy(float)
    hours = df["h"].to_numpy()
    months = df["ts"].dt.month.to_numpy()
    pred = np.zeros(len(y))
    sig = np.zeros(len(y))
    for m in np.unique(months):
        tr = months != m
        active = tr.copy()
        for stage in range(2):
            model = HistGradientBoostingRegressor(max_iter=150, learning_rate=0.08, max_leaf_nodes=31,
                                                  min_samples_leaf=20, categorical_features=[2], random_state=seed)
            model.fit(X[active], y[active])
            p = np.maximum(model.predict(X), 1.0)
            s = _sigma(y, p, regime, hours, active)
            if stage == 0:
                active = tr & ((y - p) / s <= 3.5)
        pred[~tr], sig[~tr] = p[~tr], s[~tr]
    return pred, sig


def scores(y: np.ndarray, pred: np.ndarray, clean: np.ndarray) -> dict:
    yc, pc = y[clean], pred[clean]
    mean = max(float(yc.mean()), 1e-9)
    return {"cv_rmse": round(float(np.sqrt(np.mean((yc - pc) ** 2)) / mean), 4),
            "nmbe": round(float((yc - pc).sum() / (len(yc) * mean)), 4)}


def select(df: pd.DataFrame, regime: np.ndarray, v2: tuple[np.ndarray, np.ndarray], flagged: np.ndarray, hgb=None):
    """Returns (name, pred, sigma, scores). `flagged`: hours inside the default engine's findings."""
    y = df["kwh"].to_numpy(float)
    cands = {"v2_huber": v2}
    try:
        h = hgb if hgb is not None else hgb_oof(df, regime)
        cands["hgb"] = h
        cands["avg"] = ((v2[0] + h[0]) / 2, (v2[1] + h[1]) / 2)
    except ImportError:  # scikit-learn missing: V2 only
        pass
    clean = ~flagged
    sc = {k: scores(y, p, clean) for k, (p, _) in cands.items()}
    best = min(sc, key=lambda k: sc[k]["cv_rmse"])
    return best, cands[best][0], cands[best][1], sc
