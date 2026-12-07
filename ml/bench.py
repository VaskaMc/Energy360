"""Injection bench: the full e360 path on synthetic years, scored with the jury rules.

Jury rules (implemented in `score`): the table has ≤ 25 rows. A row matches a true anomaly
if its period overlaps the truth, its length is ≤ 2× the truth's length and its part of day
is exactly right. Rows that split one true anomaly are merged (kWh summed) before scoring.
kWh within ±30 % of the truth earns the bonus. Every row not used by a match is a false row.

    python -m ml.bench --n 1500 --tag current          # first run also caches the baselines
    python -m ml.bench --n 1500 --tag new --params ml/data/best_params.json

Years with seed % 5 == 0 are the held-out test split (never used for training or tuning).
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import time
from multiprocessing import Pool
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np
import pandas as pd

from . import engine, synth
from e360 import causes

YEARS = synth.CACHE / "years"
FALSE_ROW_COST = 0.25  # one false row costs a quarter of a found anomaly in the tuning objective
KWH_BONUS = 0.5


def is_test(seed: int) -> bool:
    return seed % 5 == 0


def score(rows: list[dict], truths: list[dict]) -> tuple[list[dict], int]:
    used: set[int] = set()
    res = []
    for tr in truths:
        ts, te = pd.Timestamp(tr["start"]), pd.Timestamp(tr["end"])
        L = (te - ts).days + 1
        cands = []
        for i, r in enumerate(rows):
            s, e = pd.Timestamp(r["start"]), pd.Timestamp(r["end"])
            if r["part"] == tr["part"] and s <= te and e >= ts and (e - s).days + 1 <= 2 * L:
                cands.append(i)
        # merge the pieces of a split anomaly; keep the merged span within 2× the truth
        cands.sort(key=lambda i: -rows[i]["kwh"])
        match, lo, hi = [], None, None
        for i in cands:
            s, e = pd.Timestamp(rows[i]["start"]), pd.Timestamp(rows[i]["end"])
            nlo, nhi = (s, e) if lo is None else (min(lo, s), max(hi, e))
            if (nhi - nlo).days + 1 <= 2 * L:
                match.append(i)
                lo, hi = nlo, nhi
        kwh = float(sum(rows[i]["kwh"] for i in match))
        used.update(match)
        res.append(dict(type=tr["type"], cls=tr["cls"], part=tr["part"], days=L, share=tr["share"],
                        kwh_true=tr["kwh"], kwh_found=kwh, found=bool(match),
                        kwh_ok=bool(match) and abs(kwh - tr["kwh"]) <= 0.3 * tr["kwh"], rows=match))
    return res, len(rows) - len(used)


_SRC = None


def _init():
    global _SRC
    _SRC = synth.source()


def year(seed: int, params: dict | None = None, use_model: bool = False, feats: bool = True,
         need_baseline: bool = True, select: bool = False) -> dict:
    src = _SRC or synth.source()
    raw, staff, truths, info, _E = synth.make_year(seed, src)
    path = YEARS / f"{seed}.npz"
    t0 = time.time()
    pred = sigma = None
    if path.exists():
        z = np.load(path)
        pred, sigma = z["pred"], z["sigma"]
    elif not need_baseline:
        return {}
    df, pred, sigma, found = engine.run(raw, staff, params, pred, sigma, use_model)
    if not path.exists():
        np.savez(path, pred=pred, sigma=sigma)
    chosen = "v2_huber"
    if select:  # task 5: per-file baseline selection, as analyze() would do it
        from e360 import baselines
        from e360 import run as e_run

        hp = YEARS / f"{seed}_hgb.npz"
        regime = e_run.regimes(df)
        if hp.exists():
            z = np.load(hp)
            hgb = (z["pred"], z["sigma"])
        else:
            hgb = baselines.hgb_oof(df, regime)
            np.savez(hp, pred=hgb[0], sigma=hgb[1])
        flagged = np.zeros(len(df), bool)
        for f in found:
            flagged[f.hours] = True
        chosen, p2, s2, _ = baselines.select(df, regime, (pred, sigma), flagged, hgb=hgb)
        if chosen != "v2_huber":
            df, pred, sigma, found = engine.run(raw, staff, params, p2, s2, use_model)
    rows = []
    for f in found:
        r = dict(start=str(f.start.date()), end=str(f.end.date()), part=f.part, kwh=float(f.kwh), kind=f.kind,
                 cls=f.cls, rule_cls=f.detail.get("rule_cls", f.cls), causes=f.causes)
        if feats:
            r["features"] = causes.features(df, pred, f)
        rows.append(r)
    res, false_rows = score(rows, info["truths"])
    return dict(seed=seed, test=is_test(seed), baseline=chosen, info={k: v for k, v in info.items() if k != "truths"},
                truths=info["truths"], rows=rows, res=res, false_rows=false_rows, secs=time.time() - t0)


def _year_star(a):
    return year(*a)


def run_many(seeds, params=None, use_model=False, feats=True, procs=10, select=False) -> list[dict]:
    YEARS.mkdir(parents=True, exist_ok=True)
    with Pool(procs, initializer=_init) as pool:
        args = [(s, params, use_model, feats, True, select) for s in seeds]
        return [r for r in pool.imap_unordered(_year_star, args, chunksize=4) if r]


def metrics(recs: list[dict]) -> dict:
    res = [x for r in recs for x in r["res"]]
    n = len(res)
    found = sum(x["found"] for x in res)
    ok = sum(x["kwh_ok"] for x in res)
    fr = sum(r["false_rows"] for r in recs)
    return dict(years=len(recs), anomalies=n, recall=found / max(n, 1), kwh30=ok / max(n, 1),
                kwh30_of_found=ok / max(found, 1), false_rows_per_year=fr / max(len(recs), 1),
                rows_per_year=sum(len(r["rows"]) for r in recs) / max(len(recs), 1),
                jury=(found + KWH_BONUS * ok - FALSE_ROW_COST * fr) / max(len(recs), 1))


def cause_accuracy(recs: list[dict]) -> dict:
    """Per found truth, the matched row with the largest kWh carries the cause.
    `label` scores the class the table shows (cause_class); `top1`/`top3` score the ranked list."""
    n = top1_rule = top1 = top3 = label = 0
    for r in recs:
        for x in r["res"]:
            if not x["found"]:
                continue
            row = max((r["rows"][i] for i in x["rows"]), key=lambda q: q["kwh"])
            n += 1
            top1_rule += row["rule_cls"] == x["cls"]
            label += row["cls"] == x["cls"]
            codes = [c["code"] for c in row["causes"]]
            top1 += codes[:1] == [x["cls"]]
            top3 += x["cls"] in codes[:3]
    return dict(n=n, rules_top1=top1_rule / max(n, 1), label=label / max(n, 1), top1=top1 / max(n, 1),
                top3=top3 / max(n, 1))


def by_type(recs: list[dict]) -> pd.DataFrame:
    t = pd.DataFrame([x for r in recs for x in r["res"]])
    g = t.groupby("type").agg(n=("found", "size"), recall=("found", "mean"), kwh30=("kwh_ok", "mean"),
                              share=("share", "median"))
    g["kwh_ratio_med"] = t[t.found].assign(q=lambda d: d.kwh_found / d.kwh_true).groupby("type")["q"].median()
    return g.round(2)


def report(recs: list[dict], title: str) -> dict:
    tr = [r for r in recs if not r["test"]]
    te = [r for r in recs if r["test"]]
    out = {"train": metrics(tr), "test": metrics(te), "cause_test": cause_accuracy(te), "cause_train": cause_accuracy(tr)}
    print(f"== {title}")
    for k, v in out.items():
        print(f"  {k:12} " + "  ".join(f"{a}={b:.3f}" if isinstance(b, float) else f"{a}={b}" for a, b in v.items()))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1500)
    ap.add_argument("--tag", default="current")
    ap.add_argument("--params", help="JSON file with detect.DEFAULTS overrides")
    ap.add_argument("--model", action="store_true", help="rank causes with e360/models/cause_hgb.joblib")
    ap.add_argument("--procs", type=int, default=10)
    ap.add_argument("--select", action="store_true", help="per-file baseline selection (V2 / HGB / average)")
    ap.add_argument("--test-only", action="store_true", help="run only the held-out test years")
    ap.add_argument("--limit", type=int, default=0, help="at most this many years (after --test-only)")
    a = ap.parse_args(argv)
    params = json.loads(Path(a.params).read_text()) if a.params else None
    synth.source()
    t0 = time.time()
    seeds = [s for s in range(a.n) if is_test(s) or not a.test_only]
    if a.limit:
        seeds = seeds[: a.limit]
    recs = run_many(seeds, params, a.model, True, a.procs, a.select)
    wall = time.time() - t0
    recs.sort(key=lambda r: r["seed"])
    out = report(recs, f"{a.tag}: {len(recs)} years in {wall:.0f} s ({np.mean([r['secs'] for r in recs]):.2f} s/year/core)")
    print(by_type([r for r in recs if r["test"]]).to_string())
    out.update(wall_s=wall, params=params, model=a.model, select=a.select,
               baselines_chosen=pd.Series([r["baseline"] for r in recs]).value_counts().to_dict())
    (synth.CACHE / f"bench_{a.tag}.pkl").write_bytes(pickle.dumps(recs))
    (synth.CACHE / f"bench_{a.tag}.json").write_text(json.dumps(out, indent=1, default=str))
    return recs


if __name__ == "__main__":
    main()
