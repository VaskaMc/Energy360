"""Train the cause ranker on the bench's matched findings (train split only).

    python -m ml.train_cause --bench current      # reads ml/data/bench_current.pkl

Each detected row matched to a true anomaly is one sample: features from e360/causes.py,
label = the truth's cause class. Gradient boosting (HistGradientBoostingClassifier) with
sigmoid calibration (3-fold CalibratedClassifierCV). Saves e360/models/cause_hgb.joblib and
prints top-1/top-3 on the held-out test split next to the rule classifier.
"""
from __future__ import annotations

import argparse
import json
import pickle

import joblib
import numpy as np
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier

from . import synth
from e360 import causes


def samples(recs, test: bool):
    X, y = [], []
    for r in recs:
        if r["test"] != test:
            continue
        for x in r["res"]:
            for i in x["rows"]:
                X.append(r["rows"][i]["features"])
                y.append(x["cls"])
    return X, y


def evaluate(model, columns, recs):
    """Same protocol as bench.cause_accuracy: per found truth, its largest matched row."""
    n = t1 = t3 = r1 = 0
    classes = list(model.classes_)
    for r in recs:
        if not r["test"]:
            continue
        for x in r["res"]:
            if not x["found"]:
                continue
            row = max((r["rows"][i] for i in x["rows"]), key=lambda q: q["kwh"])
            v = np.nan_to_num(np.array([[row["features"].get(c, 0.0) for c in columns]], float))
            p = model.predict_proba(v)[0]
            top = [classes[k] for k in np.argsort(-p)[:3]]
            n += 1
            t1 += top[0] == x["cls"]
            t3 += x["cls"] in top
            r1 += row["rule_cls"] == x["cls"]
    return dict(n=n, rules_top1=r1 / n, model_top1=t1 / n, model_top3=t3 / n)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--bench", default="current")
    a = ap.parse_args(argv)
    recs = pickle.loads((synth.CACHE / f"bench_{a.bench}.pkl").read_bytes())
    Xtr, ytr = samples(recs, test=False)
    columns = sorted({k for d in Xtr for k in d})
    M = np.nan_to_num(np.array([[d.get(c, 0.0) for c in columns] for d in Xtr], float))
    y = np.array(ytr)
    print(f"train samples {len(y)}, classes {len(set(ytr))}, features {len(columns)}")
    base = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.08, max_leaf_nodes=15, min_samples_leaf=10,
                                          l2_regularization=1.0, random_state=0)
    model = CalibratedClassifierCV(base, method="sigmoid", cv=3)
    model.fit(M, y)
    ev = evaluate(model, columns, recs)
    print(json.dumps(ev, indent=1))
    causes.MODEL_PATH.parent.mkdir(exist_ok=True)
    joblib.dump(dict(model=model, columns=columns, sklearn=sklearn.__version__, trained_on=f"bench_{a.bench} train split",
                     n_samples=int(len(y)), test_eval=ev), causes.MODEL_PATH, compress=3)
    print("saved", causes.MODEL_PATH, f"{causes.MODEL_PATH.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
