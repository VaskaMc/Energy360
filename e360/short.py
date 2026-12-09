"""Short events for people to check: spikes (1–3 h) and multi-day early-start / evening-overrun runs.

Benched in ml/short_events.py (ml/README.md, "Short events"): too many false rows to add to the table
automatically (precision 0.07–0.17 on held-out synthetic years), so the app shows them as candidates on the
review page (backend/review.py), and a person decides from the chart. On the organisers' dataset 1 there are none.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import ingest

NONWORK = "qeyri-iş günü"
P = dict(win=10, z=5.0, max_h=3, min_rel=0.25, iso_z=2.5, min_kwh=40.0,
         sh_unit=2.0, sh_bridge=1.0, sh_run=8.0, sh_min_days=5, sh_min_kwh=60.0, sh_free=0.5)
SHOULDER = {"səhər tezdən": range(5, 8), "axşam": range(18, 23)}


def detect_shoulder(df: pd.DataFrame, pred: np.ndarray, sigma: np.ndarray, taken: np.ndarray, p: dict | None = None) -> list[dict]:
    """Multi-day runs where working days' early-morning or evening hours sit above the expectation.

    One unit = one working day × one shoulder part; its z is the summed residual over the part's hours that no
    engine row explains, over the root of their summed variance. Units at z ≥ sh_unit start or continue a run, a single
    weaker unit (≥ sh_bridge) between two strong ones keeps it going, and a run is kept when it lasts sh_min_days
    working days and its combined z reaches sh_run.
    """
    p = {**P, **(p or {})}
    r = df["kwh"].to_numpy(float) - pred
    h = df["h"].to_numpy()
    w = df["work"].to_numpy(bool)
    dates = pd.to_datetime(df["date"]).to_numpy()
    day = np.arange(len(df)) // 24
    rows = []
    for part, hrs in SHOULDER.items():
        m = w & np.isin(h, list(hrs))
        units = []  # (day, z, kwh, hour idx)
        for d in np.unique(day[m]):
            idx = np.flatnonzero(m & (day == d))
            free = idx[~taken[idx]]
            if len(free) < max(1, p["sh_free"] * len(idx)):
                units.append((d, np.nan, 0.0, free))
                continue
            zu = r[free].sum() / np.sqrt((sigma[free] ** 2).sum() + 1e-9)
            units.append((d, zu, float(np.clip(r[free], 0, None).sum()), free))
        k = 0
        while k < len(units):
            if not (units[k][1] >= p["sh_unit"]):
                k += 1
                continue
            j = k
            while j + 1 < len(units):
                if units[j + 1][1] >= p["sh_unit"]:
                    j += 1
                elif j + 2 < len(units) and units[j + 1][1] >= p["sh_bridge"] and units[j + 2][1] >= p["sh_unit"]:
                    j += 2
                else:
                    break
            run = units[k:j + 1]
            zs = np.array([u[1] for u in run])
            ztot = np.nansum(zs) / np.sqrt(len(run))
            kwh = float(sum(u[2] for u in run))
            if len(run) >= p["sh_min_days"] and ztot >= p["sh_run"] and kwh >= p["sh_min_kwh"]:
                hours = np.concatenate([u[3] for u in run])
                rows.append(dict(start=str(pd.Timestamp(dates[run[0][3][0]]).date()) if len(run[0][3]) else str(pd.Timestamp(dates[run[0][0] * 24]).date()),
                                 end=str(pd.Timestamp(dates[run[-1][0] * 24]).date()), part=part, kwh=kwh, kind="shoulder",
                                 hours=hours, z=float(ztot), n_days=len(run)))
            k = j + 1
    return rows


def local_reference(kwh: np.ndarray, work: np.ndarray, skip: np.ndarray, win: int) -> tuple[np.ndarray, np.ndarray]:
    """Median and robust spread of the same hour on the ±win nearest days of the same kind (excluding the day)."""
    nd = len(kwh) // 24
    K = kwh[: nd * 24].reshape(nd, 24)
    W = work[: nd * 24].reshape(nd, 24)[:, 12]  # the day's kind
    S = skip[: nd * 24].reshape(nd, 24)
    ref = np.full((nd, 24), np.nan)
    spr = np.full((nd, 24), np.nan)
    for d in range(nd):
        same = np.flatnonzero(W == W[d])
        same = same[same != d]
        near = same[np.argsort(np.abs(same - d), kind="stable")[: 2 * win]]
        if len(near) < 4:
            continue
        vals = K[near].copy()
        vals[S[near]] = np.nan
        med = np.nanmedian(vals, axis=0)
        mad = np.nanmedian(np.abs(vals - med), axis=0) * 1.4826
        ref[d], spr[d] = med, mad
    return ref.ravel(), spr.ravel()


def detect(df: pd.DataFrame, taken: np.ndarray, p: dict | None = None) -> list[dict]:
    """Rows (start, end, part, kwh, hours) for isolated 1–max_h hour bursts the engine did not explain."""
    p = {**P, **(p or {})}
    kwh = df["kwh"].to_numpy(float)
    work = df["work"].to_numpy(bool)
    ref, spr = local_reference(kwh, work, taken, int(p["win"]))
    spr = np.maximum(spr, np.maximum(0.03 * ref, 1.0))
    r = kwh - ref
    z = r / spr
    hot = (z >= p["z"]) & (r >= p["min_rel"] * ref) & ~taken & np.isfinite(z)
    rows, i, n = [], 0, len(kwh)
    while i < n:
        if not hot[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and (hot[j + 1] or (z[j + 1] >= p["iso_z"] and not taken[j + 1])) and j + 1 - i < p["max_h"] + 2:
            j += 1
        L = j - i + 1
        before = z[max(0, i - 2):i]
        after = z[j + 1:j + 3]
        isolated = L <= p["max_h"] and np.all(np.nan_to_num(before) < p["iso_z"]) and np.all(np.nan_to_num(after) < p["iso_z"])
        exc = float(np.clip(r[i:j + 1], 0, None).sum())
        if isolated and exc >= p["min_kwh"]:
            h0 = int(df["h"].iloc[i])
            part = ingest.part_of_day(h0) if work[i] else NONWORK
            d = str(pd.Timestamp(df["date"].iloc[i]).date())
            rows.append(dict(start=d, end=d, part=part, kwh=exc, kind="short", hours=np.arange(i, j + 1),
                             z=float(np.nanmax(z[i:j + 1])), first_hour=h0, n_hours=L))
        i = j + 1
    return rows
