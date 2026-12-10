"""Learned row filter and kWh calibration, trained on the injection bench (synthetic years with known answers).

    python -m ml.rowfilter --bench ml/data/bench_rf_full_best.pkl            # experiment: CV on train, score test
    python -m ml.rowfilter --bench ml/data/bench_rf_full_best.pkl --save     # also write e360/models/rowfilter.joblib

A row is "real" when the jury rules (ml/bench.score) use it for a true anomaly, "false" otherwise. A gradient-boosted
classifier on the engine's own row features (e360/causes.features) gives P(real); rows below a threshold chosen by
5-fold cross-validation on the train years (never on the held-out test years) are dropped. The same features feed a
regressor of log(true kWh / row kWh) for rows that are the only match of their anomaly; it is used only if it raises
the share of rows within ±30 % on the train folds.
"""
from __future__ import annotations

import argparse
import pickle
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.model_selection import GroupKFold

from . import bench

OUT = Path(__file__).resolve().parents[1] / "e360" / "models" / "rowfilter.joblib"


def table(recs):
    keys = sorted(recs[0]["rows"][0]["features"].keys())
    X, y, g, ratio = [], [], [], []
    for r in recs:
        used = {i for t in r["res"] for i in t["rows"]}
        sole = {t["rows"][0]: t["kwh_true"] for t in r["res"] if len(t["rows"]) == 1}
        for i, row in enumerate(r["rows"]):
            f = row["features"]
            X.append([float(f.get(k, np.nan)) for k in keys])
            y.append(i in used)
            g.append(r["seed"])
            ratio.append(np.log(sole[i] / row["kwh"]) if i in sole and row["kwh"] > 0 and sole[i] > 0 else np.nan)
    return keys, np.array(X), np.array(y), np.array(g), np.array(ratio)


def apply(recs, keep_p, tau, kwh_mult=None):
    """Re-score every year after dropping rows with P(real) < tau (and scaling kWh)."""
    out, k = [], 0
    for r in recs:
        rows = []
        for i, row in enumerate(r["rows"]):
            p = keep_p[k]
            m = kwh_mult[k] if kwh_mult is not None else 1.0
            k += 1
            if p >= tau:
                rows.append({**row, "kwh": row["kwh"] * m})
        res, fr = bench.score(rows, r["truths"])
        out.append({**r, "rows": rows, "res": res, "false_rows": fr})
    return out


def clf():
    return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, l2_regularization=1.0,
                                          random_state=0)


def reg():
    return HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, l2_regularization=1.0,
                                         loss="absolute_error", random_state=0)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", required=True)
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--tau", type=float, help="override the CV-chosen threshold (e.g. a lighter filter)")
    ap.add_argument("--cal", type=int, help="override the CV choice on the kWh calibration (0/1)")
    a = ap.parse_args(argv)
    recs = pickle.load(open(a.bench, "rb"))
    recs.sort(key=lambda r: r["seed"])
    tr = [r for r in recs if not r["test"]]
    te = [r for r in recs if r["test"]]
    keys, Xtr, ytr, gtr, rtr = table(tr)
    _, Xte, yte, gte, rte = table(te)
    print(f"rows: train {len(ytr)} ({ytr.mean():.2f} real), test {len(yte)} ({yte.mean():.2f} real)")

    # out-of-fold P(real) and kWh ratio on train, to choose tau and decide on the calibration without leakage
    p_oof = np.zeros(len(ytr))
    k_oof = np.zeros(len(ytr))
    for fi, (i, j) in enumerate(GroupKFold(5).split(Xtr, ytr, gtr)):
        p_oof[j] = clf().fit(Xtr[i], ytr[i]).predict_proba(Xtr[j])[:, 1]
        ok = np.isfinite(rtr[i])
        k_oof[j] = reg().fit(Xtr[i][ok], rtr[i][ok]).predict(Xtr[j])
    base_tr = bench.metrics(tr)
    print("train base     ", {k: round(v, 3) for k, v in base_tr.items() if isinstance(v, float)})
    best = (base_tr["jury"], 0.0, False)
    for cal in (False, True):
        mult = np.exp(k_oof) if cal else None
        for tau in (0.0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3):
            m = bench.metrics(apply(tr, p_oof, tau, mult))
            print(f"train cv tau={tau:.2f} cal={int(cal)}  recall={m['recall']:.3f} kwh30={m['kwh30']:.3f} "
                  f"false={m['false_rows_per_year']:.2f} jury={m['jury']:.3f}")
            if m["jury"] > best[0] + 1e-9:
                best = (m["jury"], tau, cal)
    _, tau, cal = best
    print(f"chosen on train CV: tau={tau} calibration={cal}")
    if a.tau is not None:
        tau = a.tau
    if a.cal is not None:
        cal = bool(a.cal)
    print(f"used: tau={tau} calibration={cal}")

    C = clf().fit(Xtr, ytr)
    ok = np.isfinite(rtr)
    R = reg().fit(Xtr[ok], rtr[ok])
    p_te = C.predict_proba(Xte)[:, 1]
    mult = np.exp(R.predict(Xte)) if cal else None
    print("TEST base      ", {k: round(v, 3) for k, v in bench.metrics(te).items() if isinstance(v, float)})
    print("TEST filtered  ", {k: round(v, 3) for k, v in bench.metrics(apply(te, p_te, tau, mult)).items() if isinstance(v, float)})
    if a.save:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(dict(clf=C, reg=R if cal else None, keys=keys, tau=tau), OUT)
        print("saved", OUT)


if __name__ == "__main__":
    main()
