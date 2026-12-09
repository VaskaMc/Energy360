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

from e360 import ingest

NONWORK = "qeyri-iş günü"
P = dict(win=10, z=5.0, max_h=3, min_rel=0.25, iso_z=2.5, min_kwh=40.0,
         sh_unit=2.0, sh_bridge=1.0, sh_run=8.0, sh_min_days=5, sh_min_kwh=60.0, sh_free=0.5)
SHOULDER = {"səhər tezdən": range(5, 8), "axşam": range(18, 23)}


def detect_shoulder(df: pd.DataFrame, pred: np.ndarray, sigma: np.ndarray, taken: np.ndarray, p: dict | None = None) -> list[dict]:
    """Multi-day runs where working days' early-morning or evening hours sit above the expectation.

    One unit = one working day × one shoulder part; its z is the summed residual over the part's hours that no
    engine row explains, over the root of their summed variance. Units at z ≥ sh_unit start or continue a run, a single
    weaker unit (≥ sh_bridge) between two strong ones keeps it going, and a run is kept when it lasts sh_min_days
    working days and its combined z reaches sh_run.
    """
    p = {**P, **(p or {})}
    r = df["kwh"].to_numpy(float) - pred
    h = df["h"].to_numpy()
    w = df["work"].to_numpy(bool)
    dates = pd.to_datetime(df["date"]).to_numpy()
    day = np.arange(len(df)) // 24
    rows = []
    for part, hrs in SHOULDER.items():
        m = w & np.isin(h, list(hrs))
        units = []  # (day, z, kwh, hour idx)
        for d in np.unique(day[m]):
            idx = np.flatnonzero(m & (day == d))
            free = idx[~taken[idx]]
            if len(free) < max(1, p["sh_free"] * len(idx)):
                units.append((d, np.nan, 0.0, free))
                continue
            zu = r[free].sum() / np.sqrt((sigma[free] ** 2).sum() + 1e-9)
            units.append((d, zu, float(np.clip(r[free], 0, None).sum()), free))
        k = 0
        while k < len(units):
            if not (units[k][1] >= p["sh_unit"]):
                k += 1
                continue
            j = k
            while j + 1 < len(units):
                if units[j + 1][1] >= p["sh_unit"]:
                    j += 1
                elif j + 2 < len(units) and units[j + 1][1] >= p["sh_bridge"] and units[j + 2][1] >= p["sh_unit"]:
                    j += 2
                else:
                    break
            run = units[k:j + 1]
            zs = np.array([u[1] for u in run])
            ztot = np.nansum(zs) / np.sqrt(len(run))
            kwh = float(sum(u[2] for u in run))
            if len(run) >= p["sh_min_days"] and ztot >= p["sh_run"] and kwh >= p["sh_min_kwh"]:
                hours = np.concatenate([u[3] for u in run])
                rows.append(dict(start=str(pd.Timestamp(dates[run[0][3][0]]).date()) if len(run[0][3]) else str(pd.Timestamp(dates[run[0][0] * 24]).date()),
                                 end=str(pd.Timestamp(dates[run[-1][0] * 24]).date()), part=part, kwh=kwh, kind="shoulder",
                                 hours=hours, z=float(ztot), n_days=len(run)))
            k = j + 1
    return rows


def local_reference(kwh: np.ndarray, work: np.ndarray, skip: np.ndarray, win: int) -> tuple[np.ndarray, np.ndarray]:
    """Median and robust spread of the same hour on the ±win nearest days of the same kind (excluding the day)."""
    nd = len(kwh) // 24
    K = kwh[: nd * 24].reshape(nd, 24)
    W = work[: nd * 24].reshape(nd, 24)[:, 12]  # the day's kind
    S = skip[: nd * 24].reshape(nd, 24)
    ref = np.full((nd, 24), np.nan)
    spr = np.full((nd, 24), np.nan)
    for d in range(nd):
        same = np.flatnonzero(W == W[d])
        same = same[same != d]
        near = same[np.argsort(np.abs(same - d), kind="stable")[: 2 * win]]
        if len(near) < 4:
            continue
        vals = K[near].copy()
        vals[S[near]] = np.nan
        med = np.nanmedian(vals, axis=0)
        mad = np.nanmedian(np.abs(vals - med), axis=0) * 1.4826
        ref[d], spr[d] = med, mad
    return ref.ravel(), spr.ravel()


def detect(df: pd.DataFrame, taken: np.ndarray, p: dict | None = None) -> list[dict]:
    """Rows (start, end, part, kwh, hours) for isolated 1–max_h hour bursts the engine did not explain."""
    p = {**P, **(p or {})}
    kwh = df["kwh"].to_numpy(float)
    work = df["work"].to_numpy(bool)
    ref, spr = local_reference(kwh, work, taken, int(p["win"]))
    spr = np.maximum(spr, np.maximum(0.03 * ref, 1.0))
    r = kwh - ref
    z = r / spr
    hot = (z >= p["z"]) & (r >= p["min_rel"] * ref) & ~taken & np.isfinite(z)
    rows, i, n = [], 0, len(kwh)
    while i < n:
        if not hot[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and (hot[j + 1] or (z[j + 1] >= p["iso_z"] and not taken[j + 1])) and j + 1 - i < p["max_h"] + 2:
            j += 1
        L = j - i + 1
        before = z[max(0, i - 2):i]
        after = z[j + 1:j + 3]
        isolated = L <= p["max_h"] and np.all(np.nan_to_num(before) < p["iso_z"]) and np.all(np.nan_to_num(after) < p["iso_z"])
        exc = float(np.clip(r[i:j + 1], 0, None).sum())
        if isolated and exc >= p["min_kwh"]:
            h0 = int(df["h"].iloc[i])
            part = ingest.part_of_day(h0) if work[i] else NONWORK
            d = str(pd.Timestamp(df["date"].iloc[i]).date())
            rows.append(dict(start=d, end=d, part=part, kwh=exc, kind="short", hours=np.arange(i, j + 1),
                             z=float(np.nanmax(z[i:j + 1])), first_hour=h0, n_hours=L))
        i = j + 1
    return rows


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
