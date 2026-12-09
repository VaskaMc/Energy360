"""Does the review page's "Dövrü daralt" suggestion help? Applied to every engine row it is offered for, on held-out
synthetic years, scored with the jury rules (python -m ml.tighten_bench --n 300).

The suggestion mirrors web/app/review/page.tsx `tighten`: daily excess (actual − expected) over the row's own part of
day, 3-day running median, the block around the peak that stays above 30 % of it (one-day dips bridged), offered
when that block is ≤ 70 % of the row's length (rows of ≥ 6 days); kWh is then recomputed over the new block.
"""
from __future__ import annotations

import argparse
import os
from multiprocessing import Pool

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np
import pandas as pd


def part_mask(dates, h, work, start, end, part):
    m = (dates >= start) & (dates <= end)
    if part == "qeyri-iş günü":
        return m & ~work
    if part == "bütün gün":
        return m
    if part == "gecə":
        return m & ((h >= 23) | (h <= 4))
    lo, hi = {"səhər tezdən": (5, 8), "iş saatları": (8, 18), "axşam": (18, 23)}[part]
    return m & (h >= lo) & (h < hi) & (work if part == "iş saatları" else (work | ~work))


def excess(r, dates, h, work, start, end, part):
    return max(0.0, float(r[part_mask(dates, h, work, start, end, part)].sum()))


def tighten(r, dates, h, work, row):
    s, e, part = row["start"], row["end"], row["part"]
    span = (pd.Timestamp(e) - pd.Timestamp(s)).days + 1
    if span < 6:
        return None
    m = part_mask(dates, h, work, s, e, part)
    daily = pd.Series(r[m]).groupby(dates[m]).sum()
    if len(daily) < 4:
        return None
    v = daily.to_numpy()
    med = np.array([np.median(v[max(0, i - 1):i + 2]) for i in range(len(v))])
    pk = int(np.argmax(med))
    if med[pk] <= 0:
        return None
    thr = 0.3 * med[pk]
    lo = hi = pk
    while lo > 0 and (med[lo - 1] >= thr or (lo > 1 and med[lo - 2] >= thr)):
        lo -= 1
    while hi < len(med) - 1 and (med[hi + 1] >= thr or (hi < len(med) - 2 and med[hi + 2] >= thr)):
        hi += 1
    ns, ne = daily.index[lo], daily.index[hi]
    if (pd.Timestamp(ne) - pd.Timestamp(ns)).days + 1 > 0.7 * span:
        return None
    return dict(row, start=ns, end=ne, kwh=excess(r, dates, h, work, ns, ne, part))


def one(seed):
    from ml import bench, engine, synth

    raw, staff, _t, info, _E = synth.make_year(seed, synth.source())
    z = np.load(bench.YEARS / f"{seed}.npz")
    df, pred, sigma, found = engine.run(raw, staff, None, z["pred"], z["sigma"], True)
    r = df["kwh"].to_numpy(float) - pred
    dates = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d").to_numpy()
    h = df["h"].to_numpy()
    work = df["work"].to_numpy(bool)
    rows = [dict(start=str(f.start.date()), end=str(f.end.date()), part=f.part, kwh=float(f.kwh)) for f in found]
    tight = [tighten(r, dates, h, work, x) or x for x in rows]
    recomputed = [dict(x, kwh=excess(r, dates, h, work, x["start"], x["end"], x["part"]) or x["kwh"]) for x in rows]
    # tighten, keeping the engine's kWh calibration: scale its kWh by the share of the data's excess in the new block
    scaled, kept = [], []
    for x, t in zip(rows, tight):
        if t is x:
            scaled.append(x); kept.append(x); continue
        old = excess(r, dates, h, work, x["start"], x["end"], x["part"])
        scaled.append(dict(t, kwh=x["kwh"] * min(1.0, t["kwh"] / old) if old > 0 else x["kwh"]))
        kept.append(dict(t, kwh=x["kwh"]))
    off = []
    for x in rows:
        c = excess(r, dates, h, work, x["start"], x["end"], x["part"])
        off.append(dict(x, kwh=c) if c > 0 and abs(x["kwh"] - c) > 0.3 * c else x)
    out = {}
    for k, rs in (("engine", rows), ("tighten", tight), ("tighten_scaled", scaled), ("tighten_keep", kept),
                  ("recompute_kwh", recomputed), ("recompute_if_off", off)):
        res, fr = bench.score(rs, info["truths"])
        out[k] = (sum(x["found"] for x in res), sum(x["kwh_ok"] for x in res), fr, len(res))
    out["offered"] = sum(t is not x for t, x in zip(tight, rows))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    a = ap.parse_args()
    seeds = list(range(0, 1500, 5))[: a.n]
    with Pool(2) as p:
        recs = p.map(one, seeds)
    n = sum(r["engine"][3] for r in recs)
    print(f"{len(recs)} held-out years, {n} planted problems; suggestion offered on {sum(r['offered'] for r in recs)} rows")
    for k in ("engine", "tighten", "tighten_scaled", "tighten_keep", "recompute_kwh", "recompute_if_off"):
        f = sum(r[k][0] for r in recs); ok = sum(r[k][1] for r in recs); fr = sum(r[k][2] for r in recs)
        print(f"  {k:14s} found {f / n:.3f}  kWh±30% {ok / n:.3f}  false/yr {fr / len(recs):.2f}  objective {(f + 0.5 * ok - 0.25 * fr) / len(recs):.3f}")


if __name__ == "__main__":
    main()
