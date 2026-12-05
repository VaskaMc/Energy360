"""Baseline container and the unoccupied-hour reference used by cross-regime checks.

`fit` (change-point + gradient boosting) is kept for comparison; the app uses detector_v2 OOF.
The shadow building: what this building *should* use each hour.

Two learners, both trained only on hours the system itself judges clean:

* ``ChangePoint`` – interpretable per-(day type, hour) regression on occupancy and
  heating/cooling degree-hours, balance points found by grid search.
* ``HistGradientBoosting`` – a non-linear learner over hour, day type, temperature,
  daily mean temperature and occupancy.

Training is iterative ("self-cleaning"): fit → score residuals per day-part → drop
anomalous day-parts → refit. Anomalies therefore cannot teach the baseline that waste
is normal, which is the core failure of naive models.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

TH_GRID = [6.0, 8.0, 10.0, 12.0, 14.0, 16.0]
TC_GRID = [16.0, 18.0, 20.0, 22.0, 24.0, 26.0]


@dataclass
class Baseline:
    expected: np.ndarray  # kWh per hour
    sigma: np.ndarray  # noise std per hour (from clean residuals)
    clean: np.ndarray  # bool mask of hours used for the final fit
    th: float
    tc: float
    cp_expected: np.ndarray
    ml_expected: np.ndarray
    cv_mae: dict


def _design(temp, occ, th, tc):
    cdd = np.clip(temp - tc, 0, None)
    return np.column_stack(
        [np.ones_like(temp), occ / 1000.0, np.clip(th - temp, 0, None), cdd, cdd**2 / 10]
    )


def _ridge(X, y, lam=1e-3):
    A = X.T @ X + lam * np.eye(X.shape[1])
    return np.linalg.solve(A, X.T @ y)


def _changepoint(df: pd.DataFrame, mask: np.ndarray, groups):
    best = None
    T = df["temp"].to_numpy(float)
    O = df["occ"].to_numpy(float)
    Y = df["kwh"].to_numpy(float)
    for th in TH_GRID:
        for tc in TC_GRID:
            if tc <= th:
                continue
            X = _design(T, O, th, tc)
            exp = np.empty(len(df))
            sse = 0.0
            for idx in groups:
                m = idx[mask[idx]]
                if len(m) < 8:
                    m = idx
                b = _ridge(X[m], Y[m])
                exp[idx] = X[idx] @ b
                sse += float(((Y[m] - X[m] @ b) ** 2).sum())
            if best is None or sse < best[0]:
                best = (sse, th, tc, exp)
    return best[1], best[2], best[3]


def _features(df: pd.DataFrame) -> np.ndarray:
    tday = df.groupby("date")["temp"].transform("mean").to_numpy(float)
    return np.column_stack(
        [
            df["h"].to_numpy(float),
            df["work"].to_numpy(float),
            df["temp"].to_numpy(float),
            tday,
            df["occ"].to_numpy(float),
        ]
    )


def _ml(df: pd.DataFrame, mask: np.ndarray, seed=0):
    from sklearn.ensemble import HistGradientBoostingRegressor  # optional: only the standalone ensemble needs it

    X = _features(df)
    y = df["kwh"].to_numpy(float)
    model = HistGradientBoostingRegressor(
        max_iter=300, learning_rate=0.06, max_leaf_nodes=31, min_samples_leaf=20, random_state=seed
    )
    model.fit(X[mask], y[mask])
    return model.predict(X)


def _robust_sigma(r: np.ndarray) -> float:
    r = r[~np.isnan(r)]
    if len(r) < 5:
        return float(np.nan)
    return float(np.median(np.abs(r - np.median(r))) * 1.4826) or float(np.std(r)) or 1.0


def fit(df: pd.DataFrame, iterations: int = 4, part_z: float = 3.0, hour_z: float = 5.0) -> Baseline:
    y = df["kwh"].to_numpy(float)
    valid = ~np.isnan(y)
    groups = [g.index.to_numpy() for _, g in df.groupby(["work", "h"])]
    groups = [g[valid[g]] for g in groups]
    mask = valid.copy()
    key_hour = df["work"].astype(int).to_numpy() * 100 + df["h"].to_numpy()
    part_key = df["date"].astype("int64").to_numpy() // 10**9 * 10 + df["part"].map(
        {"gecə": 0, "səhər tezdən": 1, "iş saatları": 2, "axşam": 3}
    ).to_numpy()

    for _ in range(iterations):
        th, tc, cp = _changepoint(df, mask, groups)
        ml = _ml(df, mask)
        exp = 0.5 * cp + 0.5 * ml
        r = y - exp
        sig = _sigma_by_hour(r, mask, key_hour)
        z = r / sig
        # day-part score: summed residual over its own expected noise
        s = pd.DataFrame({"k": part_key, "r": r, "v": sig**2})
        agg = s.groupby("k").agg(r=("r", "sum"), v=("v", "sum"))
        zp = (agg["r"] / np.sqrt(agg["v"])).reindex(part_key).to_numpy()
        new_mask = valid & (np.abs(zp) < part_z) & (np.abs(z) < hour_z)
        if (new_mask == mask).all():
            break
        mask = new_mask

    th, tc, cp = _changepoint(df, mask, groups)
    ml = _ml(df, mask)
    exp = 0.5 * cp + 0.5 * ml
    sig = _sigma_by_hour(y - exp, mask, key_hour)
    cv = {
        "changepoint_mae": float(np.nanmean(np.abs(y - cp)[mask])),
        "ml_mae": float(np.nanmean(np.abs(y - ml)[mask])),
        "ensemble_mae": float(np.nanmean(np.abs(y - exp)[mask])),
        "clean_share": float(mask.mean()),
    }
    return Baseline(exp, sig, mask, th, tc, cp, ml, cv)


def _sigma_by_hour(r, mask, key):
    out = np.empty(len(r))
    for k in np.unique(key):
        idx = key == k
        s = _robust_sigma(r[idx & mask])
        if np.isnan(s):
            s = _robust_sigma(r[idx])
        out[idx] = max(s, 0.5)
    return out


def fit_offhours_reference(df: pd.DataFrame, clean: np.ndarray) -> np.ndarray:
    """Model of an *unoccupied* building hour, learnt from workday off-hours only
    (nights/early mornings of working days, the best-managed state of the building),
    then applied to every hour. Used for cross-regime checks: a non-working day should
    look like a workday night, not like something in between."""
    off = df["work"].to_numpy() & ((df["h"] <= 6) | (df["h"] >= 21)).to_numpy()
    m = off & clean & ~np.isnan(df["kwh"].to_numpy(float))
    T = df["temp"].to_numpy(float)
    best = None
    for th in TH_GRID + [18.0]:
        for tc in TC_GRID:
            if tc <= th:
                continue
            X = np.column_stack([np.ones_like(T), np.clip(th - T, 0, None), np.clip(T - tc, 0, None)])
            b = _ridge(X[m], df["kwh"].to_numpy(float)[m])
            sse = float(((df["kwh"].to_numpy(float)[m] - X[m] @ b) ** 2).sum())
            if best is None or sse < best[0]:
                best = (sse, X @ b)
    return best[1]
