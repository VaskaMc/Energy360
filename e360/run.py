"""Glue between the tolerant reader, the V2 OOF baseline and the findings engine."""
from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd

from . import classify, detect, ingest, parts, refine, rowcheck
from .baseline import Baseline

REGIME_WORK_HOUR = "İş saatı"
REGIME_OFF_HOUR = "Qeyri-iş saatı"
REGIME_OFF_DAY = "Qeyri-iş günü"


def regularize(ds: ingest.Dataset) -> tuple[pd.DataFrame, list[str]]:
    """Make the hours continuous: the baseline and the simulator index hours by position.
    Missing hours are interpolated (and reported), never silently invented in bulk."""
    df = ds.df.set_index("ts")
    issues = list(ds.issues)
    full = pd.date_range(df.index.min(), df.index.max(), freq="h")
    df["meter_observed"] = df["kwh"].notna()
    missing = full.difference(df.index)
    if len(missing):
        if len(missing) > 0.05 * len(full):
            raise ValueError(f"{len(missing)} saat çatışmır (faylın {len(missing) / len(full):.0%}-i); təhlil etibarlı olmaz")
        df = df.reindex(full)
        df["kwh"] = df["kwh"].interpolate(limit_direction="both")
        df["temp"] = df["temp"].interpolate(limit_direction="both")
        df["occ"] = df["occ"].interpolate(limit_direction="both")
        df["date"] = df.index.normalize()
        df["work"] = df.groupby("date")["work"].transform(lambda s: s.ffill().bfill())
        df["work"] = df["work"].fillna(pd.Series(df.index.dayofweek < 5, index=df.index)).astype(bool)
        issues.append(f"{len(missing)} çatışmayan saat qonşu saatlardan interpolyasiya edildi")
    df["kwh"] = df["kwh"].interpolate(limit_direction="both")
    df = df.reset_index().rename(columns={"index": "ts"})
    df["h"] = df["ts"].dt.hour
    df["dow"] = df["ts"].dt.dayofweek
    df["doy"] = df["ts"].dt.dayofyear
    df["date"] = df["ts"].dt.normalize()
    df["part"] = df["h"].map(ingest.part_of_day)
    if df["ts"].dt.to_period("M").nunique() < 3:
        raise ValueError("Ən azı 3 aylıq saatlıq məlumat lazımdır (model aylar üzrə çarpaz yoxlanılır)")
    return df, issues


def regimes(df: pd.DataFrame) -> np.ndarray:
    work = df["work"].to_numpy()
    h = df["h"].to_numpy()
    return np.where(~work, REGIME_OFF_DAY, np.where((h >= 8) & (h < 18), REGIME_WORK_HOUR, REGIME_OFF_HOUR))


def findings(df: pd.DataFrame, pred: np.ndarray, sigma: np.ndarray, equipment: list[dict] | None = None,
             staff: int | None = None, params: dict | None = None, use_model: bool = True,
             occ_estimated: bool = False) -> list[detect.Finding]:
    """Residuals of the given baseline → classified findings, largest first.
    `params` overrides detect.DEFAULTS (thresholds tuned on the synthetic bench)."""
    p = detect.params(params)
    y = df["kwh"].to_numpy(float)
    sigma = np.maximum(np.asarray(sigma, float), 0.5)
    clean = np.abs(y - pred) < p["clean_k"] * sigma
    base = Baseline(np.asarray(pred, float), sigma, clean, 0.0, 0.0, pred, pred, {})
    out = detect.detect_all(df, base, staff, p, shoulder=not occ_estimated)
    out = _net_chronic(out, p["net_chronic_min"])
    if p["part_cal"]:
        out = parts.calibrate(df, base, out, p["part_min_p"])
    out = _resolve_overlaps(df, out, p)
    out = refine.refine(df, pred, sigma, out, p)
    floor = max(p["floor_abs"], p["floor_rel"] * float(np.nansum(y)))
    out = sorted((f for f in out if f.kwh >= floor), key=lambda f: -f.kwh)
    # Same-weather "normal" days in the evidence must not come from inside another finding.
    normal = clean.copy()
    for f in out:
        normal[np.asarray(f.hours, int)] = False
    cbase = dataclasses.replace(base, clean=normal)
    for f in out:
        classify.classify(df, cbase, f, equipment, use_model)
    # learned last check: drop near-certain false rows, calibrate kWh (e360/rowcheck.py, ml/rowfilter.py)
    out = rowcheck.check(df, pred, out, p)
    for f in out:
        f.detail["kwh_pre_net"] = float(f.kwh)
    if p.get("overlap_net"):
        out = [f for f in _net_overlaps(out, int(p["overlap_net"]), floor) if f.kwh >= floor]
    for f in out:
        _arith(df, f)
    return sorted(out, key=lambda f: -f.kwh)


