"""Short events: a second detector for spikes (1–3 h), early starts and evening overruns.

The main engine judges every hour against a whole-year model, whose spread is wide; a 2-hour spike of +60 %
rarely reaches its z ≥ 6. Here each hour is judged against the SAME hour on nearby days of the same kind
(working / non-working), whose spread is much tighter, and only hours the engine has not already explained count.

    python -m ml.short_events --n 100            # held-out synthetic years, jury score with and without
    python -m ml.short_events --org               # what it would add on the organisers' dataset 1

Nothing here changes analyze(); it measures whether adding these rows helps under the jury rules.
"""
from __future__ import annotations

import argparse
import os
import time
from multiprocessing import Pool

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np
import pandas as pd

from e360 import ingest  # noqa: F401

from e360.short import NONWORK, P, SHOULDER, detect, detect_shoulder, local_reference  # noqa: F401


# ---------------------------------------------------------------- bench


def _year(args):
    seed, p, mode = args
    from ml import bench, engine, synth
    from e360 import run as e_run

    src = synth.source()
    raw, staff, truths, info, _E = synth.make_year(seed, src)
    z = np.load(bench.YEARS / f"{seed}.npz")
    df, pred, sigma, found = engine.run(raw, staff, None, z["pred"], z["sigma"], True)
    taken = np.zeros(len(df), bool)
    for f in found:
        taken[f.hours] = True
    base_rows = [dict(start=str(f.start.date()), end=str(f.end.date()), part=f.part, kwh=float(f.kwh)) for f in found]
    extra = (detect(df, taken, p) if mode in (None, "both", "spike") else []) + \
        (detect_shoulder(df, pred, sigma, taken, p) if mode in ("both", "shoulder") else [])
    extra.sort(key=lambda r: -r["kwh"])
    room = max(0, 25 - len(base_rows))
    rows = base_rows + [{k: r[k] for k in ("start", "end", "part", "kwh")} for r in extra[:room]]
    res0, fr0 = bench.score(base_rows, info["truths"])
    res1, fr1 = bench.score(rows, info["truths"])
    return dict(seed=seed, truths=info["truths"], res0=res0, fr0=fr0, res1=res1, fr1=fr1, n_extra=len(extra[:room]),
                extra=[(r["start"], r["part"], round(r["kwh"]), r.get("n_hours", r.get("n_days")), round(r["z"], 1)) for r in extra[:room]])


def summary(recs, key_res, key_fr):
    n = sum(len(r["truths"]) for r in recs)
    found = sum(x["found"] for r in recs for x in r[key_res])
    ok = sum(x["kwh_ok"] for r in recs for x in r[key_res])
    fr = sum(r[key_fr] for r in recs)
    by = {}
    for r in recs:
        for x in r[key_res]:
            by.setdefault(x["type"], []).append(x["found"])
    return dict(recall=found / n, kwh30=ok / n, false_per_year=fr / len(recs),
                objective=(found + 0.5 * ok - 0.25 * fr) / len(recs),
                types={k: round(float(np.mean(v)), 2) for k, v in by.items() if k in ("spike", "early_start", "evening_overrun", "single_day")})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--procs", type=int, default=2)
    ap.add_argument("--z", type=float, default=P["z"])
    ap.add_argument("--rel", type=float, default=P["min_rel"])
    ap.add_argument("--org", action="store_true")
    ap.add_argument("--mode", default="spike", choices=["spike", "shoulder", "both"])
    ap.add_argument("--set", default="", help="extra params, e.g. sh_unit=2,sh_run=8")
    a = ap.parse_args()
    p = dict(z=a.z, min_rel=a.rel)
    for kv in filter(None, a.set.split(",")):
        k, v = kv.split("=")
        p[k] = float(v)
    if a.org:
        org(p)
        return
    seeds = [s for s in range(0, 1500, 5)][: a.n]
    t0 = time.time()
    with Pool(a.procs) as pool:
        recs = pool.map(_year, [(s, p, a.mode) for s in seeds])
    s0, s1 = summary(recs, "res0", "fr0"), summary(recs, "res1", "fr1")
    print(f"{len(recs)} held-out years, {time.time() - t0:.0f} s, mode {a.mode}, params {p}")
    for k in ("recall", "kwh30", "false_per_year", "objective"):
        print(f"  {k:15s} engine {s0[k]:.3f}  +short {s1[k]:.3f}")
    print("  by type (engine → +short):", {k: (s0['types'][k], s1['types'].get(k)) for k in s0["types"]})
    print("  extra rows / year:", np.mean([r["n_extra"] for r in recs]).round(2))


def org(p):
    from pathlib import Path
    from e360 import run as e_run
    from backend.analysis import analyze  # noqa: F401  (same path as the app)
    from ml import engine

    data = Path(os.environ.get("E360_DATA_DIR", Path.home() / "dev/fullstack-projects/socar-energy-hackathon/data"))
    ds = ingest.load(data / "Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx")
    df, _ = e_run.regularize(ds)
    pred, sigma = engine.baseline(df)
    found = e_run.findings(df, pred, sigma, None, None, None, True)
    taken = np.zeros(len(df), bool)
    for f in found:
        taken[f.hours] = True
    for f in found:
        print(f"  engine: {f.start.date()} – {f.end.date()} {f.part:14s} {f.kwh:8.0f} kWh  {f.kind}")
    extra = detect(df, taken, p)
    print(f"engine rows {len(found)}, short-event rows {len(extra)}")
    for r in sorted(extra, key=lambda r: -r["kwh"])[:20]:
        print(f"  {r['start']} {r['first_hour']:02d}:00 +{r['n_hours']}h  {r['part']:14s} {r['kwh']:7.0f} kWh  z={r['z']:.1f}")
    sh = detect_shoulder(df, pred, sigma, taken, p)
    print(f"shoulder rows {len(sh)}")
    for r in sorted(sh, key=lambda r: -r["kwh"]):
        print(f"  {r['start']} – {r['end']}  {r['part']:14s} {r['kwh']:7.0f} kWh  {r['n_days']} days  z={r['z']:.1f}")


if __name__ == "__main__":
    main()
