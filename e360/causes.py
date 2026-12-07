"""Learned cause ranking: signature features of a finding → calibrated probabilities over
the cause classes of classify.py.

The model (gradient boosting + sigmoid calibration) is trained on synthetic building-years
with known waste (ml/train_cause.py). It is loaded lazily from e360/models/cause_hgb.joblib;
if the file or scikit-learn is missing, `rank` returns None and the rule classifier stays.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

MODEL_PATH = Path(__file__).resolve().parent / "models" / "cause_hgb.joblib"

PARTS = ["gecə", "səhər tezdən", "iş saatları", "axşam", "bütün gün", "qeyri-iş günü"]
KINDS = ["run", "spike", "nonwork_uplift", "shoulder_hours", "allday"]

LABELS_AZ = {
    "NONWORK_SETBACK": "Qeyri-iş günləri setback rejimi işləmir",
    "HOLIDAY_NOT_SETBACK": "Bayram günü sistemlər iş rejimində qalıb",
    "NIGHT_COOLING_ON": "Gecə soyutma açıq qalıb",
    "NIGHT_HEATING_ON": "Gecə isitmə/qızdırıcılar açıq qalıb",
    "NIGHT_LEFT_ON": "Gecə ventilyasiya/işıqlandırma açıq qalıb",
    "EARLY_START": "HVAC səhər çox tez işə düşür",
    "EVENING_OVERRUN": "Axşam HVAC/işıq gec söndürülür",
    "ALLDAY_ON": "Avadanlıq 24 saat fasiləsiz işləyib",
    "CHILLER_DEGRADATION": "Çillerin səmərəliliyi tədricən düşür",
    "CHILLER_FAULT": "Çiller idarəsi/setpoint xətası",
    "CHANGEOVER_OVERLAP": "Keçid mövsümündə isitmə və soyutma toqquşur",
    "PLUG_HEATERS": "Fərdi elektrik qızdırıcıları",
    "HEATING_OVERRUN": "İsitmə sistemində artıq iş",
    "ONE_OFF": "Birdəfəlik artım",
    "SPIKE": "Qısa müddətli pik",
    "BASELOAD_CREEP": "Baza yükü tədricən artır",
}

_model = None
_tried = False


def single_thread():
    """OpenMP in scikit-learn's boosting is ~30× slower than one thread on these tiny inputs
    (thread start-up and oversubscription), so predictions run single-threaded."""
    try:
        from threadpoolctl import threadpool_limits

        return threadpool_limits(1)
    except ImportError:  # pragma: no cover
        import contextlib

        return contextlib.nullcontext()


def features(df: pd.DataFrame, expected: np.ndarray, f) -> dict:
    """Signature of a finding; uses only what analyze() has (meter, temperature, calendar)."""
    idx = np.asarray(f.hours, int)
    ex = np.asarray(f.excess_by_hour, float)
    order = np.argsort(idx)
    idx, ex = idx[order], ex[order]
    h = df["h"].to_numpy()[idx]
    t = df["temp"].to_numpy(float)[idx]
    work = df["work"].to_numpy()[idx]
    exp = np.maximum(np.asarray(expected, float)[idx], 1e-6)
    date = df["date"].to_numpy()[idx]
    n = max(len(idx), 1)
    span = (f.end - f.start).days + 1
    tot = float(ex.sum())
    pos = np.clip(ex, 0, None)
    out = {f"part_{i}": float(f.part == p) for i, p in enumerate(PARTS)}
    out.update({f"kind_{i}": float(f.kind == k) for i, k in enumerate(KINDS)})
    out.update(
        span_days=float(span), log_span=float(np.log1p(span)), n_hours=float(n), log_hours=float(np.log1p(n)),
        hours_per_day=float(n / max(len(np.unique(date)), 1)), log_kwh=float(np.log1p(max(tot, 0))),
        kwh_per_h=float(tot / n), share=float(tot / exp.sum()), log_z=float(np.log1p(max(f.z, 0))),
        t_mean=float(t.mean()), t_min=float(t.min()), t_max=float(t.max()), t_std=float(t.std()),
        cdd=float(np.clip(t - 18, 0, None).mean()), hdd=float(np.clip(16 - t, 0, None).mean()),
        work_share=float(work.mean()), nonwork_excess_share=float(pos[~work].sum() / max(pos.sum(), 1e-9)),
    )
    # does the excess follow the weather? (cooling: + , heating: −)
    rel = ex / exp
    if len(idx) >= 6 and t.std() > 0.3 and rel.std() > 0:
        out["corr_ex_temp"] = float(np.corrcoef(rel, t)[0, 1])
        out["slope_ex_temp"] = float(np.polyfit(t, rel, 1)[0])
    else:
        out["corr_ex_temp"] = 0.0
        out["slope_ex_temp"] = 0.0
    # ramp of the daily excess
    daily = pd.Series(ex).groupby(date).sum()
    dt = pd.Series(t).groupby(date).mean()
    out["n_days"] = float(len(daily))
    if len(daily) >= 4:
        x = (pd.DatetimeIndex(daily.index) - pd.Timestamp(daily.index[0])).days.to_numpy(float)
        b, a = np.polyfit(x, daily.to_numpy(float), 1)
        m = max(abs(daily.mean()), 1e-9)
        out["ramp_slope"] = float(b * max(x[-1], 1) / m)
        fit = a + b * x
        ss = ((daily - daily.mean()) ** 2).sum()
        out["ramp_r2"] = float(1 - ((daily - fit) ** 2).sum() / ss) if ss > 0 else 0.0
        half = len(daily) // 2
        out["late_early_ratio"] = float(np.clip(daily.iloc[half:].mean() / max(daily.iloc[:half].mean(), 1e-9), -5, 10))
        out["daily_cv"] = float(daily.std() / m)
        out["temp_trend"] = float(np.polyfit(x, dt.to_numpy(float), 1)[0] * max(x[-1], 1))
    else:
        out.update(ramp_slope=0.0, ramp_r2=0.0, late_early_ratio=1.0, daily_cv=0.0, temp_trend=0.0)
    # hour-of-day shape of the excess (mean per hour, normalised)
    prof = pd.Series(pos).groupby(h).mean().reindex(range(24)).fillna(0.0).to_numpy()
    s = prof.sum()
    prof = prof / s if s > 0 else prof
    for k in range(24):
        out[f"hp_{k:02d}"] = float(prof[k])
    work_prof = prof[8:18]
    out["onset_8_vs_9_17"] = float(prof[8] / max(prof[9:18].mean(), 1e-9)) if prof[9:18].sum() > 0 else 0.0
    out["night_share"] = float(prof[[23, 0, 1, 2, 3, 4]].sum())
    out["work_share_h"] = float(work_prof.sum())
    out["hours_active"] = float((prof > 0.25 * prof.max()).sum()) if prof.max() > 0 else 0.0
    out["first_active_h"] = float(np.argmax(prof > 0.25 * prof.max())) if prof.max() > 0 else -1.0
    return out


def _load():
    global _model, _tried
    if not _tried:
        _tried = True
        try:
            import joblib

            if MODEL_PATH.exists():
                _model = joblib.load(MODEL_PATH)
        except Exception:  # sklearn/joblib missing or incompatible pickle → rules only
            _model = None
    return _model


def rank(df: pd.DataFrame, expected: np.ndarray, f, top: int = 3) -> list[dict] | None:
    """Top causes with calibrated probabilities, or None when no model is available."""
    m = _load()
    if m is None:
        return None
    feats = features(df, expected, f)
    X = np.array([[feats.get(c, 0.0) for c in m["columns"]]], float)
    X = np.nan_to_num(X, nan=0.0, posinf=0.0, neginf=0.0)
    with single_thread():
        p = m["model"].predict_proba(X)[0]
    classes = [str(c) for c in m["model"].classes_]
    best = np.argsort(-p)[:top]
    return [{"code": classes[i], "label_az": LABELS_AZ.get(classes[i], classes[i]), "p": round(float(p[i]), 3)} for i in best]