def _num(x: float, d: int = 0) -> str:
    return f"{x:,.{d}f}".replace(",", " ").replace(".", ",")


def _clock(hod: set[int]) -> str:
    """The clock hours of a row as one range: {23, 0, …, 5} → 23:00–05:59."""
    if len(hod) == 24:
        return "00:00–23:59"
    start = next((h for h in sorted(hod) if (h - 1) % 24 not in hod), min(hod))
    end = start
    while (end + 1) % 24 in hod:
        end = (end + 1) % 24
    if len({(start + i) % 24 for i in range((end - start) % 24 + 1)}) != len(hod):
        return ", ".join(f"{h:02d}:00" for h in sorted(hod))
    return f"{start:02d}:00–{end:02d}:59"


def _arith(df: pd.DataFrame, f: detect.Finding) -> None:
    """Close the evidence with the arithmetic from the row's hours to the table's kWh, so anyone can redo it from the
    raw file: which days and clock hours, measured excess, the learned correction, and what an overlapping row took."""
    hrs = np.asarray(f.hours, int)
    if not len(hrs) or not getattr(f, "evidence", ""):
        return
    d = f.detail
    days = len(np.unique(df["date"].to_numpy()[hrs]))
    clock = _clock({int(h) for h in df["h"].to_numpy()[hrs]})
    k = float(d.get("kwh_factor", 1.0))
    measured = float(d["kwh_measured"]) if "kwh_measured" in d else float(d.get("kwh_pre_net", f.kwh))
    pre = float(d.get("kwh_pre_net", f.kwh))
    txt = f"; hesab: {days} gün × {clock} = {len(hrs)} saat, saatda orta +{_num(measured / len(hrs), 1)} → {_num(measured)} kVt·saat"
    if abs(k - 1.0) >= 0.005:
        txt += f", öyrənilmiş düzəliş × {_num(k, 2)} = {_num(pre)}"
    sh = d.get("shared")
    if sh and abs(f.kwh - pre) >= 0.5:
        if f.part == "bütün gün":
            txt += (f"; {' və '.join(sh['parts'])} sətirləri ilə ortaq {sh['hours']} saatda burada yalnız saatda "
                    f"≤ {_num(sh['level'], 1)} sayılıb, artığı o sətirlərdədir → {_num(f.kwh)}")
        elif sh.get("level") is not None:
            txt += (f"; bütün gün sətri ilə ortaq {sh['hours']} saatda saatda ≤ {_num(sh['level'], 1)} orada sayılıb, "
                    f"burada yalnız artığı → {_num(f.kwh)}")
    f.evidence += txt


def _net_overlaps(out: list[detect.Finding], mode: int, floor: float = 0.0) -> list[detect.Finding]:
    """An all-day row and a night, working-hours or other part row over the same weeks share hours, and the jury
    adds up the rows that match one period: the shared excess must be counted once.
    mode 1: the part row keeps the shared hours, the all-day row drops them.
    mode 2: the all-day row keeps its own level there (median excess per hour on its unshared hours), the part row
    keeps what is above it. An all-day row with less than the floor outside the shared hours is dropped first."""
    alld = [f for f in out if f.part == "bütün gün"]
    for a in alld:
        ah = np.asarray(a.hours, int)
        ae = np.asarray(a.excess_by_hour, float)
        shared = {}
        for g in out:
            if g is a or g.part == "bütün gün" or g.end < a.start or g.start > a.end:
                continue
            for k, i in enumerate(np.asarray(g.hours, int)):
                shared.setdefault(int(i), []).append((g, k))
        if not shared:
            continue
        m = np.array([int(i) in shared for i in ah])
        if ae[~m].sum() < floor:  # nothing of its own outside the part rows: the all-day row goes, they stay whole
            a.excess_by_hour, a.kwh = ae * 0.0, 0.0
            continue
        level = max(float(np.median(ae[~m])), 0.0) if (~m).any() else 0.0
        for j in np.where(m)[0]:
            for g, k in shared[int(ah[j])]:
                ge = np.asarray(g.excess_by_hour, float)
                if mode == 2:
                    take = min(level, max(ge[k], 0.0))
                    ge[k] -= take
                    g.excess_by_hour = ge
                    ae[j] = take
                else:
                    ae[j] = 0.0
        a.excess_by_hour = ae
        a.kwh = float(ae.sum())
        a.detail["overlap_net"] = mode
        others = list({id(g): g for hs in shared.values() for g, _ in hs}.values())
        a.detail["shared"] = dict(hours=int(m.sum()), level=round(level, 1), parts=sorted({g.part for g in others}))
        for g in others:
            n = len(set(np.asarray(g.hours, int).tolist()) & set(ah.tolist()))
            g.detail["shared"] = dict(hours=int(n), level=round(level, 1) if mode == 2 else None, parts=["bütün gün"])
    for g in out:
        if g.part != "bütün gün":
            g.kwh = float(np.asarray(g.excess_by_hour, float).sum())
    return out


