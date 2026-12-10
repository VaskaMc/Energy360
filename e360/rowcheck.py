"""Learned last check of each row (trained by ml/rowfilter.py on synthetic years with known answers).

P(real) from a gradient-boosted classifier on the row's own features (e360/causes.features): a row the model is
near-certain is not a real waste period (P < tau, 0.01) is dropped. The kWh is multiplied by a learned correction
(the baseline partly absorbs long or growing problems, so their measured excess runs low).

Held-out test years: false rows 3.29 → 1.26 per year, rows within ±30 % kWh 64 % → 68 %, problems found unchanged
(0.788); 4 of 812 real rows dropped. Off when the model file is missing or detect.DEFAULTS["row_check"] is 0.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from . import causes

PATH = Path(__file__).resolve().parent / "models" / "rowfilter.joblib"
_MODEL: dict | None = None


def _model():
    global _MODEL
    if _MODEL is None:
        try:
            import joblib

            _MODEL = joblib.load(PATH)
        except Exception:  # missing file or incompatible library: the engine runs without this check
            _MODEL = {}
    return _MODEL or None


def check(df, pred, out: list, p: dict) -> list:
    m = _model() if p.get("row_check") else None
    if not m or not out:
        return out
    X = np.array([[float(causes.features(df, pred, f).get(k, np.nan)) for k in m["keys"]] for f in out])
    prob = m["clf"].predict_proba(X)[:, 1]
    mult = np.exp(m["reg"].predict(X)) if m.get("reg") is not None else np.ones(len(out))
    kept = []
    for f, pr, k in zip(out, prob, mult):
        f.detail["p_real"] = round(float(pr), 3)
        if pr < m["tau"]:
            continue
        k = float(np.clip(k, 0.5, 2.0)) if p.get("row_cal", 1.0) else 1.0  # a correction, not a new number
        f.detail["kwh_measured"] = round(float(f.kwh), 1)
        f.detail["kwh_factor"] = round(k, 3)
        if abs(k - 1.0) >= 0.02 and getattr(f, "evidence", ""):  # the table's kWh must follow from the evidence
            f.evidence += (f"; cədvəldəki kVt·saat = ölçülən {f.kwh:,.0f} × {k:.2f}".replace(",", " ").replace(".", ",")
                           + " (sintetik illərdə öyrənilmiş kVt·saat düzəlişi)")
        f.kwh = float(f.kwh) * k
        f.excess_by_hour = np.asarray(f.excess_by_hour, float) * k
        kept.append(f)
    return kept
