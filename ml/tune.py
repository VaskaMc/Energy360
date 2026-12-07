"""Random search over detect.DEFAULTS on the TRAIN split (cached baselines, so only the
findings step reruns). Objective = jury score per year: found + 0.5·kWh-within-30 % − 0.25·false rows.

    python -m ml.tune --trials 80 --sub 500
    → ml/data/tune.json (all trials) and ml/data/best_params.json (best on the full train split)

The test split is evaluated separately by `python -m ml.bench --params ml/data/best_params.json`.
"""
from __future__ import annotations

import argparse
import json
import time

import numpy as np

from . import bench, synth
from e360 import detect

SPACE = {
    "z_unit": (2.5, 3.5),
    "z_bridge": (1.0, 2.0),
    "z_run": (4.0, 7.0),
    "z_single": (4.0, 6.0),
    "min_kwh": (10.0, 60.0),
    "spike_z": (5.0, 8.0),
    "allday_overlap": (0.4, 0.8),
    "allday_min_parts": [3, 4],
    "extend_z": (1.5, 3.0),
    "nw_min_kwh_h": (1.0, 4.0),
    "nw_min_months": [1, 2, 3],
    "sh_min_kwh_h": (2.0, 6.0),
    "clean_k": (2.5, 4.0),
    "floor_rel": (1e-4, 5e-4),
    "net_chronic_min": (100.0, 600.0),
}


def sample(rng, around: dict | None = None, width: float = 1.0) -> dict:
    p = {}
    for k, v in SPACE.items():
        if isinstance(v, list):
            p[k] = int(rng.choice(v)) if around is None or rng.random() < 0.3 * width else around[k]
        else:
            lo, hi = v
            if around is None:
                p[k] = float(rng.uniform(lo, hi))
            else:
                p[k] = float(np.clip(around[k] + rng.normal(0, 0.15 * width * (hi - lo)), lo, hi))
    return p


def evaluate(params, seeds):
    recs = bench.run_many(seeds, params, use_model=False, feats=False)
    return bench.metrics(recs)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=80)
    ap.add_argument("--sub", type=int, default=500, help="train years per trial")
    ap.add_argument("--n", type=int, default=1500)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args(argv)
    rng = np.random.default_rng(a.seed)
    train = [s for s in range(a.n) if not bench.is_test(s)]
    sub = sorted(rng.choice(train, size=min(a.sub, len(train)), replace=False).tolist())
    trials = []
    t0 = time.time()
    cur = dict(detect.DEFAULTS)
    m = evaluate(cur, sub)
    trials.append(dict(params=cur, **m))
    best = trials[0]
    print(f"defaults: {m}", flush=True)
    for k in range(a.trials):
        # first half explores, second half refines around the best so far
        p = sample(rng) if k < a.trials // 2 else sample(rng, best["params"], width=1.0 - k / a.trials + 0.2)
        m = evaluate(p, sub)
        trials.append(dict(params=p, **m))
        if m["jury"] > best["jury"]:
            best = trials[-1]
        print(f"[{k:3d} {time.time() - t0:5.0f}s] jury={m['jury']:.3f} recall={m['recall']:.3f} kwh30={m['kwh30']:.3f} "
              f"fr={m['false_rows_per_year']:.2f}  best={best['jury']:.3f}", flush=True)
    (synth.CACHE / "tune.json").write_text(json.dumps(trials, indent=1))
    # confirm the top 5 on the full train split
    top = sorted(trials, key=lambda t: -t["jury"])[:5]
    full = []
    for t in top:
        m = evaluate(t["params"], train)
        full.append(dict(params=t["params"], **m))
        print("full train:", {k: round(v, 3) for k, v in m.items() if isinstance(v, float)}, flush=True)
    m0 = evaluate(dict(detect.DEFAULTS), train)
    print("defaults full train:", {k: round(v, 3) for k, v in m0.items() if isinstance(v, float)})
    best = max(full, key=lambda t: t["jury"])
    (synth.CACHE / "best_params.json").write_text(json.dumps(best["params"], indent=1))
    (synth.CACHE / "tune_full.json").write_text(json.dumps(dict(defaults=m0, top=full), indent=1))
    print("best params:", json.dumps(best["params"]))


if __name__ == "__main__":
    main()
