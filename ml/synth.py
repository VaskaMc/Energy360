"""Synthetic building-years with known waste, derived from dataset 1.

1. **Clean year.** Run the e360 engine on dataset 1 and remove what it finds: hours of
   runs/spikes/24-hour findings are replaced by the OOF expectation plus a clean residual
   resampled from the same (day type, hour); cross-regime findings (chronic non-working-day
   uplift, shoulder hours) have their measured excess subtracted. Repeated twice.
2. **Generator model.** A full-year least-squares fit of the V2 design matrix on the clean
   year: E(regime, hour, temperature, occupancy). Residual r = clean − E keeps the real,
   autocorrelated noise of the building.
3. **Variation per sample.** Building scale 0.5–2×, schedule start/end shifted ±0–2 h
   (workday expectation and occupancy are time-warped), temperature offset ±3 °C with the
   load re-evaluated through E (heating/cooling hinges, so the weather response stays
   physical), occupancy ×0.6–1.4, noise ×0.6–1.8, 0–4 extra holidays (declared non-working,
   load = E of a non-working day).
4. **Injection.** 1–5 anomalies from 16 types with ground truth (type, cause class, start,
   end, official part of day, kWh). Magnitudes are 5–60 % of the affected hours'
   expectation (spikes: 40–100 % for 1–3 hours).
"""
from __future__ import annotations

import pickle
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from . import engine
from e360 import detect, ingest
from e360 import run as e_run
import detector_v2 as d2

CACHE = Path(__file__).resolve().parent / "data"
NONWORK, ALLDAY = detect.NONWORK, detect.ALLDAY
NIGHT_H = [23, 0, 1, 2, 3, 4]
WORK_H = list(range(8, 18))

# truth type → cause class of e360/classify.py
TYPE_CLASS = {
    "night_vent": "NIGHT_LEFT_ON",
    "night_cooling": "NIGHT_COOLING_ON",
    "night_heating": "NIGHT_HEATING_ON",
    "weekend_setback": "NONWORK_SETBACK",
    "holiday_on": "HOLIDAY_NOT_SETBACK",
    "early_start": "EARLY_START",
    "evening_overrun": "EVENING_OVERRUN",
    "allday_override": "ALLDAY_ON",
    "chiller_fault_block": "CHILLER_FAULT",
    "chiller_ramp": "CHILLER_DEGRADATION",
    "heating_overrun": "HEATING_OVERRUN",
    "changeover": "CHANGEOVER_OVERLAP",
    "plug_heaters": "PLUG_HEATERS",
    "single_day": "ONE_OFF",
    "spike": "SPIKE",
    "baseload_creep": "BASELOAD_CREEP",
}
TYPES = list(TYPE_CLASS)


@dataclass
class Truth:
    type: str
    cls: str
    start: str  # YYYY-MM-DD
    end: str
    part: str
    kwh: float
    share: float  # excess / expectation on the affected hours

    @property
    def days(self) -> int:
        return (pd.Timestamp(self.end) - pd.Timestamp(self.start)).days + 1


# ---------------------------------------------------------------- clean source year

def _clean_once(raw: pd.DataFrame, staff, rng) -> tuple[np.ndarray, int]:
    df, pred, sigma, found = engine.run(raw, staff)
    y = df["kwh"].to_numpy(float).copy()
    resid = y - pred
    clean = np.abs(resid) < 3 * np.maximum(sigma, 0.5)
    key = df["work"].astype(int).to_numpy() * 100 + df["h"].to_numpy()
    for f in found:
        if f.kind in ("run", "allday", "spike"):
            for i in f.hours:
                pool = resid[(key == key[i]) & clean]
                y[i] = pred[i] + rng.choice(pool)
        else:
            y[f.hours] = y[f.hours] - np.clip(f.excess_by_hour, 0, None)
    return y, len(found)


