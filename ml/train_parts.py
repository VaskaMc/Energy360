"""Train the day-part calibrator (e360/parts.py) on the synthetic train split.

    python -m ml.train_parts                    # synthetic train years only
    python -m ml.train_parts --bdg2 v1          # plus the BDG2 train buildings' planted years

Samples: every run the engine finds (calibration off) that overlaps a planted anomaly in time
with length ≤ 2× (the jury's period rules, part of day ignored). Label = that anomaly's part
of day. Features = e360.parts.profile over the run's period. Rows that match nothing are not
used: their part is not defined. Saves e360/models/part_hgb.joblib and prints row-level
accuracy on the held-out split next to the detector's own label.
"""
from __future__ import annotations

import argparse
import json
import pickle
from multiprocessing import Pool

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier

from . import bench, bdg2, engine, synth
from e360 import parts
from e360 import run as e_run

OFF = {"part_cal": 0.0}
_SRC = None


def _init():
    global _SRC
    _SRC = synth.source()


def _match(row: dict, truths: list[dict]):
    for tr in truths:
        res, _ = bench.score([dict(row, part=tr["part"])], [tr])
        if res[0]["found"]:
            return tr
    return None


def _samples(df, pred, sigma, found, truths, tag):
    r = np.nan_to_num(df["kwh"].to_numpy(float) - pred)
    var = np.maximum(sigma, 0.5) ** 2
    out = []
    for f in found:
        if f.kind not in parts.KINDS:
            continue
        row = dict(start=str(f.start.date()), end=str(f.end.date()), part=f.part, kwh=float(f.kwh))
        tr = _match(row, truths)
        if tr is None:
            continue
        out.append(dict(tag=tag, label=tr["part"], cur=f.part,
                        **parts.profile(df, r, var, f.start, f.end, f.part, f.kind)))
    return out


def synth_year(seed: int) -> list[dict]:
    raw, staff, truths, info, _ = synth.make_year(seed, _SRC)
    z = np.load(bench.YEARS / f"{seed}.npz")
    df, pred, sigma, found = engine.run(raw, staff, OFF, z["pred"], z["sigma"], False)
    return [dict(s, test=bench.is_test(seed), src="synth") for s in _samples(df, pred, sigma, found, info["truths"], seed)]


def bdg2_year(rec_b) -> list[dict]:
    """Re-plant the same anomalies as the bdg2 bench (same seeds) and collect uncalibrated runs."""
    b, k = rec_b
    df, pred, sigma, _ = bdg2._engine(b["raw"], OFF, False, f"{b['building']}_clean")
    E = np.maximum(np.asarray(pred, float), 0.05 * float(df["kwh"].mean()))
    out = []
    for j in range(k):
        rng = np.random.default_rng([bdg2.zlib.crc32(b["building"].encode()), j])
        y, truths = bdg2.plant(df, E, rng)
        if not truths:
            continue
        raw2 = df[["ts", "date", "h", "dow", "doy", "part", "work", "kwh", "temp", "occ"]].copy()
        raw2["kwh"] = y
        d2, p2, s2, f2 = bdg2._engine(raw2, OFF, False, f"{b['building']}_{j}")
        out += [dict(s, test=b["test"], src="bdg2") for s in _samples(d2, p2, s2, f2, truths, b["building"])]
    return out


def fit(t: pd.DataFrame, cols: list[str]):
    base = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.06, max_leaf_nodes=15, min_samples_leaf=20,
                                          l2_regularization=1.0, random_state=0)
    model = CalibratedClassifierCV(base, method="sigmoid", cv=3)
    model.fit(np.nan_to_num(t[cols].to_numpy(float)), t["label"].to_numpy())
    return model


def evaluate(model, cols, t: pd.DataFrame, min_p: float) -> dict:
    if not len(t):
        return {}
    P = model.predict_proba(np.nan_to_num(t[cols].to_numpy(float)))
    cl = np.array(model.classes_)
    top = cl[P.argmax(1)]
    use = np.where(P.max(1) >= min_p, top, t["cur"].to_numpy())
    return dict(n=int(len(t)), detector=float((t["cur"] == t["label"]).mean()), model=float((top == t["label"]).mean()),
                calibrated=float((use == t["label"]).mean()), relabelled=float((use != t["cur"]).mean()))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1500)
    ap.add_argument("--procs", type=int, default=10)
    ap.add_argument("--bdg2", action="store_true", help="also train on the BDG2 train buildings (same planted years as ml.bdg2)")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--min-p", type=float, default=0.6)
    a = ap.parse_args(argv)
    with Pool(a.procs, initializer=_init) as pool:
        rows = [x for g in pool.imap_unordered(synth_year, range(a.n), chunksize=8) for x in g]
        if a.bdg2:
            bs = bdg2.select(10**6, 25)
            rows += [x for g in pool.imap_unordered(bdg2_year, [(b, a.k) for b in bs], chunksize=1) for x in g]
    t = pd.DataFrame(rows)
    (synth.CACHE / "parts_samples.pkl").write_bytes(pickle.dumps(t))
    cols = [c for c in t.columns if c not in ("tag", "label", "cur", "test", "src")]
    train = t[~t["test"] & ((t["src"] == "synth") | bool(a.bdg2))]
    print(f"train samples {len(train)} ({train['src'].value_counts().to_dict()}), features {len(cols)}")
    print(pd.crosstab(train["label"], train["cur"]))
    model = fit(train, cols)
    ev = {f"{src}_test": evaluate(model, cols, t[t["test"] & (t["src"] == src)], a.min_p) for src in t["src"].unique()}
    print(json.dumps(ev, indent=1))
    parts.MODEL_PATH.parent.mkdir(exist_ok=True)
    joblib.dump(dict(model=model, columns=cols, sklearn=sklearn.__version__, n_samples=int(len(train)),
                     trained_on="synthetic train split" + (" + BDG2 train buildings" if a.bdg2 else ""), test_eval=ev),
                parts.MODEL_PATH, compress=3)
    print("saved", parts.MODEL_PATH, f"{parts.MODEL_PATH.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
