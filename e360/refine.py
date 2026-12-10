"""Second pass over the detector's rows: what an engineer would check on each row's chart, as rules.

1. **Split at a normal gap.** A long row whose signal goes back to normal for ≥ `gap_days` in the middle is two
   problems (the jury scores a row only if it is ≤ 2× the real length). For an all-day row the signal is the
   low-load hours (nights, non-working days), where a constant extra load shows best.
2. **Where the excess really sits.** An all-day row is checked part by part (early morning, working hours, evening,
   night, non-working days): if only one part is consistently above the expectation, the row is that part; if only
   nights and non-working days are, it is two rows (night + non-working day) unless the working-day evening shows the
   same extra load (then it is a constant all-day load).
3. **Merge** rows of the same part that overlap or touch (≤ `merge_gap` days apart): one waste period, one row.
4. **Evening / early-morning overruns** that the detector left out, when the shoulder detector is very sure.

Every rule has a switch in detect.DEFAULTS and is kept only if the bench (ml/bench.py, jury rules) says it helps.
Nothing here knows a particular building or year.
"""
from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd

from . import detect, short

PARTS = ["gecə", "səhər tezdən", "iş saatları", "axşam", detect.NONWORK]


def _mask(df: pd.DataFrame, part: str) -> np.ndarray:
    h = df["h"].to_numpy()
    w = df["work"].to_numpy(bool)
    if part == "gecə":
        return (h >= 23) | (h < 5)
    if part == "səhər tezdən":
        return w & (h >= 5) & (h < 8)
    if part == "iş saatları":
        return w & (h >= 8) & (h < 18)
    if part == "axşam":
        return w & (h >= 18) & (h < 23)
    if part == detect.NONWORK:
        return ~w
    return np.ones(len(df), bool)


def _day_z(df, r, sigma, mask, d0, d1):
    """Per calendar day in [d0, d1]: z of the summed residual over the masked hours (NaN where the day has none)."""
    dates = df["date"].to_numpy()
    sel = mask & (dates >= np.datetime64(d0)) & (dates <= np.datetime64(d1))
    days = pd.date_range(d0, d1, freq="D")
    if not sel.any():
        return days, np.full(len(days), np.nan), np.zeros(len(days))
    s = pd.DataFrame({"d": dates[sel], "r": r[sel], "v": sigma[sel] ** 2}).groupby("d").sum()
    s = s.reindex(days)
    z = (s["r"] / np.sqrt(s["v"])).to_numpy()
    return days, z, s["r"].fillna(0).to_numpy()


def _rebuild(df, r, f: detect.Finding, part: str, d0, d1, mask=None, why="") -> detect.Finding | None:
    dates = df["date"].to_numpy()
    m = (_mask(df, part) if mask is None else mask) & (dates >= np.datetime64(d0)) & (dates <= np.datetime64(d1))
    hrs = np.flatnonzero(m)
    if not len(hrs):
        return None
    ex = r[hrs]
    g = dataclasses.replace(f, part=part, start=pd.Timestamp(d0), end=pd.Timestamp(d1), hours=hrs, excess_by_hour=ex,
                            kwh=float(ex.sum()), detail={**f.detail, "refined": why})
    if part != f.part:
        g.kind = "run" if part != detect.ALLDAY else "allday"
    return g


def split_gaps(df, r, sigma, f: detect.Finding, p: dict) -> list[detect.Finding]:
    if f.days < p["gap_min_days"] or f.kind not in ("run", "allday"):
        return [f]
    # an all-day row is followed through its nights: the quietest hours, where a constant extra load shows cleanly
    mask = _mask(df, "gecə") if f.part == detect.ALLDAY else _mask(df, f.part)
    days, z, _ = _day_z(df, r, sigma, mask, f.start, f.end)
    zs = pd.Series(z).rolling(3, center=True, min_periods=1).median().to_numpy()
    on = zs >= p["gap_on"]
    normal = zs < p["gap_off"]
    # gaps: runs of non-"on" days that contain normal days and span ≥ gap_days
    segs, cur, k = [], [], 0
    while k < len(days):
        if on[k]:
            cur.append(k)
            k += 1
            continue
        j = k
        while j < len(days) and not on[j]:
            j += 1
        span = j - k
        if span >= p["gap_days"] and np.nansum(normal[k:j]) >= 0.6 * np.isfinite(zs[k:j]).sum() and cur:
            segs.append(cur)
            cur = []
        k = j
    if cur:
        segs.append(cur)
    if len(segs) < 2:
        return [f]
    out = []
    for s in segs:
        d0, d1 = days[s[0]], days[s[-1]]
        if (d1 - d0).days + 1 < p["gap_min_seg"]:
            continue
        dates = df["date"].to_numpy()
        hs = np.asarray(f.hours, int)
        keep = (dates[hs] >= np.datetime64(d0)) & (dates[hs] <= np.datetime64(d1))
        if not keep.any():
            continue
        ex = np.asarray(f.excess_by_hour, float)[keep]
        g = dataclasses.replace(f, start=pd.Timestamp(d0), end=pd.Timestamp(d1), hours=hs[keep], excess_by_hour=ex,
                                kwh=float(ex.sum()), detail={**f.detail, "refined": "split"})
        if g.kwh > 0:
            out.append(g)
    return out or [f]