def source(rebuild: bool = False) -> dict:
    """Clean dataset-1 year + generator model, cached in ml/data/source.pkl."""
    path = CACHE / "source.pkl"
    if path.exists() and not rebuild:
        return pickle.loads(path.read_bytes())
    ds = ingest.load(engine.HOURLY)
    staff = ds.meta.get("staff") or int(ds.df["occ"].max())
    df, _ = e_run.regularize(ds)
    raw = df.copy()
    rng = np.random.default_rng(12345)
    log = []
    for _ in range(2):
        y, n = _clean_once(raw, staff, rng)
        log.append(n)
        raw["kwh"] = y
    _, _, _, left = engine.run(raw, staff)
    log.append(len(left))
    regime = e_run.regimes(raw)
    X = d2.build_design_matrix(regime, raw["h"].to_numpy(), raw["temp"].to_numpy(float), raw["occ"].to_numpy(float))
    beta = np.linalg.solve(X.T @ X + 1e-2 * np.eye(X.shape[1]), X.T @ raw["kwh"].to_numpy(float))
    E = X @ beta
    src = dict(df=raw[["ts", "date", "h", "dow", "doy", "part", "work", "kwh", "temp", "occ"]].reset_index(drop=True),
               beta=beta, resid=raw["kwh"].to_numpy(float) - E, staff=staff, clean_log=log,
               left_rows=[(f.kind, f.part, str(f.start.date()), str(f.end.date()), round(f.kwh)) for f in left])
    CACHE.mkdir(exist_ok=True)
    path.write_bytes(pickle.dumps(src))
    return src


# ---------------------------------------------------------------- one synthetic year

def _expect(src, work, temp, occ):
    h = src["df"]["h"].to_numpy()
    regime = np.where(~work, e_run.REGIME_OFF_DAY, np.where((h >= 8) & (h < 18), e_run.REGIME_WORK_HOUR, e_run.REGIME_OFF_HOUR))
    X = d2.build_design_matrix(regime, h, temp, occ)
    return np.maximum(X @ src["beta"], 1.0)


def _warp(values: np.ndarray, day_rows: np.ndarray, start_new: float, end_new: float) -> np.ndarray:
    """Time-warp each listed day's 24 values so that 08:00→start_new and 18:00→end_new."""
    out = values.copy()
    t = np.arange(24, dtype=float)
    src_h = np.interp(t, [0, start_new, end_new, 23], [0, 8, 18, 23])
    for r0 in day_rows:
        out[r0 : r0 + 24] = np.interp(src_h, t, values[r0 : r0 + 24])
    return out


class _Ctx:
    def __init__(self, df, E, rng, start_new, end_new):
        self.df, self.E, self.rng = df, E, rng
        self.start_new, self.end_new = start_new, end_new
        self.h = df["h"].to_numpy()
        self.temp = df["temp"].to_numpy(float)
        self.work = df["work"].to_numpy(bool)
        self.date = df["date"].to_numpy()
        self.dates = pd.DatetimeIndex(np.unique(self.date))
        self.day = (pd.DatetimeIndex(self.date) - self.dates[0]).days.to_numpy()
        self.day_work = pd.Series(self.work).groupby(self.day).first().to_numpy()
        self.day_temp = pd.Series(self.temp).groupby(self.day).mean().to_numpy()
        self.taken = np.zeros(len(self.dates), bool)

    def window(self, n_min, n_max, cond=None, tries=400):
        nd = len(self.dates)
        for _ in range(tries):
            n = int(self.rng.integers(n_min, n_max + 1))
            if n > nd - 6:
                continue
            i0 = int(self.rng.integers(3, nd - n - 2))
            if self.taken[max(0, i0 - 3) : i0 + n + 3].any():
                continue
            if cond is not None and not cond(np.arange(i0, i0 + n)):
                continue
            return np.arange(i0, i0 + n)
        return None

    def rows(self, days, hours, work=None):
        m = np.isin(self.day, days) & np.isin(self.h, hours)
        if work is not None:
            m &= self.work == work
        return np.flatnonzero(m)


def _scaled(E_rows, shape, share):
    """Excess with the given hourly shape whose total is `share` of the expectation."""
    shape = np.clip(np.asarray(shape, float), 0, None)
    if shape.sum() <= 0:
        return None
    return shape / shape.sum() * share * E_rows.sum()