def _net_chronic(out: list[detect.Finding], min_kwh: float = 300.0) -> list[detect.Finding]:
    """A non-working-day run inside a chronic non-working-day uplift already contains that uplift.
    Count only what is above it; drop the run if what is left is small."""
    chronic = [f for f in out if f.kind == "nonwork_uplift"]
    if not chronic:
        return out
    per_hour = {}
    for c in chronic:
        for i, v in zip(c.hours, c.excess_by_hour):
            per_hour[int(i)] = float(v)
    kept = []
    for f in out:
        if f.kind == "run" and f.part == detect.NONWORK:
            adj = np.array([v - per_hour.get(int(i), 0.0) for i, v in zip(f.hours, f.excess_by_hour)])
            if adj.sum() < min_kwh:
                continue
            f.excess_by_hour, f.kwh = adj, float(adj.sum())
        kept.append(f)
    return kept


def _resolve_overlaps(df: pd.DataFrame, out: list[detect.Finding], p: dict) -> list[detect.Finding]:
    """Rows that share hours. On real buildings the detector can write two all-day rows over the same weeks, an
    all-day row over a working-hours or night run, or an all-day row on top of the year-long non-working-day uplift.
    The jury adds up rows that match one waste period, so shared hours are counted twice and extra rows score as false.
    Each step is a switch in detect.DEFAULTS, kept only if the bench says it helps (ml/README.md)."""
    if p.get("allday_net_chronic"):  # count only what an all-day row adds above the chronic uplift, as _net_chronic does
        per_hour = {}
        for c in out:
            if c.kind == "nonwork_uplift":
                for i, v in zip(c.hours, c.excess_by_hour):
                    per_hour[int(i)] = float(v)
        if per_hour:
            for f in out:
                if f.kind == "allday":
                    adj = np.array([v - per_hour.get(int(i), 0.0) for i, v in zip(f.hours, f.excess_by_hour)])
                    f.excess_by_hour, f.kwh = adj, float(adj.sum())
    if p.get("overlap_trim"):  # same part, overlapping dates: the larger row keeps them, the smaller loses those days
        dates = df["date"].to_numpy()
        rows = sorted((f for f in out if f.kind in parts.KINDS), key=lambda f: -f.kwh)
        kept: list[detect.Finding] = []
        for f in rows:
            for g in kept:
                if g.part != f.part or f.start > g.end or f.end < g.start:
                    continue
                if g.start <= f.start and f.end <= g.end:
                    f = None
                    break
                if f.start < g.start:
                    f.end = g.start - pd.Timedelta(days=1)
                else:
                    f.start = g.end + pd.Timedelta(days=1)
                hrs = np.asarray(f.hours, int)
                ex = np.asarray(f.excess_by_hour, float)
                d = dates[hrs]
                m = (d >= np.datetime64(f.start)) & (d <= np.datetime64(f.end))
                f.hours, f.excess_by_hour, f.kwh = hrs[m], ex[m], float(ex[m].sum())
                f.detail["trimmed"] = True
                if not m.any() or f.kwh <= 0:
                    f = None
                    break
            if f is not None:
                kept.append(f)
        out = kept + [f for f in out if f.kind not in parts.KINDS]
    if p.get("overlap_drop_contained"):  # a part-of-day run wholly inside an all-day row is the same waste, told twice
        allday = [f for f in out if f.kind == "allday"]
        out = [f for f in out if not (f.kind == "run" and f.part != detect.NONWORK
                                      and any(g.start <= f.start and f.end <= g.end for g in allday))]
    return out
