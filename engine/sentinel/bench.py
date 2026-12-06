"""Test bench: does the engine find waste it has never seen, scored by the jury's rules?

1. Build a *clean* year from dataset 1: hours inside our findings are replaced by the
   shadow-building expectation plus resampled clean noise.
2. Inject random anomalies of every type the organisers hinted at (AC left on at night,
   early start, evening overrun, weekend/holiday not set back, block, ramp, single day,
   24-hour override) with known period, day-part and kWh.
3. Run the full pipeline and score with the official rules: the row's period overlaps the
   truth, is ≤ 2× its length, has the right day-part; kWh within ±30 % for the bonus;
   rows of the same finding are merged and their kWh summed.

python -m sentinel.bench ../data/Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx --trials 30
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import baseline as bl
from . import detect as dt
from . import ingest, pipeline

TYPES = ["block_work", "ramp_work", "night_on", "early_start", "evening_overrun",
         "weekend_on", "holiday_on", "single_day", "allday"]


@dataclass
class Truth:
    type: str
    start: pd.Timestamp
    end: pd.Timestamp
    part: str
    kwh: float


def make_clean(ds: ingest.Dataset, seed=0) -> ingest.Dataset:
    df = ds.df.copy()
    base = bl.fit(df)
    fs = dt.detect_all(df, base, ds.meta.get("staff"))
    y = df["kwh"].to_numpy(float).copy()
    rng = np.random.default_rng(seed)
    resid = (y - base.expected)
    key = df["work"].astype(int).to_numpy() * 100 + df["h"].to_numpy()
    for f in fs:
        if f.kind in ("run", "allday", "spike"):
            for i in f.hours:
                pool = resid[(key == key[i]) & base.clean]
                y[i] = base.expected[i] + rng.choice(pool)
        else:  # cross-regime: subtract the measured uplift
            y[f.hours] = y[f.hours] - f.excess_by_hour
    df["kwh"] = y
    return ingest.Dataset(df=df, meta=dict(ds.meta), issues=[], source="clean")


def _pick_days(df, rng, work: bool | None, n_min, n_max, taken):
    dates = df[["date", "work"]].drop_duplicates("date").reset_index(drop=True)
    for _ in range(200):
        n = int(rng.integers(n_min, n_max + 1))
        i0 = int(rng.integers(10, len(dates) - n - 10))
        span = dates.iloc[i0 : i0 + n]
        if taken[i0 - 3 : i0 + n + 3].any():
            continue
        taken[i0 : i0 + n] = True
        if work is None:
            return span["date"]
        sel = span[span["work"] == work]["date"]
        if len(sel):
            return sel
    raise RuntimeError("no room")


def inject(clean: ingest.Dataset, types: list[str], seed: int) -> tuple[ingest.Dataset, list[Truth]]:
    rng = np.random.default_rng(seed)
    df = clean.df.copy()
    y = df["kwh"].to_numpy(float).copy()
    h = df["h"].to_numpy()
    work = df["work"].to_numpy()
    ndates = df["date"].nunique()
    taken = np.zeros(ndates, bool)
    truths = []
    for t in types:
        if t == "block_work":
            days, hrs, part, wk = _pick_days(df, rng, True, 7, 30, taken), range(8, 18), "iş saatları", True
            add = lambda n: np.full(n, rng.uniform(40, 150))
        elif t == "ramp_work":
            days, hrs, part, wk = _pick_days(df, rng, True, 10, 30, taken), range(8, 18), "iş saatları", True
            amp = rng.uniform(60, 180)
            add = None
        elif t == "night_on":
            days, hrs, part, wk = _pick_days(df, rng, None, 7, 30, taken), [23, 0, 1, 2, 3, 4], "gecə", None
            add = lambda n: np.full(n, rng.uniform(8, 30))
        elif t == "early_start":
            days, hrs, part, wk = _pick_days(df, rng, True, 10, 40, taken), [5, 6, 7], "səhər tezdən", True
            add = lambda n: np.full(n, rng.uniform(20, 70))
        elif t == "evening_overrun":
            days, hrs, part, wk = _pick_days(df, rng, True, 10, 40, taken), [18, 19, 20, 21, 22], "axşam", True
            add = lambda n: np.full(n, rng.uniform(20, 70))
        elif t == "weekend_on":
            days, hrs, part, wk = _pick_days(df, rng, False, 21, 60, taken), range(24), dt.NONWORK, False
            add = lambda n: np.full(n, rng.uniform(5, 20))
        elif t == "holiday_on":
            days, hrs, part, wk = _pick_days(df, rng, False, 7, 10, taken)[:2], range(8, 18), dt.NONWORK, False
            add = lambda n: np.full(n, rng.uniform(80, 200))
        elif t == "single_day":
            days, hrs, part, wk = _pick_days(df, rng, True, 3, 3, taken)[:1], range(8, 18), "iş saatları", True
            add = lambda n: np.full(n, rng.uniform(80, 250))
        elif t == "allday":
            days, hrs, part, wk = _pick_days(df, rng, None, 3, 10, taken), range(24), dt.ALLDAY, None
            add = lambda n: np.full(n, rng.uniform(15, 50))
        else:
            raise ValueError(t)
        days = pd.DatetimeIndex(days)
        m = df["date"].isin(days).to_numpy() & np.isin(h, list(hrs))
        if wk is not None:
            m &= work == wk
        idx = np.flatnonzero(m)
        if t == "ramp_work":
            dpos = pd.Series(df["date"].to_numpy()[idx]).rank(method="dense").to_numpy() - 1
            inc = amp * (0.3 + 0.7 * dpos / max(dpos.max(), 1))
        else:
            inc = add(len(idx))
        y[idx] += inc
        d = df["date"].to_numpy()[idx]
        truths.append(Truth(t, pd.Timestamp(d.min()), pd.Timestamp(d.max()), part, float(inc.sum())))
    df["kwh"] = y
    return ingest.Dataset(df=df, meta=dict(clean.meta), issues=[], source=f"inject-{seed}"), truths


def _known(r, base_rows):
    return any(r["part"] == b["part"] and r["start"] <= b["end"] and r["end"] >= b["start"] for b in base_rows)


def score(rows: list[dict], truths: list[Truth], base_rows=()) -> dict:
    res = []
    used = set()
    for tr in truths:
        L = (tr.end - tr.start).days + 1
        match = []
        for i, r in enumerate(rows):
            s, e = pd.Timestamp(r["start"]), pd.Timestamp(r["end"])
            overlap = s <= tr.end and e >= tr.start
            if overlap and r["part"] == tr.part and (e - s).days + 1 <= max(2 * L, 2):
                match.append(i)
        kwh = sum(rows[i]["kwh"] for i in match)
        used.update(match)
        res.append({"type": tr.type, "found": bool(match), "kwh_true": round(tr.kwh), "kwh_found": round(kwh),
                    "kwh_ok": bool(match) and abs(kwh - tr.kwh) <= 0.3 * tr.kwh})
    fp = [r for i, r in enumerate(rows) if i not in used and not _known(r, base_rows)]
    return {"per_truth": res, "false_rows": len(fp), "fp": fp}


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("file")
    p.add_argument("--trials", type=int, default=20)
    p.add_argument("--per-trial", type=int, default=4)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    ds = ingest.load(args.file)
    clean = make_clean(ds)
    base_rows = pipeline.run_dataset(clean, light=True)["table"]
    print(f"Clean year: {len(base_rows)} residual rows, {sum(r['kwh'] for r in base_rows):.0f} kWh (should be ~0)")
    rng = np.random.default_rng(args.seed)
    allres = []
    fps = 0
    for k in range(args.trials):
        types = list(rng.choice(TYPES, size=args.per_trial, replace=False))
        inj, truths = inject(clean, types, seed=int(rng.integers(1e9)))
        rows = pipeline.run_dataset(inj, light=True)["table"]
        sc = score(rows, truths, base_rows)
        allres += sc["per_truth"]
        fps += sc["false_rows"]
        miss = [f"{r['type']}({'kWh✗' if r['found'] and not r['kwh_ok'] else '✗' if not r['found'] else '✓'})" for r in sc["per_truth"]]
        print(f"trial {k:2d}: {' '.join(miss)}  false rows {sc['false_rows']}")
        if args.verbose:
            for tr in truths:
                print(f"     truth {tr.type:15} {tr.start:%m-%d}..{tr.end:%m-%d} {tr.part:13} {tr.kwh:8.0f}")
            for r in rows:
                print(f"     row   {r['kind']:15} {r['start'][5:]}..{r['end'][5:]} {r['part']:13} {r['kwh']:8.0f}")
    t = pd.DataFrame(allres)
    summ = t.groupby("type").agg(n=("found", "size"), recall=("found", "mean"), kwh_ok=("kwh_ok", "mean"))
    summ["kwh_ratio_med"] = t[t.found].assign(r=lambda x: x.kwh_found / x.kwh_true).groupby("type")["r"].median()
    print(summ.round(2).to_string())
    print(f"\nOVERALL recall {t.found.mean():.0%}, kWh within ±30% {t.kwh_ok.mean():.0%}, "
          f"false rows/trial {fps / args.trials:.1f}")
    return summ


if __name__ == "__main__":
    main()