def refine_part(df, r, sigma, f: detect.Finding, p: dict) -> list[detect.Finding]:
    if f.part != detect.ALLDAY or f.days < 5 or f.kind not in ("run", "allday"):
        return [f]
    frac, mean = {}, {}
    for part in PARTS:
        _, z, rr = _day_z(df, r, sigma, _mask(df, part), f.start, f.end)
        ok = np.isfinite(z)
        if ok.sum() < 3:
            frac[part], mean[part] = np.nan, np.nan
            continue
        frac[part] = float((z[ok] >= p["part_zc"]).mean())
        m = _mask(df, part)
        dates = df["date"].to_numpy()
        sel = m & (dates >= np.datetime64(f.start)) & (dates <= np.datetime64(f.end))
        mean[part] = float(r[sel].mean())
    hi = [k for k, v in frac.items() if np.isfinite(v) and v >= p["part_hi"]]
    day_parts = ["gecə", "səhər tezdən", "iş saatları", "axşam"]
    hi_day = [k for k in hi if k in day_parts]
    others = [k for k in day_parts if k not in hi_day and np.isfinite(frac[k])]
    alone = len(hi_day) == 1 and all(frac[k] <= p["part_lo"] for k in others)
    # ... or it carries at least part_dom × the excess per hour of every other part (another part may be partly up)
    dominant = len(hi_day) == 1 and all(mean[hi_day[0]] >= p["part_dom"] * max(mean[k], 0.0) for k in PARTS
                                        if k != hi_day[0] and np.isfinite(mean[k]))
    single = (alone or (dominant and p["part_use_dom"])) and hi_day[0] != "gecə" or (alone and hi_day == ["gecə"] and detect.NONWORK not in hi)
    if p["part_single"] and single:
        g = _rebuild(df, r, f, hi_day[0], f.start, f.end, why=f"part:{hi_day[0]}")
        return [g] if g is not None and g.kwh > 0 else [f]
    if p["part_split"] and set(hi) == {"gecə", detect.NONWORK}:
        # a constant extra load also lifts the working-day evening; a night / weekend problem does not
        eve, night = mean.get("axşam", np.nan), mean.get("gecə", np.nan)
        if np.isfinite(eve) and np.isfinite(night) and night > 0 and eve >= p["part_eve_ratio"] * night:
            return [f]
        out = [g for g in (_rebuild(df, r, f, "gecə", f.start, f.end, why="part:night"),
                           _rebuild(df, r, f, detect.NONWORK, f.start, f.end, why="part:nonwork")) if g is not None and g.kwh > 0]
        return out or [f]
    return [f]


def quiet_to_allday(df, r, out: list[detect.Finding], p: dict) -> list[detect.Finding]:
    """A night row and a non-working-day row over mostly the same weeks: a constant extra load shows first in the
    quiet hours, so the two are one all-day problem (a baseload creep), as the jury would label it."""
    nights = [f for f in out if f.part == "gecə" and f.kind in ("run", "allday")]
    nonw = [f for f in out if f.part == detect.NONWORK and f.kind in ("run", "allday")]
    drop, add = set(), []
    for g in nights:
        for w in nonw:
            lo, hi = max(g.start, w.start), min(g.end, w.end)
            ov = (hi - lo).days + 1
            if ov <= 0 or ov < p["quiet_overlap"] * min(g.days, w.days):
                continue
            d0, d1 = min(g.start, w.start), max(g.end, w.end)
            if (d1 - d0).days + 1 < p["quiet_min_days"]:
                continue
            dates = df["date"].to_numpy()
            hrs = np.flatnonzero((dates >= np.datetime64(d0)) & (dates <= np.datetime64(d1)))
            big = g if g.kwh >= w.kwh else w
            add.append(dataclasses.replace(big, kind="allday", part=detect.ALLDAY, start=d0, end=d1, hours=hrs,
                                           excess_by_hour=r[hrs], kwh=float(r[hrs].sum()),
                                           detail={**big.detail, "refined": "quiet_allday"}))
            if p["quiet_replace"]:
                drop.update({id(g), id(w)})
    return [f for f in out if id(f) not in drop] + [f for f in add if f.kwh > 0]


