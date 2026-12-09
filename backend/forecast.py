"""Prediction features on a stored analysis: early warning replay, degradation trajectory, 30-day forecast.

Everything here reads only the stored result (``series`` + ``episodes``), so it works for any analysis,
including ones re-run with a user model (backend/arena.py). The early-warning replay ignores the stored baseline
(out-of-fold, so it has seen later months) and refits its own model on the past at every midnight. Nothing touches the network except the optional
Open-Meteo call in the forecast, which falls back to climatology on any error.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from typing import Annotated

import httpx
import numpy as np
import pandas as pd
from fastapi import APIRouter, Query

# import backend.main first (uvicorn does); it includes this router after defining these names
from .main import BASE, Analysis, fail

router = APIRouter()

OFF_DAY = "Qeyri-iş günü"
WORK_HOUR = "İş saatı"
OFF_HOUR = "Qeyri-iş saatı"
NONWORK = "qeyri-iş günü"
ALLDAY = "bütün gün"
DEFAULT_TARIFF = 0.125
BAKU = (40.41, 49.87)


# ---------------------------------------------------------------- shared helpers (also used by arena.py)


def part_of_day(h: int) -> str:
    if h >= 23 or h < 5:
        return "gecə"
    if h < 8:
        return "səhər tezdən"
    if h < 18:
        return "iş saatları"
    return "axşam"


def frame(a: dict) -> pd.DataFrame:
    """Stored hourly series → DataFrame with calendar columns (local time, naive)."""
    s = pd.DataFrame(a["series"])
    s["ts"] = pd.to_datetime(s["timestamp"].str[:19])
    s["date"] = s["ts"].dt.normalize()
    s["h"] = s["ts"].dt.hour
    s["dow"] = s["ts"].dt.dayofweek
    s["month"] = s["ts"].dt.month
    s["doy"] = s["ts"].dt.dayofyear
    off = (s["regime"] == OFF_DAY).groupby(s["date"]).transform("all")
    s["work"] = ~off.to_numpy()
    s["part"] = s["h"].map(part_of_day)
    s = s.rename(columns={"temperature": "temp", "occupancy": "occ"})
    return s


def tariff(a: dict) -> float:
    return float((a.get("building") or {}).get("tariff") or DEFAULT_TARIFF)


def episode_mask(f: pd.DataFrame, ep: dict) -> np.ndarray:
    d = f["date"].to_numpy()
    rng = (d >= np.datetime64(ep["start_date"])) & (d <= np.datetime64(ep["end_date"]))
    work = f["work"].to_numpy()
    part = ep.get("part_of_day")
    if ep.get("kind") == "nonwork_uplift" or part == NONWORK:
        return rng & ~work
    if part == ALLDAY:
        return rng
    return rng & work & (f["part"].to_numpy() == part)


def episode_hours(f: pd.DataFrame, ep: dict) -> tuple[np.ndarray, np.ndarray]:
    """Row indices and per-hour excess kWh of one finding.

    The stored episode keeps dates, day-part and kWh per month, not the hour list, so the hours are rebuilt
    from (date range, day-part, work/non-work) and each month's kWh is spread over that month's hours in
    proportion to the positive residual (uniformly for the chronic non-working-day uplift, which the
    per-hour baseline absorbs). Monthly totals therefore match the finding exactly."""
    idx = np.flatnonzero(episode_mask(f, ep))
    if not len(idx):
        return idx, np.zeros(0)
    resid = (f["actual"].to_numpy() - f["baseline"].to_numpy())[idx]
    w = np.ones(len(idx)) if ep.get("kind") == "nonwork_uplift" else np.clip(resid, 0, None)
    months = f["ts"].dt.strftime("%Y-%m").to_numpy()[idx]
    monthly = ep.get("monthly_kwh") or {}
    if not monthly:
        monthly = {m: 0.0 for m in set(months)}
        monthly[months[0]] = float(ep.get("excess_kwh", 0))
    ex = np.zeros(len(idx))
    for m, kwh in monthly.items():
        sel = months == m
        if not sel.any():
            continue
        ws = w[sel]
        ex[sel] = kwh * (ws / ws.sum() if ws.sum() > 1e-9 else np.full(sel.sum(), 1 / sel.sum()))
    return idx, ex


def finding_mask(f: pd.DataFrame, episodes: list[dict], chronic: bool = False) -> np.ndarray:
    """Hours inside findings. The chronic non-working-day uplift covers every non-working day; by default it is
    not counted, otherwise no non-working day would be left to fit or score a model on."""
    m = np.zeros(len(f), bool)
    for ep in episodes:
        if ep.get("kind") == "nonwork_uplift" and not chronic:
            continue
        m |= episode_mask(f, ep)
    return m


def scores(y: np.ndarray, p: np.ndarray) -> dict:
    """ASHRAE Guideline 14 CV(RMSE) and NMBE (in %, n-1 degrees of freedom), plus MAE and R²."""
    y, p = np.asarray(y, float), np.asarray(p, float)
    n, mean = len(y), float(np.mean(y))
    e = y - p
    return dict(
        cv_rmse=round(100 * math.sqrt(float(np.sum(e**2)) / max(n - 1, 1)) / mean, 2),
        nmbe=round(100 * float(np.sum(e)) / (max(n - 1, 1) * mean), 2),
        mae=round(float(np.mean(np.abs(e))), 3),
        r2=round(1 - float(np.sum(e**2)) / float(np.sum((y - mean) ** 2)), 4),
        n_hours=int(n),
    )


def is_workday_fn(f: pd.DataFrame):
    """Workday for any date: the stored calendar when the date is in the data, otherwise Mon–Fri minus the
    fixed-date holidays seen in the stored year (a weekday that was a non-working day there)."""
    known = dict(zip(f["date"].dt.date, f["work"]))
    holidays = {(d.month, d.day) for d, w in known.items() if not w and d.weekday() < 5}

    def work(d: date) -> bool:
        if d in known:
            return bool(known[d])
        return d.weekday() < 5 and (d.month, d.day) not in holidays

    return work


def daily_excess(f: pd.DataFrame, ep: dict) -> pd.Series:
    idx, ex = episode_hours(f, ep)
    return pd.Series(ex).groupby(f["date"].to_numpy()[idx]).sum()


def _applies(ep: dict, workday: bool) -> bool:
    part = ep.get("part_of_day")
    if ep.get("kind") == "nonwork_uplift" or part == NONWORK:
        return not workday
    return True if part == ALLDAY else workday


# ---------------------------------------------------------------- early warning (causal replay)
#
# "If Energy360 had been running, when would it have raised the alarm?" The year is replayed day by day and
# hour by hour, and nothing at hour t uses data after t:
#   * the expectation is the engine's V2 design (per regime and hour, temperature hinges, occupancy) plus a
#     temperature slope per hour and a post-weekend restart term, refitted every midnight on the past only, and held
#     flat outside the temperatures already seen; the stored baseline is NOT used (it is out-of-fold: the model for
#     March saw April to December);
#   * hours judged as waste stay out of training (self-cleaning) unless the deviation fills most of 10 days, which
#     is then learnt as a change (the first warm season, a new schedule);
#   * sigma comes from the past one-day-ahead errors of that same model (clean hours only);
#   * k, h, the warm-up and the unseen-weather rule are constants chosen on synthetic train years
#     (ml/early_warning.py), never on the file being replayed;
#   * the chronic non-working-day check compares the last 21 days of non-working days with workday nights,
#     using only those past hours.
# The stored findings are used only afterwards, to say which alarm belongs to which finding and to count the
# alarms that belong to none.

# Settings chosen on 80 synthetic train years (python -m ml.early_warning synth --tune --sub 80): the largest
# avoidable-kWh share with ≤ 2 false alarms per year. Nothing here is fitted to the file being replayed.
EW = dict(
    k=1.0,  # CUSUM allowance, in sigma
    h=40.0,  # CUSUM threshold
    warmup_days=14,  # no alarm and no self-cleaning before this much history
    ridge=1.0,  # ridge on the regime-level weather/occupancy slopes (hour intercepts: 1e-2, as detector_v2)
    cell_ridge=1.0,  # ridge on the per-(regime, hour) temperature slopes
    forget=1.0,  # daily discount of past days in the fit (1 = expanding window)
    clamp=True,  # outside the temperatures already seen, predict as at the edge (no linear extrapolation)
    sigma_n=40,  # sigma per (regime, hour) from its last N clean one-day-ahead errors
    sigma_from_day=7,  # errors of the first week's model are not representative
    support_c=2,  # an hour is judged only if the model has seen its weather:
    support_min=48,  # ≥ support_min past training hours of the same regime within ±support_c °C
    hour_z=3.5,  # self-cleaning, as detector_v2.fit_block_trimmed_huber: an hour above this z
    block_z=2.8,  # ... or a (day, regime) block whose summed z / √n is above this stays out of training
    huber=1.345,
    release_days=7,  # ... unless that happens on this many of the regime's last 10 days: then it is learnt
    chronic_days=21,  # chronic non-working-day check: days of evidence
    chronic_rearm_days=14,
)
CHRONIC_EVIDENCE_DAYS = EW["chronic_days"]
K_CUSUM = EW["k"]
_HINGES = [(th, tc) for th in (8.0, 10.0, 12.0, 14.0, 16.0, 18.0) for tc in (16.0, 18.0, 20.0, 22.0, 24.0, 26.0) if tc > th]
_KNOTS = (4.0, 8.0, 12.0, 16.0, 20.0, 24.0, 28.0)  # detector_v2.TEMP_KNOTS
_NCOL = 72 + 3 * 10 + 2 + 72 + 48 + 2

# Measured by `python -m ml.early_warning synth|bdg2` on data never used to choose the settings (fixed here; the
# route does not re-measure). Shares are of planted anomalies; avoidable = planted kWh from alarm + 24 h on, over
# all planted kWh; false alarms = alarm bursts outside every planted anomaly ± 1 day, per year after the warm-up.
# "leaky" is the replay this one replaced (stored out-of-fold baseline + per-file threshold). See ml/README.md.
EW_VALIDATION: dict = {
    "synthetic": dict(
        split="held-out synthetic years (seed % 5 == 0), derived from dataset 1",
        years=300, anomalies=935,
        honest=dict(alerted=0.530, within_1d=0.158, within_3d=0.252, within_7d=0.366, median_lead_days=3.1,
                    false_alarms_per_year=1.97, avoidable_share=0.602),
        leaky=dict(alerted=0.827, within_1d=0.554, within_3d=0.621, within_7d=0.681, median_lead_days=0.2,
                   false_alarms_per_year=5.82, avoidable_share=0.838),
    ),
    "bdg2": dict(
        split="BDG2 held-out buildings (index % 5 == 0): real meters with planted waste, cold start on one year",
        buildings=65, years=195, anomalies=585,
        honest=dict(alerted=0.644, within_1d=0.280, within_3d=0.386, within_7d=0.489, median_lead_days=1.4,
                    false_alarms_per_year=0.59, avoidable_share=0.800),
        leaky=dict(alerted=0.884, within_1d=0.624, within_3d=0.708, within_7d=0.779, median_lead_days=0.1,
                   false_alarms_per_year=1.26, avoidable_share=0.909),
        # 28 of those buildings also have 2016: replaying 2017 after a year of history (no cold start)
        with_history=dict(buildings=28, years=84, anomalies=272, alerted=0.717, within_1d=0.287, within_3d=0.434,
                          within_7d=0.544, median_lead_days=1.5, false_alarms_per_year=0.76, avoidable_share=0.853),
    ),
    "measured": "2026-12-08",
}


def causal24(temp: np.ndarray) -> np.ndarray:
    """Mean temperature of the current and 23 previous hours (detector_v2's causal daily temperature)."""
    cs = np.cumsum(np.insert(temp, 0, 0.0))
    i = np.arange(len(temp))
    lo = np.maximum(0, i - 23)
    return (cs[i + 1] - cs[lo]) / (i - lo + 1)


def design_causal(g, hours, temp, t24, occ, ao) -> np.ndarray:
    """detector_v2.build_design_matrix with fixed columns, plus a temperature slope per (regime, hour).

    Columns: 72 (regime, hour) intercepts; per regime: temperature, 24-h temperature, 7 hinges, occupancy; the two
    work-hour occupancy × hot/cold interactions; 72 (regime, hour) temperature slopes; for the first workday after
    a non-working day (`ao`), 48 workday hour shifts and a hot/cold pick-up term (a building restarting after a
    weekend setback). The per-hour slopes matter when the model is fitted on a few months only: one slope per
    regime is dominated by the big shoulder hours and, extrapolated into spring, sends the night load to zero."""
    n = len(g)
    r = np.arange(n)
    cell = g * 24 + hours
    tl = (temp - 18.0) / 10.0
    X = np.zeros((n, _NCOL))
    X[r, cell] = 1.0
    base = 72 + g * 10
    X[r, base] = tl
    X[r, base + 1] = (t24 - 18.0) / 10.0
    for j, k in enumerate(_KNOTS):
        X[r, base + 2 + j] = np.maximum(0.0, temp - k) / 10.0
    X[r, base + 9] = occ / 1000.0
    w = g == 0
    X[w, 102] = occ[w] / 1000.0 * np.maximum(0.0, temp[w] - 22.0) / 10.0
    X[w, 103] = occ[w] / 1000.0 * np.maximum(0.0, 14.0 - temp[w]) / 10.0
    X[r, 104 + cell] = tl
    a = np.asarray(ao, bool) & (g < 2)
    X[a, 176 + cell[a]] = 1.0
    X[a, 224] = np.maximum(0.0, temp[a] - 20.0) / 10.0
    X[a, 225] = np.maximum(0.0, 12.0 - temp[a]) / 10.0
    return X


def causal_replay(ts, y, temp, occ, regime, p: dict | None = None) -> dict:
    """One-day-ahead expectation, sigma and z for every hour, each computed from earlier days only.

    Returns pred, sigma, z (0 where not judged), judged (past warm-up and weather already seen), novel (weather
    not seen yet), admitted (hour used for training afterwards), day index and hour of day."""
    p = {**EW, **(p or {})}
    ts = np.asarray(ts, "datetime64[h]")
    y, temp, occ, regime = (np.asarray(y, float), np.asarray(temp, float), np.asarray(occ, float),
                            np.asarray(regime).astype(str))
    n = len(y)
    dd = ts.astype("datetime64[D]")
    hours = (ts - dd.astype("datetime64[h]")).astype(int)
    day = (dd - dd[0]).astype(int)
    g = np.where(regime == WORK_HOUR, 0, np.where(regime == OFF_HOUR, 1, 2))
    t24 = causal24(temp)
    # first workday after a non-working day (known from the calendar, not from the meter)
    off_day = pd.Series(g == 2).groupby(day).transform("all").to_numpy()
    first = np.flatnonzero(np.r_[True, day[1:] != day[:-1]])
    prev_off = np.r_[False, off_day[first][:-1]]  # per day: was the previous day non-working?
    ao = ~off_day & np.repeat(prev_off, np.diff(np.r_[first, n]))
    X = design_causal(g, hours, temp, t24, occ, ao)
    lam = np.r_[np.full(72, 1e-2), np.full(32, float(p["ridge"])), np.full(72, float(p["cell_ridge"])),
                np.full(48, 1.0), np.full(2, float(p["ridge"]))]
    lam = np.diag(lam)
    A, b, beta = np.zeros((_NCOL, _NCOL)), np.zeros(_NCOL), None
    pred, sig, z = np.full(n, np.nan), np.full(n, np.nan), np.zeros(n)
    judged, admitted, novel = np.zeros(n, bool), np.zeros(n, bool), np.zeros(n, bool)
    admit_day = np.full(n, -1)  # day on which an hour entered the training set (-1: never)
    cell = g * 24 + hours
    N = int(p["sigma_n"])
    buf, fill = np.full((72, N), np.nan), np.zeros(72, int)
    s_cell, s_reg = np.full(72, np.nan), np.full(3, np.nan)
    tbin = np.clip(np.floor(temp).astype(int) + 50, 0, 109)  # 1 °C bins
    hist = np.zeros((3, 110))
    lo_t, hi_t = np.full(72, np.inf), np.full(72, -np.inf)  # temperature range of the training hours, per cell
    c, W = int(p["support_c"]), int(p["warmup_days"])
    flags, quarantine = [[], [], []], [[], [], []]  # per regime: block flags and excluded rows of its last 10 days
    starts = np.flatnonzero(np.r_[True, day[1:] != day[:-1]])
    for a0, a1 in zip(starts, np.r_[starts[1:], n]):
        d, sl = int(day[a0]), slice(a0, a1)
        yd, gd = y[sl], g[sl]
        m = a1 - a0
        if beta is not None:
            if p["clamp"]:
                lo, hi = lo_t[cell[sl]], hi_t[cell[sl]]
                lo, hi = np.where(np.isfinite(lo), lo, -99.0), np.where(np.isfinite(hi), hi, 99.0)
                Xd = design_causal(gd, hours[sl], np.clip(temp[sl], lo, hi), np.clip(t24[sl], lo, hi), occ[sl], ao[sl])
            else:
                Xd = X[sl]
            pr = np.maximum(0.0, Xd @ beta)
            sc = s_cell[cell[sl]]
            sc = np.where(np.isfinite(sc), sc, s_reg[gd])
            s = np.maximum(np.where(np.isfinite(sc), sc, 0.1 * pr), np.maximum(1.0, 0.02 * pr))
            cs = np.cumsum(hist, axis=1)
            hb, lb = np.minimum(tbin[sl] + c, 109), tbin[sl] - c - 1
            sup = cs[gd, hb] - np.where(lb >= 0, cs[gd, np.maximum(lb, 0)], 0.0)
            nov = sup < p["support_min"]
            zz = (yd - pr) / s
            ok = (d >= W) & ~nov
            pred[sl], sig[sl], novel[sl], judged[sl] = pr, s, nov, ok
            z[sl] = np.where(ok, zz, 0.0)
        late = []
        if beta is None or d < W:
            adm, w = np.ones(m, bool), np.ones(m)
        else:  # self-cleaning; hours in weather the model has not seen cannot be judged, so they teach it
            bad = zz > p["hour_z"]
            for k in range(3):
                gm = gd == k
                if not gm.any():
                    continue
                flagged = gm.sum() >= 4 and zz[gm].sum() / math.sqrt(gm.sum()) > p["block_z"]
                if flagged:
                    bad |= gm
                bad &= ~(nov & gm)
                flags[k] = (flags[k] + [flagged])[-10:]
                quarantine[k] = (quarantine[k] + [a0 + np.flatnonzero(bad & gm)])[-10:]
                if sum(flags[k]) >= p["release_days"]:
                    # a deviation on most of the last 10 days has long been alarmed; kept out of training, the
                    # model would never catch up with a change it could not know (e.g. the first warm season)
                    bad &= ~gm
                    late += [i for q in quarantine[k][:-1] for i in q.tolist()]
                    flags[k], quarantine[k] = [], []
            adm = ~bad
            w = np.where(nov, 1.0, np.minimum(1.0, p["huber"] * s / np.maximum(np.abs(yd - pr), 1e-9)))
        admitted[sl] = adm
        admit_day[a0:a1][adm] = d
        if beta is not None and d >= p["sigma_from_day"]:
            for i in np.flatnonzero(adm):
                cc = cell[a0 + i]
                buf[cc, fill[cc] % N] = yd[i] - pr[i]
                fill[cc] += 1
            touched = np.unique(cell[sl][adm])
            if len(touched):
                cnt = np.minimum(fill[touched], N)
                v = buf[touched]
                med = np.nanmedian(v, axis=1)
                mad = np.nanmedian(np.abs(v - med[:, None]), axis=1)
                s_cell[touched] = np.where(cnt >= 8, 1.4826 * mad, np.nan)
                for k in np.unique(gd[adm]):
                    vals = buf[k * 24 : k * 24 + 24]
                    vals = vals[np.isfinite(vals)]
                    if len(vals) >= 12:
                        s_reg[k] = 1.4826 * float(np.median(np.abs(vals - np.median(vals))))
        if p["forget"] < 1.0:  # older days weigh less: the model follows the season instead of averaging it
            A *= p["forget"]
            b *= p["forget"]
            hist *= p["forget"]
        Xa, wa = X[sl][adm], w[adm]
        A += (Xa * wa[:, None]).T @ Xa
        b += Xa.T @ (wa * yd[adm])
        if late:
            late = np.array(late, int)
            admitted[late] = True
            admit_day[late] = d
            A += X[late].T @ X[late]
            b += X[late].T @ y[late]
        else:
            late = np.zeros(0, int)
        beta = np.linalg.solve(A + lam, b)
        for rows in (np.arange(a0, a1)[adm], late):
            if len(rows):
                np.add.at(hist, (g[rows], tbin[rows]), 1)
                cr = cell[rows]
                np.fmin.at(lo_t, cr, np.minimum(temp[rows], t24[rows]))
                np.fmax.at(hi_t, cr, np.maximum(temp[rows], t24[rows]))
    return dict(pred=pred, sigma=sig, z=z, judged=judged, novel=novel, admitted=admitted, admit_day=admit_day, day=day,
                hour=hours, g=g)


def cusum_alarms(z: np.ndarray, regime: np.ndarray, h: float, k: float = K_CUSUM, judged: np.ndarray | None = None) -> np.ndarray:
    """One-sided CUSUM per regime, hours replayed in time order; each statistic sees only past hours of its regime.
    Hours that cannot be judged are skipped. The statistic resets after an alarm."""
    out = []
    for g in np.unique(regime):
        sel = regime == g if judged is None else (regime == g) & judged
        s = 0.0
        for i, v in zip(np.flatnonzero(sel).tolist(), (z[sel] - k).tolist()):
            s = s + v if s + v > 0 else 0.0
            if s > h:
                out.append(i)
                s = 0.0
    return np.sort(np.array(out, int))


def alarm_events(alarms: np.ndarray, gap: int = 24) -> np.ndarray:
    """First alarm of each burst (alarms closer than `gap` hours belong to the same event)."""
    ev, last = [], -(10**9)
    for i in alarms:
        if i - last > gap:
            ev.append(i)
        last = i
    return np.array(ev, int)


def chronic_alarms(day, hours, y, temp, work, admit_day, p: dict | None = None) -> np.ndarray:
    """Causal version of the engine's non-working-day check (e360/detect.find_nonwork_uplift): at the end of each
    day, non-working days of the last `chronic_days` days are compared with workday nights (h ≤ 6 or ≥ 21) at the
    same weather; the weather reference is fitted on the workday nights that had entered the training set by then
    (`admit_day` from causal_replay: an hour released from quarantine later counts only from then). The test is on daily means
    (≥ 4 non-working days, ≥ 8 workdays): uplift above max(2 kWh/h, 6 % of the non-working level) and 3 standard
    errors. An alarm is raised at the end of the first such day and re-armed after `chronic_rearm_days` negative
    days."""
    p = {**EW, **(p or {})}
    L = int(p["chronic_days"])
    n = len(y)
    work = np.asarray(work, bool)
    night = work & ((hours <= 6) | (hours >= 21))
    train = night & (admit_day >= 0)
    # normal equations of [1, heating hinge, cooling hinge] for every hinge pair, accumulated by the day each hour
    # entered the training set
    F = np.stack([np.stack([np.ones(n), np.maximum(th - temp, 0), np.maximum(temp - tc, 0)], 1) for th, tc in _HINGES])
    nd = int(day.max()) + 1
    rows = np.flatnonzero(train)
    ad = admit_day[rows]
    Fr = F[:, rows]
    xx = (Fr[:, :, :, None] * Fr[:, :, None, :]).reshape(len(_HINGES), len(rows), 9)
    xy = Fr * y[rows][None, :, None]
    cxx = np.cumsum(np.stack([[np.bincount(ad, xx[j, :, q], minlength=nd) for q in range(9)]
                              for j in range(len(_HINGES))]), axis=2).transpose(0, 2, 1).reshape(len(_HINGES), nd, 3, 3)
    cxy = np.cumsum(np.stack([[np.bincount(ad, xy[j, :, q], minlength=nd) for q in range(3)]
                              for j in range(len(_HINGES))]), axis=2).transpose(0, 2, 1)
    cyy = np.cumsum(np.bincount(ad, y[rows] ** 2, minlength=nd))
    cnt = np.cumsum(np.bincount(ad, minlength=nd))
    starts = np.flatnonzero(np.r_[True, day[1:] != day[:-1]])
    ends = np.r_[starts[1:], n]
    out, armed, neg = [], True, 0
    for a0, a1 in zip(starts, ends):
        d = int(day[a0])
        if d < L - 1 or cnt[d] < 48:
            continue
        e = a1 - 1
        best = None
        for j in range(len(_HINGES)):
            bj = np.linalg.solve(cxx[j, d] + 1e-3 * np.eye(3), cxy[j, d])
            sse = cyy[d] - 2 * bj @ cxy[j, d] + bj @ cxx[j, d] @ bj
            if best is None or sse < best[0]:
                best = (sse, j, bj)
        _, j, bj = best
        lo = np.searchsorted(day, d - L + 1)
        win = slice(lo, a1)
        dv = y[win] - F[j, win] @ bj
        nw, wo = ~work[win], night[win]
        # one number per day: hours of a day are strongly autocorrelated, days much less
        dk = day[win] - day[lo]
        u = np.bincount(dk[nw], dv[nw], minlength=L)[np.bincount(dk[nw], minlength=L) > 0] / \
            np.bincount(dk[nw], minlength=L)[np.bincount(dk[nw], minlength=L) > 0]
        v = np.bincount(dk[wo], dv[wo], minlength=L)[np.bincount(dk[wo], minlength=L) > 0] / \
            np.bincount(dk[wo], minlength=L)[np.bincount(dk[wo], minlength=L) > 0]
        positive = False
        if len(u) >= 4 and len(v) >= 8:
            mad = lambda x: 1.4826 * float(np.median(np.abs(x - np.median(x))))  # noqa: E731
            diff = float(np.median(u) - np.median(v))
            se = 1.25 * math.sqrt(mad(u) ** 2 / len(u) + mad(v) ** 2 / len(v))
            thr = max(2.0, 0.06 * float(np.median(y[win][nw])))
            positive = diff > thr and diff > 3.0 * se
        if positive and armed:
            out.append(e)
            armed, neg = False, 0
        elif not positive:
            neg += 1
            if neg >= p["chronic_rearm_days"]:
                armed = True
    return np.array(out, int)


def replay_alarms(ts, y, temp, occ, regime, p: dict | None = None) -> dict:
    """Causal replay + CUSUM + chronic check: everything the route needs, from the raw hourly columns only."""
    p = {**EW, **(p or {})}
    R = causal_replay(ts, y, temp, occ, regime, p)
    regime = np.asarray(regime).astype(str)
    R["alarms"] = cusum_alarms(R["z"], regime, p["h"], p["k"], R["judged"])
    R["chronic"] = chronic_alarms(R["day"], R["hour"], np.asarray(y, float), np.asarray(temp, float),
                                  regime != OFF_DAY, R["admit_day"], p)
    return R


def _first_alarm(idx: np.ndarray, regime: np.ndarray, alarms: np.ndarray) -> int | None:
    """First alarm inside a finding's span, in one of its regimes; an alarm on the finding's own hours wins."""
    if not len(idx) or not len(alarms):
        return None
    regs = set(regime[idx])
    cand = alarms[(alarms >= idx.min()) & (alarms <= idx.max())]
    own = set(idx.tolist())
    cand = [i for i in cand if regime[i] in regs and i in own] or [i for i in cand if regime[i] in regs]
    return int(cand[0]) if cand else None


def _method_text(lag_hours: int) -> str:
    v = (EW_VALIDATION.get("synthetic") or {}).get("honest")
    check = (
        f" Yoxlama: modelin görmədiyi {EW_VALIDATION['synthetic']['years']} sintetik ildə əkilmiş itkilərin "
        f"{100 * v['alerted']:.0f} %-i siqnal aldı, artıq enerjinin {100 * v['avoidable_share']:.0f} %-inin qarşısı "
        "alına bilərdi; "
        f"ildə {v['false_alarms_per_year']:.1f} yalançı siqnal."
        if v else ""
    )
    return (
        "İl gün-gün, saat-saat yenidən oynadılır və heç bir addımda gələcək məlumat istifadə olunmur. Gözlənilən "
        "istehlak modeli hər gecə yarısı yalnız keçmiş saatlarla yenidən öyrədilir; itki kimi görünən saatlar "
        "öyrənməyə qatılmır (son 10 günün 7-də davam edən sapma isə yeni norma sayılır). Sapma keçmiş günlərin "
        f"proqnoz xətası ilə ölçülür və hər rejim üzrə toplanır (CUSUM, k={EW['k']:g}, h={EW['h']:g}). Bu hədlər "
        "fayla görə yox, əvvəlcədən sintetik binalarda seçilib. "
        f"İlk {EW['warmup_days']} gün model öyrənir və siqnal vermir; hələ görmədiyi havada da siqnal vermir. "
        f"Qeyri-iş günləri son {EW['chronic_days']} gündə iş günü gecələri ilə müqayisə olunur. "
        f"Qarşısı alına bilən enerji = siqnaldan {lag_hours} saat sonra başlayan artıq istehlak." + check
    )


def early_warning(a: dict, lag_hours: int = 24) -> dict:
    f = frame(a)
    eps = a["episodes"]
    regime = f["regime"].to_numpy().astype(str)
    # the stored baseline is not used: it is out-of-fold, i.e. trained on months after the hour being judged
    R = replay_alarms(f["ts"].to_numpy(), f["actual"].to_numpy(float), f["temp"].to_numpy(float),
                      f["occ"].to_numpy(float), regime)
    alarms, chronic = R["alarms"], R["chronic"]
    ts = f["ts"]
    tsv = ts.to_numpy()
    d = f["date"].to_numpy()
    n_days = int(R["day"].max()) + 1
    warm_end = int(np.searchsorted(R["day"], EW["warmup_days"]))
    nonwork_eps = [ep for ep in eps if ep.get("kind") == "nonwork_uplift" or ep.get("part_of_day") == NONWORK]
    # alarms that belong to no finding (1-day margin; the chronic uplift covers every non-working day, so it
    # does not excuse a CUSUM alarm)
    margin = np.zeros(len(f), bool)
    for ep in eps:
        if ep.get("kind") == "nonwork_uplift":
            continue
        margin |= (d >= np.datetime64(ep["start_date"]) - np.timedelta64(1, "D")) & (
            d <= np.datetime64(ep["end_date"]) + np.timedelta64(1, "D"))
    ev = alarm_events(alarms)
    false = int((~margin[ev]).sum()) if len(ev) else 0
    for i in chronic:
        if not any(np.datetime64(ep["start_date"]) <= d[i] <= np.datetime64(ep["end_date"]) for ep in nonwork_eps):
            false += 1
    years = max(n_days - EW["warmup_days"], 1) / 365
    items = []
    for ep in eps:
        idx, ex = episode_hours(f, ep)
        start = pd.Timestamp(ep["start_date"])
        end = pd.Timestamp(ep["end_date"])
        if ep.get("kind") == "nonwork_uplift":
            in_span = chronic[(chronic >= idx.min()) & (chronic <= idx.max())] if len(idx) else chronic[:0]
            alarm = int(in_span[0]) if len(in_span) else None
        else:
            cand = [x for x in (_first_alarm(idx, regime, alarms),
                                _first_alarm(idx, regime, chronic) if ep in nonwork_eps else None) if x is not None]
            alarm = min(cand) if cand else None
        judged = float(R["judged"][idx].mean()) if len(idx) else 0.0
        if alarm is None:
            after_kwh = avoid = 0.0
            alarm_at = lead = None
            later = idx[idx >= warm_end]
            if len(idx) and not len(later):
                status = "warmup"  # over before the model had enough history to judge
            elif len(later) and float(R["novel"][later].mean()) > 0.5:
                status = "unseen_weather"  # mostly in weather the model had not seen yet
            else:
                status = "missed"
        else:
            at = ts.iat[alarm]
            after_kwh = float(ex[tsv[idx] > np.datetime64(at)].sum())
            avoid = float(ex[tsv[idx] >= np.datetime64(at + pd.Timedelta(hours=lag_hours))].sum())
            alarm_at = f["timestamp"].iat[alarm]
            lead = round(max((at - start).total_seconds(), 0.0) / 86400, 2)
            status = "alarm"
        items.append(
            dict(
                ep_id=ep["ep_id"],
                start=ep["start_date"],
                end=ep["end_date"],
                cause_class=ep.get("cause_class"),
                alarm_at=alarm_at,
                lead_days=lead,
                duration_days=(end - start).days + 1,
                excess_kwh=ep["excess_kwh"],
                kwh_after_alarm=round(after_kwh, 1),
                avoidable_kwh=round(max(avoid, 0.0), 1),
                avoidable_azn=round(max(avoid, 0.0) * tariff(a), 2),
                status=status,
                judged_share=round(judged, 3),
            )
        )
    avoid_total = sum(i["avoidable_kwh"] for i in items)
    excess_total = sum(float(i["excess_kwh"]) for i in items)
    return dict(
        method=_method_text(lag_hours),
        causal=True,
        cusum=dict(k=EW["k"], h=EW["h"], regimes=sorted(set(regime.tolist()))),
        warmup_days=EW["warmup_days"],
        lag_hours=lag_hours,
        judged_share=round(float(R["judged"].mean()), 3),
        false_alarms=false,
        false_alarms_per_year=round(false / years, 2),
        total_avoidable_kwh=round(avoid_total, 1),
        total_avoidable_azn=round(avoid_total * tariff(a), 2),
        total_excess_kwh=round(excess_total, 1),
        avoidable_share=round(avoid_total / excess_total, 3) if excess_total > 0 else None,
        validation=EW_VALIDATION,
        items=items,
    )


# ---------------------------------------------------------------- trajectory

TRAJ_MIN_DAYS = 7
TRAJ_MIN_Z = 2.33  # Mann–Kendall, one-sided p < 0.01
TRAJ_THRESHOLD = 0.30
HORIZON = 30


def _fit(ep: dict, f: pd.DataFrame):
    """Theil–Sen line through the daily excess (robust to a partial first/last day) and a Mann–Kendall
    trend test for significance."""
    dx = daily_excess(f, ep)
    work = dict(zip(f["date"], f["work"]))
    dx = dx[[_applies(ep, bool(work[t])) for t in dx.index]]
    if len(dx) < TRAJ_MIN_DAYS:
        return None
    start = pd.Timestamp(ep["start_date"])
    x = np.array([(t - start).days for t in dx.index], float)
    y = dx.to_numpy(float)
    i, j = np.triu_indices(len(x), 1)
    b = float(np.median((y[j] - y[i]) / (x[j] - x[i])))
    c = float(np.median(y - b * x))
    res = y - (c + b * x)
    sst = float(np.sum((y - y.mean()) ** 2))
    r2 = 1 - float(np.sum(res**2)) / sst if sst > 0 else 0.0
    n = len(x)
    s_mk = float(np.sum(np.sign((y[j] - y[i]) * (x[j] - x[i]))))
    var = n * (n - 1) * (2 * n + 5) / 18
    z = (s_mk - np.sign(s_mk)) / math.sqrt(var) if s_mk else 0.0
    return dict(slope=b, intercept=c, r2=r2, z=z, n=n, start=start)


def trajectory_items(a: dict, f: pd.DataFrame | None = None) -> list[dict]:
    f = frame(a) if f is None else f
    work = is_workday_fn(f)
    tf = tariff(a)
    last = f["date"].max()
    out = []
    for ep in a["episodes"]:
        if ep.get("kind") not in ("run", "allday"):
            continue
        # Only problems still running on the last day of data are open; one that ended earlier is not projected
        # (the same rule as unfixed_extra below).
        if pd.Timestamp(ep["end_date"]) < last - pd.Timedelta(days=1):
            continue
        fit = _fit(ep, f)
        if not fit or fit["slope"] <= 0 or fit["z"] < TRAJ_MIN_Z:
            continue
        idx = np.flatnonzero(episode_mask(f, ep))
        n_days = max(len(set(f["date"].to_numpy()[idx])), 1)
        expected_daily = float(f["baseline"].to_numpy()[idx].sum()) / n_days
        threshold = TRAJ_THRESHOLD * expected_daily
        end = pd.Timestamp(ep["end_date"])
        t_end = (end - fit["start"]).days
        level = fit["intercept"] + fit["slope"] * t_end
        days_to = 0.0 if level >= threshold else (threshold - level) / fit["slope"]
        proj = []
        for k in range(1, HORIZON + 1):
            day = (end + pd.Timedelta(days=k)).date()
            v = fit["intercept"] + fit["slope"] * (t_end + k) if _applies(ep, work(day)) else 0.0
            proj.append(dict(date=day.isoformat(), excess_kwh=round(max(v, 0.0), 1)))
        total = sum(p["excess_kwh"] for p in proj)
        out.append(
            dict(
                ep_id=ep["ep_id"],
                cause_class=ep.get("cause_class"),
                start=ep["start_date"],
                end=ep["end_date"],
                slope_kwh_per_day=round(fit["slope"], 2),
                r2=round(fit["r2"], 3),
                trend_z=round(fit["z"], 2),
                n_days=fit["n"],
                last_day_fit_kwh=round(level, 1),
                expected_daily_kwh=round(expected_daily, 1),
                threshold_kwh_per_day=round(threshold, 1),
                days_to_threshold=round(days_to, 1),
                next_30d_kwh=round(total, 1),
                next_30d_azn=round(total * tf, 2),
                projection=proj,
            )
        )
    return out


# ---------------------------------------------------------------- forecast

COOL_GRID = [16, 18, 20, 22, 24]
HEAT_GRID = [10, 12, 14, 16, 18]
RIDGE = 1e-2


def clean_target(f: pd.DataFrame, episodes: list[dict]) -> np.ndarray:
    """Consumption without the found waste: actual outside findings, baseline inside run findings, and the
    chronic non-working-day uplift subtracted from actual (the per-hour baseline would absorb it)."""
    y = f["actual"].to_numpy().copy()
    inside = finding_mask(f, episodes)
    y[inside] = f["baseline"].to_numpy()[inside]
    for ep in episodes:
        if ep.get("kind") == "nonwork_uplift":
            idx, ex = episode_hours(f, ep)
            keep = ~inside[idx]
            y[idx[keep]] -= ex[keep]
    return np.maximum(y, 0)


def _design(work, h, temp, occ, doy, tc, th):
    n = len(h)
    g = np.asarray(work, int) * 24 + np.asarray(h, int)
    ang = 2 * np.pi * np.asarray(doy) / 365.25
    cols = np.column_stack(
        [np.ones(n), np.maximum(temp - tc, 0), np.maximum(th - temp, 0), occ, np.sin(ang), np.cos(ang)]
    )
    return g, cols


class Forecaster:
    """Per (workday, hour) ridge regression on cooling/heating hinge temperatures, occupancy and an annual
    harmonic. Hinge points are picked on the training data."""

    def fit(self, work, h, temp, occ, doy, y):
        best = None
        for tc in COOL_GRID:
            for th in HEAT_GRID:
                if th > tc:
                    continue
                coef = self._fit(work, h, temp, occ, doy, y, tc, th)
                err = float(np.mean((y - self._predict(coef, work, h, temp, occ, doy, tc, th)) ** 2))
                if best is None or err < best[0]:
                    best = (err, tc, th, coef)
        _, self.tc, self.th, self.coef = best
        return self

    @staticmethod
    def _fit(work, h, temp, occ, doy, y, tc, th):
        g, X = _design(work, h, temp, occ, doy, tc, th)
        coef = {}
        for k in np.unique(g):
            m = g == k
            A = X[m]
            scale = A.std(0) + 1e-9
            scale[0] = 1
            An = A / scale
            beta = np.linalg.solve(An.T @ An + RIDGE * len(A) * np.diag([0, 1, 1, 1, 1, 1]), An.T @ y[m])
            coef[k] = beta / scale
        return coef

    @staticmethod
    def _predict(coef, work, h, temp, occ, doy, tc, th):
        g, X = _design(work, h, temp, occ, doy, tc, th)
        fallback = np.mean(list(coef.values()), axis=0)
        return np.array([X[i] @ coef.get(k, fallback) for i, k in enumerate(g)])

    def predict(self, work, h, temp, occ, doy):
        return np.maximum(self._predict(self.coef, work, h, temp, occ, doy, self.tc, self.th), 0)


def _cols(f):
    return (f["work"].to_numpy(), f["h"].to_numpy(), f["temp"].to_numpy(float), f["occ"].to_numpy(float),
            f["doy"].to_numpy())


def backtest(f: pd.DataFrame, y: np.ndarray) -> dict:
    months = f["ts"].dt.to_period("M")
    uniq = sorted(months.unique())
    n_test = 2 if len(uniq) >= 6 else 1
    test = months.isin(uniq[-n_test:]).to_numpy()
    work, h, temp, occ, doy = _cols(f)
    m = Forecaster().fit(work[~test], h[~test], temp[~test], occ[~test], doy[~test], y[~test])
    p = m.predict(work[test], h[test], temp[test], occ[test], doy[test])
    yt = y[test]
    days = f["date"].to_numpy()[test]
    dy = pd.Series(yt).groupby(days).sum()
    dp = pd.Series(p).groupby(days).sum()
    ratio = (dy / dp - 1).to_numpy()
    s = scores(yt, p)
    return dict(
        mape_daily=round(100 * float(np.mean(np.abs(dy - dp) / dy)), 2),
        cv_rmse_hourly=s["cv_rmse"],
        nmbe=s["nmbe"],
        window=dict(train=f"{uniq[0]}..{uniq[-n_test - 1]}", test=f"{uniq[-n_test]}..{uniq[-1]}", test_days=len(dy)),
        q10=float(np.quantile(ratio, 0.1)),
        q90=float(np.quantile(ratio, 0.9)),
    )


def climatology(f: pd.DataFrame) -> np.ndarray:
    """366 × 24 hourly temperature by calendar day (leap-year index), ±3-day circular smoothing."""
    key = f["ts"].map(lambda t: date(2024, t.month, t.day).timetuple().tm_yday - 1).to_numpy()
    tab = np.full((366, 24), np.nan)
    df = pd.DataFrame({"k": key, "h": f["h"].to_numpy(), "t": f["temp"].to_numpy(float)})
    g = df.groupby(["k", "h"])["t"].mean()
    tab[g.index.get_level_values(0), g.index.get_level_values(1)] = g.to_numpy()
    sm = np.full_like(tab, np.nan)
    for i in range(366):
        win = tab[[(i + j) % 366 for j in range(-3, 4)]]
        if np.isfinite(win).any(axis=0).all():
            sm[i] = np.nanmean(win, axis=0)
    hourly = np.nanmean(tab, axis=0)
    return np.where(np.isfinite(sm), sm, hourly)


def open_meteo(start: date, end: date) -> dict | None:
    try:
        with httpx.Client(timeout=4, trust_env=False) as c:
            r = c.get(
                "https://api.open-meteo.com/v1/forecast",
                params=dict(latitude=BAKU[0], longitude=BAKU[1], hourly="temperature_2m", timezone="Asia/Baku",
                            start_date=start.isoformat(), end_date=end.isoformat()),
            )
            r.raise_for_status()
            j = r.json()["hourly"]
            return {datetime.fromisoformat(t): float(v) for t, v in zip(j["time"], j["temperature_2m"]) if v is not None}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def unfixed_extra(a: dict, f: pd.DataFrame, fut: pd.DataFrame, traj: list[dict]) -> np.ndarray:
    """Extra kWh per future hour from findings still active on the last day of data."""
    last = f["date"].max()
    extra = np.zeros(len(fut))
    by_ep = {t["ep_id"]: t for t in traj}
    fut_dates = fut["date"].dt.date.to_numpy()
    for ep in a["episodes"]:
        if pd.Timestamp(ep["end_date"]) < last - pd.Timedelta(days=1):
            continue
        idx, ex = episode_hours(f, ep)
        if not len(idx):
            continue
        applies = np.array([_applies(ep, w) for w in fut["work"].to_numpy()])
        if ep.get("kind") == "nonwork_uplift":
            recent = f["ts"].to_numpy()[idx] >= np.datetime64(last - pd.Timedelta(days=60))
            prof = pd.Series(ex[recent]).groupby(f["h"].to_numpy()[idx][recent]).mean()
            extra += np.where(applies, fut["h"].map(prof).fillna(0).to_numpy(), 0)
            continue
        # spread daily kWh over the finding's typical hours of day
        hours_of_day = pd.Series(ex).groupby(f["h"].to_numpy()[idx]).sum()
        shape = (hours_of_day.clip(lower=0) / max(hours_of_day.clip(lower=0).sum(), 1e-9))
        per_hour = fut["h"].map(shape).fillna(0).to_numpy()
        if ep["ep_id"] in by_ep:
            t = by_ep[ep["ep_id"]]
            slope, level = t["slope_kwh_per_day"], t["last_day_fit_kwh"]
            k = np.array([(d - last.date()).days for d in fut_dates])
            daily = np.maximum(level + slope * k, 0)
        else:
            dx = daily_excess(f, ep)
            daily = np.full(len(fut), float(dx.tail(14).mean()) if len(dx) else 0.0)
        extra += np.where(applies, daily * per_hour, 0)
    return extra


def forecast(a: dict, days: int = 30, today: date | None = None) -> dict:
    f = frame(a)
    y = clean_target(f, a["episodes"])
    bt = backtest(f, y)
    model = Forecaster().fit(*_cols(f), y)
    start = (f["date"].max() + pd.Timedelta(days=1)).date()
    end = start + timedelta(days=days - 1)
    fut = pd.DataFrame({"ts": pd.date_range(start, end + timedelta(days=1), freq="h", inclusive="left")})
    fut["date"] = fut["ts"].dt.normalize()
    fut["h"] = fut["ts"].dt.hour
    fut["dow"] = fut["ts"].dt.dayofweek
    fut["doy"] = fut["ts"].dt.dayofyear
    work = is_workday_fn(f)
    fut["work"] = fut["date"].map(lambda t: work(t.date()))
    clim = climatology(f)
    fut["temp"] = [clim[date(2024, t.month, t.day).timetuple().tm_yday - 1, t.hour] for t in fut["ts"]]
    source = "climatology"
    today = today or date.today()
    lo, hi = max(start, today), min(end, today + timedelta(days=15))  # API allows today..+15
    if lo <= hi:
        live = open_meteo(lo, hi)
        if live:
            got = fut["ts"].map(lambda t: live.get(t.to_pydatetime()))
            if got.notna().any():
                fut["temp"] = got.fillna(fut["temp"]).astype(float)
                source = "open-meteo"
    occ = f.groupby(["work", "dow", "h"])["occ"].median()
    occ_wh = f.groupby(["work", "h"])["occ"].median()
    fut["occ"] = [
        occ.get((w, d, h), occ_wh.get((w, h), 0.0)) for w, d, h in zip(fut["work"], fut["dow"], fut["h"])
    ]
    p = model.predict(*_cols(fut))
    extra = unfixed_extra(a, f, fut, trajectory_items(a, f))
    g = pd.DataFrame({"date": fut["date"].dt.date, "p": p, "x": extra}).groupby("date").sum()
    tf = tariff(a)
    daily = [
        dict(
            date=d.isoformat(),
            expected_kwh=round(float(r.p), 1),
            p10=round(float(r.p * (1 + bt["q10"])), 1),
            p90=round(float(r.p * (1 + bt["q90"])), 1),
            if_unfixed_kwh=round(float(r.p + r.x), 1),
        )
        for d, r in g.iterrows()
    ]
    exp_kwh, extra_kwh = float(g["p"].sum()), float(g["x"].sum())
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "weather_source": source,
        "model": dict(kind="ridge per (workday, hour)", cool_base_c=model.tc, heat_base_c=model.th),
        "daily": daily,
        "total": dict(
            expected_kwh=round(exp_kwh, 1),
            expected_azn=round(exp_kwh * tf, 2),
            unfixed_extra_kwh=round(extra_kwh, 1),
            unfixed_extra_azn=round(extra_kwh * tf, 2),
        ),
        "backtest": {k: bt[k] for k in ("mape_daily", "cv_rmse_hourly", "nmbe", "window")},
    }