def _inject_one(c: _Ctx, t: str):
    """Return (rows, excess, part) or None if the year has no room for this type."""
    rng, E, temp = c.rng, c.E, c.temp
    U = lambda a, b: float(rng.uniform(a, b))  # noqa: E731
    hot = lambda days: c.day_temp[days].mean() >= 22  # noqa: E731
    warm = lambda days: c.day_temp[days].mean() >= 21  # noqa: E731
    cold = lambda days: c.day_temp[days].mean() <= 8  # noqa: E731
    # changeover windows overlap the chiller windows (21–26 °C) so the cause must be told
    # apart by shape (flat vs. weather-driven vs. growing), not by temperature alone
    mild = lambda days: 12 <= c.day_temp[days].mean() <= 26  # noqa: E731
    if t == "night_vent":
        days = c.window(7, 45)
        if days is None:
            return None
        idx = c.rows(days, NIGHT_H)
        return idx, _scaled(E[idx], np.ones(len(idx)), U(0.08, 0.6)), "gecə", days
    if t == "night_cooling":
        days = c.window(7, 45, warm)
        if days is None:
            return None
        idx = c.rows(days, NIGHT_H)
        return idx, _scaled(E[idx], np.clip(temp[idx] - 14, 0.5, None), U(0.08, 0.6)), "gecə", days
    if t == "night_heating":
        days = c.window(7, 45, cold)
        if days is None:
            return None
        idx = c.rows(days, NIGHT_H)
        return idx, _scaled(E[idx], np.clip(16 - temp[idx], 0.5, None), U(0.08, 0.6)), "gecə", days
    if t == "weekend_setback":
        days = c.window(21, 70, lambda d: (~c.day_work[d]).sum() >= 6)
        if days is None:
            return None
        idx = c.rows(days, range(24), work=False)
        prof = np.where((c.h[idx] >= 7) & (c.h[idx] < 19), 1.0, 0.5)  # HVAC on its weekday schedule
        return idx, _scaled(E[idx], prof, U(0.08, 0.5)), NONWORK, days
    if t == "holiday_on":
        hol = [d for d in np.flatnonzero(~c.day_work & (pd.DatetimeIndex(c.dates).day_of_week < 5))
               if not c.taken[max(0, d - 3) : d + 4].any()]
        if not hol:
            return None
        d0 = int(rng.choice(hol))
        days = np.array([d0])
        idx = c.rows(days, range(24))
        E_work = c.E_work[idx]
        shape = np.clip(E_work - E[idx], 0, None)
        if shape.sum() <= 0:
            return None
        share = float(np.clip(U(0.4, 1.0) * shape.sum() / E[idx].sum(), 0.05, 0.6))
        return idx, _scaled(E[idx], shape, share), NONWORK, days
    if t == "early_start":
        k = int(rng.integers(1, 4))
        hrs = [h for h in range(int(np.ceil(c.start_new)) - k, int(np.ceil(c.start_new))) if 5 <= h < 8]
        if not hrs:
            return None
        days = c.window(10, 50, lambda d: c.day_work[d].sum() >= 5)
        if days is None:
            return None
        idx = c.rows(days, hrs, work=True)
        return idx, _scaled(E[idx], np.ones(len(idx)), U(0.15, 0.6)), "səhər tezdən", days
    if t == "evening_overrun":
        k = int(rng.integers(1, 4))
        e0 = max(18, int(np.ceil(c.end_new)))
        hrs = [h for h in range(e0, e0 + k) if 18 <= h < 23]
        if not hrs:
            return None
        days = c.window(10, 50, lambda d: c.day_work[d].sum() >= 5)
        if days is None:
            return None
        idx = c.rows(days, hrs, work=True)
        return idx, _scaled(E[idx], np.ones(len(idx)), U(0.15, 0.6)), "axşam", days
    if t == "allday_override":
        days = c.window(2, 12)
        if days is None:
            return None
        idx = c.rows(days, range(24))
        level = np.full(len(idx), 1.0)  # a unit stuck on: flat kW over 24 h
        return idx, _scaled(E[idx], level, U(0.1, 0.5)), ALLDAY, days
    if t == "chiller_fault_block":
        days = c.window(14, 42, hot)
        if days is None:
            return None
        idx = c.rows(days, WORK_H, work=True)
        return idx, _scaled(E[idx], np.clip(temp[idx] - 18, 0.5, None), U(0.08, 0.4)), "iş saatları", days
    if t == "chiller_ramp":
        days = c.window(21, 60, warm)
        if days is None:
            return None
        idx = c.rows(days, WORK_H, work=True)
        pos = (c.day[idx] - days[0]) / max(len(days) - 1, 1)
        shape = (0.05 + pos) * np.clip(temp[idx] - 18, 0.5, None)
        return idx, _scaled(E[idx], shape, U(0.08, 0.35)), "iş saatları", days
    if t == "heating_overrun":
        days = c.window(10, 40, cold)
        if days is None:
            return None
        idx = c.rows(days, WORK_H, work=True)
        return idx, _scaled(E[idx], np.clip(18 - temp[idx], 0.5, None), U(0.08, 0.4)), "iş saatları", days
    if t == "changeover":
        days = c.window(14, 45, mild)
        if days is None:
            return None
        idx = c.rows(days, WORK_H, work=True)
        return idx, _scaled(E[idx], np.ones(len(idx)), U(0.08, 0.35)), "iş saatları", days
    if t == "plug_heaters":
        days = c.window(10, 40, cold)
        if days is None:
            return None
        idx = c.rows(days, range(9, 18), work=True)  # people plug them in when they arrive
        return idx, _scaled(E[idx], np.clip(14 - temp[idx], 0.5, None), U(0.06, 0.3)), "iş saatları", days
    if t == "single_day":
        days = c.window(1, 1, lambda d: bool(c.day_work[d].all()))
        if days is None:
            return None
        n = int(rng.integers(5, 11))
        h0 = int(rng.integers(8, 18 - n + 1))
        idx = c.rows(days, range(h0, h0 + n), work=True)
        return idx, _scaled(E[idx], np.ones(len(idx)), U(0.2, 0.6)), "iş saatları", days
    if t == "spike":
        days = c.window(1, 1, lambda d: bool(c.day_work[d].all()))
        if days is None:
            return None
        n = int(rng.integers(1, 4))
        h0 = int(rng.integers(8, 18 - n + 1)) if rng.random() < 0.6 else int(rng.choice([1, 2, 19, 20]))
        idx = c.rows(days, range(h0, h0 + n), work=True)
        return idx, _scaled(E[idx], np.ones(len(idx)), U(0.4, 1.0)), ingest.part_of_day(h0), days
    if t == "baseload_creep":
        days = c.window(30, 120)
        if days is None:
            return None
        idx = c.rows(days, range(24))
        n_ramp = max(10, int(len(days) * U(0.5, 1.0)))
        pos = np.minimum((c.day[idx] - days[0]) / n_ramp, 1.0)
        night = E[c.rows(days, [1, 2, 3, 4])].mean()
        kw_end = U(0.1, 0.45) * night  # a constant load that grows day by day
        exc = pos * kw_end
        return idx, exc, ALLDAY, days
    raise ValueError(t)