def merge_same_part(df, r, out: list[detect.Finding], p: dict) -> list[detect.Finding]:
    rows = sorted((f for f in out if f.kind in ("run", "allday")), key=lambda f: (f.part, f.start))
    rest = [f for f in out if f.kind not in ("run", "allday")]
    merged: list[detect.Finding] = []
    for f in rows:
        g = merged[-1] if merged else None
        if g is not None and g.part == f.part and (f.start - g.end).days <= p["merge_gap"]:
            d0, d1 = min(g.start, f.start), max(g.end, f.end)
            hs = np.union1d(np.asarray(g.hours, int), np.asarray(f.hours, int))
            # the days between the two rows belong to the merged period: count their hours of this part too
            dates = df["date"].to_numpy()
            fill = np.flatnonzero(_mask(df, f.part) & (dates >= np.datetime64(d0)) & (dates <= np.datetime64(d1)))
            hs = np.union1d(hs, fill)
            big = g if g.kwh >= f.kwh else f
            merged[-1] = dataclasses.replace(big, start=d0, end=d1, hours=hs, excess_by_hour=r[hs], kwh=float(r[hs].sum()),
                                             z=max(g.z, f.z), detail={**big.detail, "refined": "merged"})
        else:
            merged.append(f)
    return merged + rest


def shoulders(df, pred, sigma, out: list[detect.Finding], p: dict) -> list[detect.Finding]:
    taken = np.zeros(len(df), bool)
    for f in out:
        taken[np.asarray(f.hours, int)] = True
    add = []
    for c in short.detect_shoulder(df, pred, sigma, taken, dict(sh_unit=2.0, sh_run=p["sh_promote_z"])):
        if c["n_days"] < p["sh_promote_days"]:
            continue
        hrs = np.asarray(c["hours"], int)
        ex = (df["kwh"].to_numpy(float) - pred)[hrs]
        add.append(detect.Finding(kind="run", part=c["part"], start=pd.Timestamp(c["start"]), end=pd.Timestamp(c["end"]),
                                  kwh=float(np.clip(ex, 0, None).sum()), z=float(c["z"]), hours=hrs,
                                  excess_by_hour=np.clip(ex, 0, None), detail={"refined": "shoulder"}))
    return out + add


def _restat(df, r, sigma, pred, f: detect.Finding) -> detect.Finding:
    """Fresh statistics for a row this pass made or re-cut, in the shape detect.find_runs gives them (the evidence
    text and the cause classifier read them)."""
    hrs = np.asarray(f.hours, int)
    dates = df["date"].to_numpy()[hrs]
    u = pd.DataFrame({"date": dates, "r": r[hrs], "v": sigma[hrs] ** 2}).groupby("date").sum()
    u["z"] = u["r"] / np.sqrt(u["v"])
    f.z = float(u["r"].sum() / np.sqrt(u["v"].sum()))
    f.detail = {
        **{k: v for k, v in f.detail.items() if k in ("refined", "trimmed")},
        "n_days": int(len(u)),
        "daily_excess": u.reset_index()[["date", "r", "z"]].assign(date=lambda d: pd.to_datetime(d["date"]).dt.strftime("%Y-%m-%d")).round(1).to_dict("records"),
        "mean_temp": float(df["temp"].to_numpy()[hrs].mean()),
        "actual_mean": float(df["kwh"].to_numpy()[hrs].mean()),
        "expected_mean": float(np.asarray(pred, float)[hrs].mean()),
    }
    return f


def refine(df: pd.DataFrame, pred: np.ndarray, sigma: np.ndarray, out: list[detect.Finding], p: dict) -> list[detect.Finding]:
    r = df["kwh"].to_numpy(float) - np.asarray(pred, float)
    sigma = np.maximum(np.asarray(sigma, float), 0.5)
    if p.get("gap_split"):
        out = [g for f in out for g in split_gaps(df, r, sigma, f, p)]
    if p.get("part_refine"):
        out = [g for f in out for g in refine_part(df, r, sigma, f, p)]
    if p.get("quiet_allday"):
        out = quiet_to_allday(df, r, out, p)
    if p.get("merge_parts"):
        out = merge_same_part(df, r, out, p)
    if p.get("sh_promote"):
        out = shoulders(df, pred, sigma, out, p)
    return [_restat(df, r, sigma, pred, f) if f.detail.get("refined") else f for f in out]
