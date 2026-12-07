"""Glue between the tolerant reader, the V2 OOF baseline and the findings engine."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import classify, detect, ingest, parts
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
    floor = max(p["floor_abs"], p["floor_rel"] * float(np.nansum(y)))
    out = sorted((f for f in out if f.kwh >= floor), key=lambda f: -f.kwh)
    for f in out:
        classify.classify(df, base, f, equipment, use_model)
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
