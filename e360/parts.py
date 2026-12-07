"""Day-part calibration: which part of the day a finding belongs to, read from where its excess sits.

The detector finds runs per track (workday night / early morning / working hours / evening, and
non-working days). A unit left on every night shows up as a workday-night run *and* a
non-working-day run; a constant load that grows slowly is often caught on non-working days
first. The jury scores the part of day exactly, so a right period with the wrong part counts
as a miss and the leftover piece as a false row.

For each run, this module measures the residual over the run's period in six day-parts
(workday night, early morning, working hours, evening; non-working-day night and day): the
mean excess kW of each relative to the largest, and its z. A gradient-boosting classifier
trained on the synthetic bench's train split (`ml/train_parts.py`) maps that profile to the
official part. A run is relabelled only when the model is confident; its hours and kWh are then
recounted for the new part over the same period, and runs that end up with the same part and
overlapping periods are merged.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .baseline import Baseline

MODEL_PATH = Path(__file__).resolve().parent / "models" / "part_hgb.joblib"
NONWORK = "qeyri-iş günü"
ALLDAY = "bütün gün"
NIGHT = [23, 0, 1, 2, 3, 4]
PROFILE = {
    "gecə": (True, NIGHT),
    "səhər tezdən": (True, [5, 6, 7]),
    "iş saatları": (True, list(range(8, 18))),
    "axşam": (True, list(range(18, 23))),
    "nw_night": (False, NIGHT),
    "nw_day": (False, list(range(5, 23))),
}
LABELS = ["gecə", "səhər tezdən", "iş saatları", "axşam", NONWORK, ALLDAY]
KINDS = ("run", "allday")
_MODEL = None


def profile(df: pd.DataFrame, r: np.ndarray, var: np.ndarray, start, end, part: str, kind: str) -> dict:
    """Scale-free signature of where the excess sits over [start, end]."""
    d = df["date"].to_numpy()
    in_rng = (d >= np.datetime64(start)) & (d <= np.datetime64(end))
    work = df["work"].to_numpy()
    h = df["h"].to_numpy()
    kw, z = {}, {}
    for name, (w, hrs) in PROFILE.items():
        m = in_rng & (work == w) & np.isin(h, hrs)
        if m.any():
            kw[name] = float(r[m].mean())
            z[name] = float(r[m].sum() / np.sqrt(var[m].sum() + 1e-9))
        else:
            kw[name], z[name] = 0.0, 0.0
    top = max(max(kw.values()), 1e-9)
    f = {f"{k}_rel": max(v, 0.0) / top for k, v in kw.items()}
    f.update({f"{k}_z": float(np.clip(v, -20, 60)) for k, v in z.items()})
    f["days"] = float((pd.Timestamp(end) - pd.Timestamp(start)).days + 1)
    f["nw_share"] = float((~work[in_rng]).mean()) if in_rng.any() else 0.0
    for lab in LABELS:
        f[f"cur_{lab}"] = float(part == lab)
    f["kind_allday"] = float(kind == "allday")
    return f


def hours_for(df: pd.DataFrame, part: str, start, end) -> np.ndarray:
    """The hours a finding with this part counts over [start, end]."""
    d = df["date"].to_numpy()
    in_rng = (d >= np.datetime64(start)) & (d <= np.datetime64(end))
    work = df["work"].to_numpy()
    h = df["h"].to_numpy()
    if part == ALLDAY:
        m = in_rng
    elif part == NONWORK:
        m = in_rng & ~work
    elif part == "gecə":  # a unit left on at night is on every night
        m = in_rng & np.isin(h, NIGHT)
    else:
        m = in_rng & work & np.isin(h, PROFILE[part][1])
    return np.flatnonzero(m)


def load_model():
    global _MODEL
    if _MODEL is None:
        try:
            import joblib

            _MODEL = joblib.load(MODEL_PATH) if MODEL_PATH.exists() else False
        except Exception:  # noqa: BLE001 — a model that fails to load (e.g. another scikit-learn) means no relabel
            _MODEL = False
    return _MODEL or None


def predict(bundle, feats: list[dict]) -> np.ndarray:
    cols = bundle["columns"]
    X = np.nan_to_num(np.array([[f.get(c, 0.0) for c in cols] for f in feats], float))
    return bundle["model"].predict_proba(X)


def calibrate(df: pd.DataFrame, base: Baseline, found: list, min_p: float = 0.6, merge_gap: int = 2) -> list:
    bundle = load_model()
    if bundle is None:
        return found
    r = np.nan_to_num(df["kwh"].to_numpy(float) - base.expected)
    var = np.maximum(base.sigma, 0.5) ** 2
    idx = [i for i, f in enumerate(found) if f.kind in KINDS]
    if not idx:
        return found
    P = predict(bundle, [profile(df, r, var, found[i].start, found[i].end, found[i].part, found[i].kind) for i in idx])
    classes = list(bundle["model"].classes_)
    for i, p in zip(idx, P):
        f = found[i]
        k = int(np.argmax(p))
        new = classes[k]
        f.detail["part_p"] = round(float(p[k]), 3)
        if new == f.part or p[k] < min_p:
            continue
        hrs = hours_for(df, new, f.start, f.end)
        if not len(hrs) or r[hrs].sum() <= 0:
            continue
        f.detail["part_from"] = f.part
        f.part = new
        f.kind = "allday" if new == ALLDAY else "run"
        f.hours, f.excess_by_hour, f.kwh = hrs, r[hrs], float(r[hrs].sum())
    return _merge(df, r, found, merge_gap)


def _merge(df, r, found, gap: int) -> list:
    """Runs that now share a part and overlap (or touch within `gap` days) are one finding."""
    keep, used = [], set()
    cal = [i for i, f in enumerate(found) if f.kind in KINDS]
    for a in cal:
        if a in used:
            continue
        fa = found[a]
        for b in cal:
            if b == a or b in used or found[b].part != fa.part:
                continue
            fb = found[b]
            if "part_from" not in fa.detail and "part_from" not in fb.detail:
                continue  # only pieces a relabel created are merged; the detector's own splits stay as found
            if fb.start <= fa.end + pd.Timedelta(days=gap) and fb.end >= fa.start - pd.Timedelta(days=gap):
                used.add(b)
                fa.start, fa.end = min(fa.start, fb.start), max(fa.end, fb.end)
                fa.z = float(np.hypot(fa.z, fb.z))
                fa.detail.setdefault("merged_runs", 1)
                fa.detail["merged_runs"] += 1
                hrs = hours_for(df, fa.part, fa.start, fa.end)
                fa.hours, fa.excess_by_hour, fa.kwh = hrs, r[hrs], float(r[hrs].sum())
        used.add(a)
        keep.append(fa)
    return keep + [f for i, f in enumerate(found) if f.kind not in KINDS]