def make_year(seed: int, src: dict | None = None, n_anom: tuple[int, int] = (1, 5)):
    """Returns (raw frame for engine.run, staff, truths, info)."""
    src = src or source()
    rng = np.random.default_rng(seed)
    base = src["df"]
    df = base.copy()
    nd = df["date"].nunique()
    info = dict(seed=seed, scale=float(np.exp(rng.uniform(np.log(0.5), np.log(2.0)))),
                d_temp=float(rng.uniform(-3, 3)), occ_k=float(rng.uniform(0.6, 1.4)), noise_k=float(rng.uniform(0.6, 1.8)),
                start_shift=int(rng.integers(-2, 3)), end_shift=int(rng.integers(-2, 3)))
    types = list(rng.choice(TYPES, size=int(rng.integers(n_anom[0], n_anom[1] + 1)), replace=False))
    n_hol = int(rng.integers(0, 5))
    if "holiday_on" in types:
        n_hol = max(n_hol, 1)

    work = df["work"].to_numpy(bool).copy()
    day = np.arange(len(df)) // 24
    occ = df["occ"].to_numpy(float) * info["occ_k"]
    nw_occ = pd.Series(occ[~work]).groupby(df["h"].to_numpy()[~work]).median()
    wd = np.flatnonzero(pd.Series(work).groupby(day).first().to_numpy() & (pd.DatetimeIndex(df["date"].unique()).day_of_week < 5))
    holidays = sorted(rng.choice(wd[(wd > 5) & (wd < nd - 5)], size=n_hol, replace=False).tolist()) if n_hol else []
    for d in holidays:
        r = slice(d * 24, d * 24 + 24)
        work[r] = False
        occ[r] = nw_occ.reindex(df["h"].to_numpy()[r]).to_numpy()
    temp = df["temp"].to_numpy(float) + info["d_temp"]

    start_new, end_new = 8 + info["start_shift"], 18 + info["end_shift"]
    work_days = np.flatnonzero(pd.Series(work).groupby(day).first().to_numpy()) * 24
    E = _expect(src, work, temp, occ)
    E = _warp(E, work_days, start_new, end_new)
    occ = _warp(occ, work_days, start_new, end_new)
    # the same day as a working day (for "holiday not set back"): weekdays work, weekends stay off
    wkday = df["ts"].dt.dayofweek.to_numpy() < 5
    occ_w = df["occ"].to_numpy(float) * info["occ_k"]
    w0 = df["work"].to_numpy(bool)
    occ_med = pd.Series(occ_w[w0]).groupby(df["h"].to_numpy()[w0]).median()
    fix = wkday & ~w0
    occ_w[fix] = occ_med.reindex(df["h"].to_numpy()[fix]).to_numpy()
    E_work = _warp(_expect(src, w0 | wkday, temp, occ_w), np.flatnonzero(pd.Series(w0 | wkday).groupby(day).first().to_numpy()) * 24,
                   start_new, end_new)

    s = info["scale"]
    E, E_work = E * s, E_work * s
    y = np.maximum(E + info["noise_k"] * s * src["resid"], 0.05 * E)

    df["work"], df["temp"], df["occ"] = work, temp, np.round(occ)
    c = _Ctx(df, E, rng, start_new, end_new)
    c.E_work = E_work
    truths: list[Truth] = []
    pool = [t for t in TYPES if t not in types]
    rng.shuffle(pool)
    for t in types:
        got = _inject_one(c, t)
        while got is None and pool:  # no room (e.g. no cold window): take another type
            t = pool.pop()
            got = _inject_one(c, t)
        if got is None:
            continue
        idx, exc, part, days = got
        if exc is None or len(idx) == 0:
            continue
        c.taken[days] = True
        y[idx] += exc
        dts = c.date[idx]
        truths.append(Truth(str(t), TYPE_CLASS[t], str(pd.Timestamp(dts.min()).date()), str(pd.Timestamp(dts.max()).date()),
                            part, float(exc.sum()), float(exc.sum() / E[idx].sum())))
    df["kwh"] = y
    df["dow"] = df["ts"].dt.day_of_week
    info.update(holidays=[str(c.dates[d].date()) for d in holidays], truths=[asdict(t) for t in truths],
                staff=int(round(src["staff"] * info["occ_k"])))
    return df, info["staff"], truths, info, E


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Build the clean source year and print a sample synthetic year")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    s = source(rebuild=a.rebuild)
    print("clean passes (findings per pass):", s["clean_log"], "left:", s["left_rows"])
    raw, staff, truths, info, _ = make_year(a.seed, s)
    print(json.dumps({k: v for k, v in info.items() if k != "truths"}, default=str))
    for t in truths:
        print(t)
