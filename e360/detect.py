"""Turn hourly residuals into waste findings (periods, day-part, excess kWh).

Three detectors, each aimed at a different way waste hides in a meter:

1. **Runs** – day × day-part residual scores, segmented into contiguous runs
   (a block of days, a ramp, a single bad day, a holiday that was not set back).
2. **Spikes** – single hours far outside the noise that no run explains.
3. **Cross-regime checks** – waste that repeats every day is absorbed by any
   per-hour model, so we compare regimes that should look alike:
   a non-working day vs. a workday night, and an unoccupied shoulder hour vs.
   the same day's night.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .baseline import Baseline, fit_offhours_reference

NONWORK = "qeyri-iş günü"
ALLDAY = "bütün gün"
WORK_PARTS = ["gecə", "səhər tezdən", "iş saatları", "axşam"]

# Detection thresholds, exposed so the bench (ml/bench.py) can tune them on synthetic years.
DEFAULTS: dict[str, float] = {
    "z_unit": 3.0,  # a day × day-part unit is flagged at this z
    "z_bridge": 1.5,  # one weaker unit between two flagged ones keeps the run going
    "z_run": 5.0,  # a multi-day run must reach this combined z
    "z_single": 4.5,  # a single-day run must reach this z
    "min_kwh": 25.0,  # a run must carry at least this excess
    "spike_z": 6.0,  # hourly z for spikes
    "spike_min_kwh": 15.0,
    "allday_overlap": 0.6,  # day-part runs overlapping this share are one 24-hour problem
    "allday_min_parts": 3,
    "extend_z": 2.0,  # off-hours runs extend to non-working days when those hours reach this z
    "nw_min_kwh_h": 2.0,  # non-working-day uplift: minimum kWh/h above the workday night
    "nw_min_months": 2,
    "sh_min_kwh_h": 3.0,  # shoulder hours: minimum kWh/h above the same day's night
    "clean_k": 3.0,  # hours within clean_k·sigma are "clean" for references
    "floor_abs": 50.0,  # findings below max(floor_abs, floor_rel·annual kWh) are dropped
    "floor_rel": 2e-4,
    "net_chronic_min": 300.0,  # a non-working-day run left after netting the chronic uplift
    "part_cal": 1.0,  # relabel runs by where their excess sits (e360/parts.py), when the model is present
    "part_min_p": 0.6,  # ... only when the part model is at least this sure
    # rows that share hours (real buildings): see e360/run.py _resolve_overlaps; benched in ml/README.md
    "overlap_trim": 0.0,
    "overlap_drop_contained": 0.0,
    "allday_net_chronic": 0.0,
    # second pass (e360/refine.py), benched 10 Dec on 300 held-out years (jury objective 2.594 → 2.637; train 2.255 → 2.263):
    # gap split, same-part merge and the single-part relabel help; the night + non-working-day split and promoting
    # shoulder candidates cost more in false rows / lost baseload creeps than they gain, so they stay off
    "gap_split": 1.0,
    "gap_min_days": 30,  # rows at least this long are checked for a normal gap
    "gap_days": 10,  # a gap of this many days back at normal splits the row
    "gap_on": 1.5,  # day z (3-day median) at or above this: the problem is on
    "gap_off": 0.5,  # below this: normal
    "gap_min_seg": 5,  # pieces shorter than this are dropped
    "part_refine": 1.0,
    "part_single": 1.0,  # one part consistently above: the row is that part
    "part_use_dom": 1.0,  # ... also when it dominates the excess per hour
    "part_split": 0.0,  # only nights and non-working days above: a night row and a non-working-day row
    "part_zc": 1.5,  # a day counts as above the expectation in a part at this z
    "part_hi": 0.75,  # a part is "consistently above" on at least this share of days
    "part_lo": 0.5,  # ... and the other working-day parts at most this share
    "part_dom": 2.0,  # ... or its excess per hour is at least this × every other part's
    "part_eve_ratio": 0.5,  # evening excess ≥ this × night excess: a constant all-day load, keep all day
    "quiet_allday": 1.0,  # a night row + a non-working-day row over the same weeks → one all-day row
    "quiet_overlap": 0.5,
    "quiet_min_days": 21,
    "quiet_replace": 0.0,  # keep the night and non-working-day rows next to it (benched: better than replacing)
    "merge_parts": 1.0,
    "merge_gap": 3,
    "sh_promote": 0.0,
    "overlap_net": 2.0,  # shared hours of an all-day row and a part-of-day row: 0 both count them, 1 the part row keeps them, 2 split at the all-day level
    "row_check": 1.0,  # learned last check (e360/rowcheck.py): drop near-certain false rows, calibrate kWh
    "sh_promote_z": 15.0,
    "sh_promote_days": 5,
}


def params(over: dict | None = None) -> dict:
    return {**DEFAULTS, **(over or {})}


@dataclass
class Finding:
    kind: str  # run | spike | nonwork_uplift | shoulder_hours | allday
    part: str  # official day-part label
    start: pd.Timestamp
    end: pd.Timestamp
    kwh: float
    z: float
    hours: np.ndarray  # row indices of hours counted in kwh
    excess_by_hour: np.ndarray  # same length as hours
    detail: dict = field(default_factory=dict)
    cause: str = ""
    cls: str = ""
    equipment: str = ""
    action: str = ""
    evidence: str = ""
    confidence: str = "orta"
    fixability: float = 0.9
    causes: list = field(default_factory=list)  # ranked [{"code", "label_az", "p"}]

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


def _units(df: pd.DataFrame, r: np.ndarray, var: np.ndarray) -> pd.DataFrame:
    track = np.where(df["work"].to_numpy(), df["part"].to_numpy(), NONWORK)
    u = pd.DataFrame(
        {"date": df["date"].to_numpy(), "track": track, "r": r, "v": var, "kwh": df["kwh"].to_numpy(),
         "temp": df["temp"].to_numpy()}
    )
    g = u.groupby(["track", "date"], sort=True).agg(
        r=("r", "sum"), v=("v", "sum"), n=("r", "size"), kwh=("kwh", "sum"), temp=("temp", "mean")
    )
    g["z"] = g["r"] / np.sqrt(g["v"])
    return g.reset_index()


def _segment(units: pd.DataFrame, z_unit=3.0, z_bridge=1.5, z_run=5.0, z_single=4.5, min_kwh=25.0):
    runs = []
    for track, g in units.groupby("track"):
        g = g.sort_values("date").reset_index(drop=True)
        flag = (g["z"] >= z_unit) & (g["r"] >= min_kwh / 4)
        i = 0
        while i < len(g):
            if not flag[i]:
                i += 1
                continue
            j = i
            while True:
                if j + 1 < len(g) and flag[j + 1]:
                    j += 1
                elif j + 2 < len(g) and flag[j + 2] and g["z"][j + 1] >= z_bridge:
                    j += 2
                else:
                    break
            seg = g.iloc[i : j + 1]
            zr = seg["r"].sum() / np.sqrt(seg["v"].sum())
            need = z_single if len(seg) == 1 else z_run
            if zr >= need and seg["r"].sum() >= min_kwh:
                runs.append((track, seg))
            i = j + 1
    return runs


def _hours_in(df, track, dates):
    d = df["date"].isin(dates).to_numpy()
    if track == NONWORK:
        return np.flatnonzero(d & ~df["work"].to_numpy())
    return np.flatnonzero(d & df["work"].to_numpy() & (df["part"].to_numpy() == track))


def find_runs(df: pd.DataFrame, base: Baseline, p: dict | None = None) -> list[Finding]:
    p = params(p)
    r = df["kwh"].to_numpy(float) - base.expected
    r = np.nan_to_num(r)
    units = _units(df, r, base.sigma**2)
    out = []
    segs = _segment(units, p["z_unit"], p["z_bridge"], p["z_run"], p["z_single"], p["min_kwh"])
    for track, seg in segs:
        idx = _hours_in(df, track, set(seg["date"]))
        ex = r[idx]
        out.append(
            Finding(
                kind="run",
                part=track,
                start=seg["date"].min(),
                end=seg["date"].max(),
                kwh=float(ex.sum()),
                z=float(seg["r"].sum() / np.sqrt(seg["v"].sum())),
                hours=idx,
                excess_by_hour=ex,
                detail={
                    "n_days": int(len(seg)),
                    "daily_excess": seg[["date", "r", "z"]].assign(date=seg["date"].dt.strftime("%Y-%m-%d")).round(1).to_dict("records"),
                    "mean_temp": float(seg["temp"].mean()),
                    "actual_mean": float(df["kwh"].to_numpy()[idx].mean()),
                    "expected_mean": float(base.expected[idx].mean()),
                },
            )
        )
    return _merge_allday(df, out, p["allday_overlap"], p["allday_min_parts"])


def _merge_allday(df: pd.DataFrame, runs: list[Finding], overlap=0.6, min_parts=3) -> list[Finding]:
    """If the same days are flagged in ≥3 day-parts (or night+evening+non-work), it is one
    24-hour problem, which the official table calls 'bütün gün'."""
    used: set[int] = set()
    merged: list[Finding] = []
    for i, a in enumerate(runs):
        if i in used:
            continue
        group = [i]
        for j, b in enumerate(runs):
            if j == i or j in used or b.part == a.part:
                continue
            ov = (min(a.end, b.end) - max(a.start, b.start)).days + 1
            if ov >= overlap * min(a.days, b.days):
                group.append(j)
        parts = {runs[k].part for k in group}
        offparts = parts & {"gecə", "axşam", "səhər tezdən", NONWORK}
        if len(parts) >= min_parts and len(offparts) >= 2:
            used.update(group)
            hours = np.concatenate([runs[k].hours for k in group])
            ex = np.concatenate([runs[k].excess_by_hour for k in group])
            merged.append(
                Finding(
                    kind="allday",
                    part=ALLDAY,
                    start=min(runs[k].start for k in group),
                    end=max(runs[k].end for k in group),
                    kwh=float(ex.sum()),
                    z=float(np.sqrt(sum(runs[k].z ** 2 for k in group))),
                    hours=hours,
                    excess_by_hour=ex,
                    detail={"merged_parts": sorted(parts), "n_days": max(runs[k].detail["n_days"] for k in group),
                            "mean_temp": float(np.mean([runs[k].detail["mean_temp"] for k in group])),
                            "actual_mean": float(df["kwh"].to_numpy()[hours].mean()),
                            "expected_mean": float((df["kwh"].to_numpy()[hours] - ex).mean())},
                )
            )
    return merged + [r for k, r in enumerate(runs) if k not in used]


def find_spikes(df: pd.DataFrame, base: Baseline, taken: np.ndarray, z_hour=6.0, min_kwh=15.0) -> list[Finding]:
    r = np.nan_to_num(df["kwh"].to_numpy(float) - base.expected)
    z = r / base.sigma
    cand = np.flatnonzero((z >= z_hour) & (r >= min_kwh) & ~taken)
    out = []
    # group consecutive hours into one spike
    groups: list[list[int]] = []
    for i in cand:
        if groups and i - groups[-1][-1] <= 1:
            groups[-1].append(i)
        else:
            groups.append([i])
    for g in groups:
        idx = np.array(g)
        h0 = int(df["h"].iloc[idx[0]])
        part = NONWORK if not bool(df["work"].iloc[idx[0]]) else df["part"].iloc[idx[0]]
        out.append(
            Finding(
                kind="spike",
                part=part,
                start=df["date"].iloc[idx[0]],
                end=df["date"].iloc[idx[-1]],
                kwh=float(r[idx].sum()),
                z=float(z[idx].max()),
                hours=idx,
                excess_by_hour=r[idx],
                detail={"n_days": 1, "first_hour": h0, "n_hours": len(idx), "mean_temp": float(df["temp"].iloc[idx].mean()),
                        "actual_mean": float(df["kwh"].iloc[idx].mean()), "expected_mean": float(base.expected[idx].mean())},
            )
        )
    return out


def _month_segments(flags: pd.Series, weak: pd.Series | None = None) -> list[list]:
    """Consecutive flagged months; a single weakly-positive month between two flagged
    months is bridged (the waste did not stop, it just dipped under the threshold)."""
    keys = list(flags.index)
    f = flags.to_numpy().copy()
    if weak is not None:
        w = weak.reindex(flags.index).fillna(False).to_numpy()
        for i in range(1, len(f) - 1):
            if not f[i] and w[i] and f[i - 1] and f[i + 1]:
                f[i] = True
    segs, cur = [], []
    for k, v in zip(keys, f):
        if v:
            cur.append(k)
        elif cur:
            segs.append(cur)
            cur = []
    if cur:
        segs.append(cur)
    return segs


def find_nonwork_uplift(df: pd.DataFrame, base: Baseline, min_kwh_h=2.0, min_months=2) -> list[Finding]:
    """Non-working days should cost what a workday night costs at the same weather."""
    if (~df["work"]).sum() < 48:
        return []
    ref = fit_offhours_reference(df, base.clean)
    y = df["kwh"].to_numpy(float)
    d = y - ref
    month = df["ts"].dt.to_period("M").to_numpy()
    work = df["work"].to_numpy()
    off = work & ((df["h"] <= 6) | (df["h"] >= 21)).to_numpy()
    tab = pd.DataFrame({"m": month, "d": d, "nw": ~work, "off": off})
    nw = tab[tab.nw].groupby("m")["d"].median()
    wo = tab[tab.off].groupby("m")["d"].median()
    spread = tab[tab.off].groupby("m")["d"].apply(lambda s: np.median(np.abs(s - s.median())) * 1.4826)
    n_nw = tab[tab.nw].groupby("m").size()
    se = (spread * 1.25 / np.sqrt(n_nw)).reindex(spread.index)
    diff = (nw - wo).dropna()
    nw_level = tab[tab.nw].assign(y=y[tab.nw.to_numpy()]).groupby("m")["y"].median()
    thr = np.maximum(min_kwh_h, 0.06 * nw_level.reindex(diff.index))
    flags = (diff > thr) & (diff > 3.0 * se.reindex(diff.index).fillna(0))
    out = []
    for seg in _month_segments(flags, weak=diff > 3.0 * se.reindex(diff.index).fillna(0)):
        if len(seg) < min_months:
            continue
        in_seg = np.isin(month, seg) & ~work
        idx = np.flatnonzero(in_seg)
        per_hour = diff.reindex(month[idx]).to_numpy()
        dates = df["date"].to_numpy()[idx]
        out.append(
            Finding(
                kind="nonwork_uplift",
                part=NONWORK,
                start=pd.Timestamp(dates.min()),
                end=pd.Timestamp(dates.max()),
                kwh=float(per_hour.sum()),
                z=float(diff[seg].mean() / (spread[seg].mean() / np.sqrt(len(idx)) + 1e-9)),
                hours=idx,
                excess_by_hour=per_hour,
                detail={
                    "n_days": int(pd.Series(dates).nunique()),
                    "uplift_kwh_h": round(float(diff[seg].mean()), 2),
                    "nonwork_mean": round(float(y[idx].mean()), 1),
                    "workday_night_equiv": round(float((y[idx] - per_hour).mean()), 1),
                    "monthly_uplift": {str(k): round(float(v), 2) for k, v in diff.items()},
                    "mean_temp": float(df["temp"].to_numpy()[idx].mean()),
                    "actual_mean": float(y[idx].mean()),
                    "expected_mean": float((y[idx] - per_hour).mean()),
                },
            )
        )
    return out


def find_shoulder_hours(df: pd.DataFrame, base: Baseline, staff: int | None = None, min_kwh_h=3.0) -> list[Finding]:
    """Unoccupied hours next to the working day (early morning, late evening) should cost
    the same as that day's night. A schedule that starts at 05:00 every day, or never
    switches off in the evening, shows up here even though it repeats daily."""
    y = df["kwh"].to_numpy(float)
    work = df["work"].to_numpy()
    h = df["h"].to_numpy()
    occ = df["occ"].to_numpy(float)
    staff = staff or np.nanmax(occ)
    night = pd.Series(np.where(work & (h <= 3), y, np.nan)).groupby(df["date"].to_numpy()).transform("median").to_numpy()
    occ_med = pd.Series(occ).groupby([work, h]).transform("median").to_numpy()
    month = df["ts"].dt.to_period("M").to_numpy()
    out = []
    for hh in [4, 5, 6, 7, 18, 19, 20, 21, 22, 23]:
        sel = work & (h == hh) & (occ_med < 0.03 * staff)
        if sel.sum() < 40:
            continue
        diff = pd.Series(y[sel] - night[sel]).groupby(month[sel]).median()
        ref_noise = pd.Series(y[work & (h <= 3)] - night[work & (h <= 3)]).abs().median() * 1.4826 + 0.5
        flags = diff > max(min_kwh_h, 2.5 * ref_noise)
        for seg in _month_segments(flags):
            idx = np.flatnonzero(sel & np.isin(month, seg))
            ex = y[idx] - night[idx]
            ex = np.where(ex > 0, ex, 0)
            if ex.sum() < 50:
                continue
            dates = df["date"].to_numpy()[idx]
            out.append(
                Finding(
                    kind="shoulder_hours",
                    part=df["part"].iloc[idx[0]],
                    start=pd.Timestamp(dates.min()),
                    end=pd.Timestamp(dates.max()),
                    kwh=float(ex.sum()),
                    z=float(diff[seg].mean() / ref_noise * np.sqrt(len(idx))),
                    hours=idx,
                    excess_by_hour=ex,
                    detail={"hour": int(hh), "n_days": int(pd.Series(dates).nunique()),
                            "uplift_kwh_h": round(float(diff[seg].mean()), 2),
                            "mean_temp": float(df["temp"].to_numpy()[idx].mean()),
                            "actual_mean": float(y[idx].mean()), "expected_mean": float(night[idx].mean())},
                )
            )
    return _merge_shoulder(out)


def _merge_shoulder(fs: list[Finding]) -> list[Finding]:
    """Adjacent shoulder hours with the same day-part and months are one finding."""
    by_key: dict[tuple, list[Finding]] = {}
    for f in fs:
        by_key.setdefault((f.part, f.start, f.end), []).append(f)
    out = []
    for (part, s, e), group in by_key.items():
        if len(group) == 1:
            out.append(group[0])
            continue
        hours = np.concatenate([g.hours for g in group])
        ex = np.concatenate([g.excess_by_hour for g in group])
        f = group[0]
        f.hours, f.excess_by_hour, f.kwh = hours, ex, float(ex.sum())
        f.detail["hours_of_day"] = sorted(g.detail["hour"] for g in group)
        f.detail["uplift_kwh_h"] = round(float(np.mean([g.detail["uplift_kwh_h"] for g in group])), 2)
        out.append(f)
    return out


OFF_PARTS = {"gecə": [23, 0, 1, 2, 3, 4], "səhər tezdən": [5, 6, 7], "axşam": [18, 19, 20, 21, 22]}


def _extend_to_all_days(df: pd.DataFrame, base: Baseline, runs: list[Finding], extend_z=2.0) -> list[Finding]:
    """A unit left on at night is left on every night, working day or not. Off-hours runs
    found on working days are extended to the same hours of non-working days in their
    period when those hours are also elevated; 'bütün gün' findings count every hour of
    every day in their period. Non-working-day runs fully explained by them are dropped."""
    r = np.nan_to_num(df["kwh"].to_numpy(float) - base.expected)
    var = base.sigma**2
    d = df["date"].to_numpy()
    h = df["h"].to_numpy()
    work = df["work"].to_numpy()
    for f in runs:
        in_rng = (d >= np.datetime64(f.start)) & (d <= np.datetime64(f.end))
        if f.kind == "run" and f.part in OFF_PARTS:
            extra = np.flatnonzero(in_rng & ~work & np.isin(h, OFF_PARTS[f.part]))
            if len(extra) and r[extra].sum() / np.sqrt(var[extra].sum()) >= extend_z:
                f.hours = np.concatenate([f.hours, extra])
                f.excess_by_hour = np.concatenate([f.excess_by_hour, r[extra]])
                f.kwh = float(f.excess_by_hour.sum())
                f.detail["incl_nonwork_days"] = True
        elif f.kind == "allday":
            # absorb non-working-day runs that touch the 24-hour period (a weekend inside it)
            for g in runs:
                if g.part == NONWORK and g.kind == "run" and g.start <= f.end + pd.Timedelta(days=2) \
                        and g.end >= f.start - pd.Timedelta(days=2):
                    f.start, f.end = min(f.start, g.start), max(f.end, g.end)
            in_rng = (d >= np.datetime64(f.start)) & (d <= np.datetime64(f.end))
            idx = np.flatnonzero(in_rng)
            f.hours, f.excess_by_hour, f.kwh = idx, r[idx], float(r[idx].sum())
    claimed = np.zeros(len(df), bool)
    for f in runs:
        if f.part != NONWORK:
            claimed[f.hours] = True
    keep = []
    for f in runs:
        if f.part == NONWORK and f.kind == "run":
            day_idx = np.flatnonzero(np.isin(d, f.hours.size and np.unique(d[f.hours])))
            pos = np.clip(r[day_idx], 0, None)
            share = pos[claimed[day_idx]].sum() / max(pos.sum(), 1e-9)
            rest = r[day_idx][~claimed[day_idx]]
            if share >= 0.5 and rest.sum() / np.sqrt(var[day_idx][~claimed[day_idx]].sum() + 1e-9) < 4:
                continue
        keep.append(f)
    return keep


def detect_all(df: pd.DataFrame, base: Baseline, staff: int | None = None, p: dict | None = None,
               shoulder: bool = True) -> list[Finding]:
    p = params(p)
    runs = _extend_to_all_days(df, base, find_runs(df, base, p), p["extend_z"])
    taken = np.zeros(len(df), bool)
    for f in runs:
        taken[f.hours] = True
    spikes = find_spikes(df, base, taken, p["spike_z"], p["spike_min_kwh"])
    cross = []
    # The shoulder-hour check needs real occupancy ("unoccupied" evening hours); skip it when occupancy is estimated.
    shoulders = find_shoulder_hours(df, base, staff, p["sh_min_kwh_h"]) if shoulder else []
    for f in find_nonwork_uplift(df, base, p["nw_min_kwh_h"], int(p["nw_min_months"])) + shoulders:
        # a cross-regime finding that mostly re-counts hours a run already explains is a duplicate
        if f.kind == "shoulder_hours" and taken[f.hours].mean() > 0.3:
            keep = ~taken[f.hours]
            if keep.sum() < 0.5 * len(f.hours) or f.excess_by_hour[keep].sum() < 100:
                continue
            f.hours, f.excess_by_hour = f.hours[keep], f.excess_by_hour[keep]
            f.kwh = float(f.excess_by_hour.sum())
        cross.append(f)
    return runs + spikes + cross
