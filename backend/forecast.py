"""Prediction features on a stored analysis: early warning replay, degradation trajectory, 30-day forecast.

Everything here reads only the stored result (``series`` + ``episodes``), so it works for any analysis,
including ones re-run with a user model (backend/arena.py). Nothing touches the network except the optional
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


# ---------------------------------------------------------------- early warning

K_CUSUM = 1.0
H_GRID = [4, 5, 6, 8, 10, 12, 15, 20, 25, 30]
TARGET_FALSE_PER_YEAR = 2.0
CHRONIC_EVIDENCE_DAYS = 21


def robust_sigma(f: pd.DataFrame, resid: np.ndarray, clean: np.ndarray) -> np.ndarray:
    sig = np.zeros(len(f))
    for _, idx in f.groupby(["regime", "h"]).indices.items():
        c = idx[clean[idx]]
        x = resid[c] if len(c) >= 10 else resid[idx]
        sig[idx] = 1.4826 * np.median(np.abs(x - np.median(x))) + 0.5
    return sig


def cusum_alarms(z: np.ndarray, regime: np.ndarray, h: float, k: float = K_CUSUM) -> np.ndarray:
    """One-sided CUSUM per regime, hours replayed in time order; each statistic sees only past hours of its regime.
    The statistic resets after an alarm."""
    out = []
    for g in np.unique(regime):
        s = 0.0
        for i in np.flatnonzero(regime == g):
            s = max(0.0, s + z[i] - k)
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


def early_warning(a: dict, lag_hours: int = 24) -> dict:
    f = frame(a)
    eps = a["episodes"]
    resid = f["actual"].to_numpy() - f["baseline"].to_numpy()
    inside = finding_mask(f, eps)
    # a 1-day margin around findings: onset/tail hours are not "clean"
    d = f["date"].to_numpy()
    margin = np.zeros(len(f), bool)
    for ep in eps:
        if ep.get("kind") == "nonwork_uplift":
            continue
        margin |= (d >= np.datetime64(ep["start_date"]) - np.timedelta64(1, "D")) & (
            d <= np.datetime64(ep["end_date"]) + np.timedelta64(1, "D")
        )
    clean = ~inside
    z = resid / robust_sigma(f, resid, clean)
    regime = f["regime"].to_numpy()
    years = len(f) / 8760
    chosen = None
    for h in H_GRID:
        ev = alarm_events(cusum_alarms(z, regime, h))
        false = int((~margin[ev]).sum()) if len(ev) else 0
        chosen = (h, cusum_alarms(z, regime, h), false)
        if false / years <= TARGET_FALSE_PER_YEAR:
            break
    h, alarms, false = chosen
    ts = f["ts"]
    items = []
    for ep in eps:
        idx, ex = episode_hours(f, ep)
        start = pd.Timestamp(ep["start_date"])
        end = pd.Timestamp(ep["end_date"])
        alarm = None
        if len(idx):
            if ep.get("kind") == "nonwork_uplift":
                # absorbed by the per-hour baseline: no residual alarm; flagged once 3 weeks of
                # non-working days have been compared with workday nights
                after = idx[ts.to_numpy()[idx] >= np.datetime64(start + pd.Timedelta(days=CHRONIC_EVIDENCE_DAYS))]
                alarm = int(after[0]) if len(after) else None
            else:
                regs = set(regime[idx])
                cand = alarms[(alarms >= idx.min()) & (alarms <= idx.max())]
                cand = [i for i in cand if regime[i] in regs and i in set(idx.tolist())] or [
                    i for i in cand if regime[i] in regs
                ]
                alarm = int(cand[0]) if cand else None
        if alarm is None:
            after_kwh = avoid = 0.0
            alarm_at = lead = None
        else:
            at = ts.iat[alarm]
            after_kwh = float(ex[ts.to_numpy()[idx] > np.datetime64(at)].sum())
            avoid = float(ex[ts.to_numpy()[idx] >= np.datetime64(at + pd.Timedelta(hours=lag_hours))].sum())
            alarm_at = f["timestamp"].iat[alarm]
            lead = round((at - start).total_seconds() / 86400, 2)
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
            )
        )
    avoid_total = sum(i["avoidable_kwh"] for i in items)
    return dict(
        method=(
            "İl saat-saat yenidən oynadılır: həyəcan statistikası hər saatda yalnız keçmiş saatları görür. Sayğacın saxlanmış "
            f"baza xəttindən (aydan kənar model) normallaşdırılmış qalıqla (z) ayrılır, hər rejim üçün birtərəfli CUSUM (k={K_CUSUM}, h={h}) toplanır; "
            "h təmiz saatlarda ildə ən çox 2 yalançı həyəcan verəcək ən kiçik dəyər seçilib. Xronik qeyri-iş günü "
            f"artımı üçün həyəcan {CHRONIC_EVIDENCE_DAYS} gün dəlil toplandıqdan sonra verilir. Qarşısı alına bilən "
            f"enerji = həyəcandan {lag_hours} saat reaksiya gecikməsindən sonrakı artıq istehlak."
        ),
        cusum=dict(k=K_CUSUM, h=h, regimes=sorted(set(regime))),
        lag_hours=lag_hours,
        false_alarms=false,
        false_alarms_per_year=round(false / years, 2),
        total_avoidable_kwh=round(avoid_total, 1),
        total_avoidable_azn=round(avoid_total * tariff(a), 2),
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
    out = []
    for ep in a["episodes"]:
        if ep.get("kind") not in ("run", "allday"):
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
