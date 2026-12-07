"""Random search over detect.DEFAULTS on the TRAIN split (cached baselines, so only the
findings step reruns). Objective = jury score per year: found + 0.5·kWh-within-30 % − 0.25·false rows.
With --constrained, trials that lose recall or kWh-within-30 % vs the defaults rank last.

    python -m ml.tune --trials 60 --sub 400
    python -m ml.tune --trials 40 --sub 400 --constrained --start ml/data/start.json --tag _c
    → ml/data/tune.json (all trials) and ml/data/best_params.json (best on the full train split)

The test split is evaluated separately by `python -m ml.bench --params ml/data/best_params.json`.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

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


def objective(m: dict, ref: dict | None) -> float:
    """Jury score; with a reference (the defaults) a trial that loses recall or kWh-within-30 %
    is ranked below every trial that does not (the adoption rule)."""
    if ref is not None and (m["recall"] < ref["recall"] or m["kwh30"] < ref["kwh30"]):
        return m["jury"] - 10.0
    return m["jury"]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=80)
    ap.add_argument("--sub", type=int, default=500, help="train years per trial")
    ap.add_argument("--n", type=int, default=1500)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--constrained", action="store_true", help="never trade recall or kWh-within-30 %% for fewer rows")
    ap.add_argument("--start", help="JSON params to refine around (skips the exploration half)")
    ap.add_argument("--tag", default="")
    a = ap.parse_args(argv)
    rng = np.random.default_rng(a.seed)
    train = [s for s in range(a.n) if not bench.is_test(s)]
    sub = sorted(rng.choice(train, size=min(a.sub, len(train)), replace=False).tolist())
    trials = []
    t0 = time.time()
    cur = dict(detect.DEFAULTS)
    m = evaluate(cur, sub)
    ref = m if a.constrained else None
    trials.append(dict(params=cur, obj=objective(m, ref), **m))
    best = trials[0]
    print(f"defaults: {m}", flush=True)
    explore = 0 if a.start else a.trials // 2
    if a.start:
        p = {**cur, **json.loads(Path(a.start).read_text())}
        m = evaluate(p, sub)
        trials.append(dict(params=p, obj=objective(m, ref), **m))
        best = max(trials, key=lambda t: t["obj"])
    for k in range(a.trials):
        # explore first, then refine around the best so far
        p = sample(rng) if k < explore else sample(rng, best["params"], width=1.0 - k / a.trials + 0.2)
        m = evaluate(p, sub)
        trials.append(dict(params=p, obj=objective(m, ref), **m))
        if trials[-1]["obj"] > best["obj"]:
            best = trials[-1]
        print(f"[{k:3d} {time.time() - t0:5.0f}s] jury={m['jury']:.3f} recall={m['recall']:.3f} kwh30={m['kwh30']:.3f} "
              f"fr={m['false_rows_per_year']:.2f}  best={best['obj']:.3f}", flush=True)
    (synth.CACHE / f"tune{a.tag}.json").write_text(json.dumps(trials, indent=1))
    # confirm the top 5 on the full train split
    top = sorted(trials, key=lambda t: -t["obj"])[:5]
    full = []
    for t in top:
        m = evaluate(t["params"], train)
        full.append(dict(params=t["params"], **m))
        print("full train:", {k: round(v, 3) for k, v in m.items() if isinstance(v, float)}, flush=True)
    m0 = evaluate(dict(detect.DEFAULTS), train)
    print("defaults full train:", {k: round(v, 3) for k, v in m0.items() if isinstance(v, float)})
    best = max(full, key=lambda t: objective(t, m0 if a.constrained else None))
    (synth.CACHE / f"best_params{a.tag}.json").write_text(json.dumps(best["params"], indent=1))
    (synth.CACHE / f"tune_full{a.tag}.json").write_text(json.dumps(dict(defaults=m0, top=full), indent=1))
    print("best params:", json.dumps(best["params"]))


if __name__ == "__main__":
    main()