# ---------------------------------------------------------------- routes


@router.get(BASE + "/early-warning")
def early_warning_route(a: Analysis, lag_hours: Annotated[int, Query(ge=0, le=720)] = 24):
    return early_warning(a, lag_hours)


def live_feed(a: dict) -> dict:
    """The year as a live meter would have sent it, for the "Canlı" demo page: hourly actual, the expected load
    the causal replay knew at that hour (None while it cannot judge yet), and each alarm with the finding it
    belongs to. Nothing here uses hours after the one being shown."""
    f = frame(a)
    regime = f["regime"].to_numpy().astype(str)
    R = replay_alarms(f["ts"].to_numpy(), f["actual"].to_numpy(float), f["temp"].to_numpy(float),
                      f["occ"].to_numpy(float), regime)
    d = f["date"].to_numpy()
    eps = a["episodes"]

    def owner(i: int, chronic: bool) -> int | None:
        for ep in eps:
            if (ep.get("kind") == "nonwork_uplift") != chronic:
                continue
            if np.datetime64(ep["start_date"]) - np.timedelta64(1, "D") <= d[i] <= np.datetime64(ep["end_date"]) + np.timedelta64(1, "D"):
                return ep["ep_id"]
        return None

    events = [dict(hour=int(i), ep_id=owner(int(i), False), kind="cusum") for i in alarm_events(R["alarms"])]
    events += [dict(hour=int(i), ep_id=owner(int(i), True), kind="chronic") for i in R["chronic"]]
    events.sort(key=lambda e: e["hour"])
    pred = np.where(R["judged"], R["pred"], np.nan)
    return dict(
        start=f["timestamp"].iat[0],
        actual=[round(float(v), 1) for v in f["actual"].to_numpy(float)],
        expected=[None if not np.isfinite(v) else round(float(v), 1) for v in pred],
        temperature=[round(float(v), 1) for v in f["temp"].to_numpy(float)],
        events=events,
        warmup_days=EW["warmup_days"],
        tariff=tariff(a),
    )


@router.get(BASE + "/live")
def live_route(a: Analysis):
    return live_feed(a)


@router.get(BASE + "/trajectory")
def trajectory_route(a: Analysis):
    return dict(
        threshold_share=TRAJ_THRESHOLD,
        method=(
            f"Tapıntının gündəlik artıq istehlakına Theil–Sen xətti trendi qurulur (ən azı {TRAJ_MIN_DAYS} gün; "
            f"Mann–Kendall z ≥ {TRAJ_MIN_Z}, p < 0.01). Hədd: gözlənilən gündəlik istehlakın {TRAJ_THRESHOLD:.0%}-i. Proqnoz: problem aradan qaldırılmasa, son gündən sonrakı {HORIZON} gün."
        ),
        items=trajectory_items(a),
    )


@router.get(BASE + "/forecast")
def forecast_route(a: Analysis, days: Annotated[int, Query(ge=1, le=90)] = 30):
    if len(a["series"]) < 24 * 60:
        fail(422, "series_too_short", "Proqnoz üçün ən azı 60 günlük məlumat lazımdır")
    return forecast(a, days)
