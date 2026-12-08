"""Real buildings: planted-waste check on BDG2 (Building Data Genome 2).

BDG2 holds hourly meter data for 1,636 non-residential buildings (2016–2017) with site weather.
Miller et al., Scientific Data 7, 368 (2020), CC BY-SA 4.0,
github.com/buds-lab/building-data-genome-project-2. The data is not in git:
`python -m ml.bdg2 fetch` downloads it to $E360_DATA_DIR/bdg2 (about 195 MB).

Why: every synthetic bench year comes from one building (dataset 1). Here the engine meets other
buildings' real schedules, weather response, noise and their own faults.

Protocol, per building:
1. One real electricity year (2017, else 2016) of an office or education building with ≥ 97 % of
   hours present, mean ≥ 5 kWh/h and no meter stuck on one value for more than 48 h; site air
   temperature. Workdays are Mon–Fri minus national holidays. There is no occupancy column, so
   occupancy is the schedule proxy that analyze() uses for such files (and, as in the app, the
   shoulder-hour check is off).
2. Clean run: the engine on the untouched year. Its rows are the building's own findings.
3. K planted years: 1–5 anomalies from the synthetic bench's 16 types (the same injector and
   magnitudes), sized against the clean run's expectation and added on top of the real meter.
   The engine then runs from scratch: its baseline sees the planted waste, as it would in use.
4. Jury scoring against the planted truths (`bench.score`). A row that matches no planted truth is
   "own" when it overlaps a clean-run row with the same part of day (the building's own issue,
   not ours to count), otherwise "false".
Buildings are sorted by id; every fifth one (index % 5 == 0) is the held-out split.

    python -m ml.bdg2 fetch
    python -m ml.bdg2 run --n 150 --k 5 --procs 12 --tag v1
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import time
import urllib.request
import zlib
from multiprocessing import Pool

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np
import pandas as pd

from . import bench, engine, synth
from e360 import causes, ingest
from e360 import run as e_run

DIR = engine.DATA_DIR / "bdg2"
URL = "https://media.githubusercontent.com/media/buds-lab/building-data-genome-project-2/master/data/"
FILES = {"electricity_cleaned.csv": "meters/cleaned/electricity_cleaned.csv", "weather.csv": "weather/weather.csv",
         "metadata.csv": "metadata/metadata.csv"}
USES = ("Office", "Education")
COUNTRY = {"Europe/London": "GB", "Europe/Dublin": "IE"}  # every other BDG2 site is in the US


def fetch():
    DIR.mkdir(parents=True, exist_ok=True)
    for name, path in FILES.items():
        if not (DIR / name).exists():
            print("downloading", name)
            urllib.request.urlretrieve(URL + path, DIR / name)


def _stuck_hours(s: pd.Series) -> int:
    """Longest run of one repeated value (a frozen meter)."""
    v = s.to_numpy(float)
    same = np.r_[False, np.isclose(v[1:], v[:-1])]
    best = run = 0
    for x in same:
        run = run + 1 if x else 0
        best = max(best, run)
    return best


def select(n: int, per_site: int) -> list[dict]:
    """Candidate buildings, cached in ml/data/bdg2_buildings.pkl with their raw year frames."""
    path = synth.CACHE / "bdg2_buildings.pkl"
    if path.exists():
        got = pickle.loads(path.read_bytes())
        if len(got) >= n:
            return got[:n]
    meta = pd.read_csv(DIR / "metadata.csv")
    meta = meta[meta["primaryspaceusage"].isin(USES) & meta["electricity"].eq("Yes")]
    elec = pd.read_csv(DIR / "electricity_cleaned.csv", index_col=0, parse_dates=True,
                       usecols=lambda c: c == "timestamp" or c in set(meta["building_id"]))
    wx = pd.read_csv(DIR / "weather.csv", parse_dates=["timestamp"]).pivot_table(
        index="timestamp", columns="site_id", values="airTemperature")
    import holidays

    rng = np.random.default_rng(0)
    meta = meta.iloc[rng.permutation(len(meta))]
    out, per = [], {}
    for _, m in meta.iterrows():
        b, site = m["building_id"], m["site_id"]
        if b not in elec.columns or per.get(site, 0) >= per_site or site not in wx.columns:
            continue
        best = None
        for Y in (2017, 2016):
            ts = pd.date_range(f"{Y}-01-01", f"{Y}-12-31 23:00", freq="h")
            s = elec[b].reindex(ts)
            t = wx[site].reindex(ts)
            cov, pos = s.notna().mean(), (s > 0).mean()
            if cov < 0.97 or pos < 0.97 or t.notna().mean() < 0.9 or s.mean() < 5:
                continue
            if _stuck_hours(s.dropna()) > 48:
                continue
            best = (Y, ts, s, t)
            break
        if best is None:
            continue
        Y, ts, s, t = best
        hol = holidays.country_holidays(COUNTRY.get(m["timezone"], "US"), years=Y)
        date = ts.normalize()
        work = (ts.day_of_week < 5) & ~pd.Index(date.date).isin(list(hol.keys()))
        h = ts.hour.to_numpy()
        raw = pd.DataFrame({"ts": ts, "date": date, "h": h, "dow": ts.day_of_week, "doy": ts.day_of_year,
                            "part": pd.Series(h).map(ingest.part_of_day).to_numpy(), "work": np.asarray(work),
                            "kwh": s.interpolate(limit=6, limit_direction="both").to_numpy(),
                            "temp": t.interpolate(limit_direction="both").to_numpy(),
                            # the schedule proxy ingest uses when a file has no occupancy column
                            "occ": np.where(np.asarray(work) & (h >= 8) & (h <= 17), 100.0, 4.0)})
        raw = raw[raw["kwh"].notna()].reset_index(drop=True)
        out.append(dict(building=b, site=site, use=m["primaryspaceusage"], sub=m["sub_primaryspaceusage"],
                        sqm=float(m["sqm"]) if pd.notna(m["sqm"]) else None, year=Y, raw=raw))
        per[site] = per.get(site, 0) + 1
        if len(out) >= n:
            break
    out.sort(key=lambda d: d["building"])
    for i, d in enumerate(out):
        d["test"] = i % 5 == 0
    synth.CACHE.mkdir(exist_ok=True)
    path.write_bytes(pickle.dumps(out))
    return out


YEARS = synth.CACHE / "bdg2_years"  # OOF baselines per (building, planted year); they do not depend on params


def _engine(raw, params, use_model, key: str | None = None):
    df, _ = e_run.regularize(engine.to_dataset(raw, None))
    path = YEARS / f"{key}.npz" if key else None
    if path is not None and path.exists():
        z = np.load(path)
        pred, sigma = z["pred"], z["sigma"]
    else:
        pred, sigma = engine.baseline(df)
        if path is not None:
            YEARS.mkdir(parents=True, exist_ok=True)
            np.savez(path, pred=pred, sigma=sigma)
    found = e_run.findings(df, pred, sigma, None, None, params, use_model, occ_estimated=True)[: engine.MAX_ROWS]
    return df, pred, sigma, found


def _rows(df, pred, found):
    return [dict(start=str(f.start.date()), end=str(f.end.date()), part=f.part, kwh=float(f.kwh), kind=f.kind,
                 cls=f.cls, rule_cls=f.detail.get("rule_cls", f.cls), causes=f.causes,
                 features=causes.features(df, pred, f)) for f in found]


def _e_work(df, E):
    """Expectation of each day as a working day: own value on workdays, else the mean of the
    workdays within ±7 days at the same hour (for 'holiday not set back')."""
    nd = len(df) // 24
    P = E[: nd * 24].reshape(nd, 24)
    wd = df["work"].to_numpy()[: nd * 24 : 24]
    out = P.copy()
    for d in np.flatnonzero(~wd):
        nb = [k for k in range(max(0, d - 7), min(nd, d + 8)) if wd[k]]
        if nb:
            out[d] = P[nb].mean(axis=0)
    return np.r_[out.ravel(), E[nd * 24 :]]


def plant(df, E, rng):
    c = synth._Ctx(df, E, rng, 8.0, 18.0)
    c.E_work = _e_work(df, E)
    y = df["kwh"].to_numpy(float).copy()
    types = list(rng.choice(synth.TYPES, size=int(rng.integers(1, 6)), replace=False))
    pool = [t for t in synth.TYPES if t not in types]
    rng.shuffle(pool)
    truths = []
    for t in types:
        got = synth._inject_one(c, t)
        while got is None and pool:
            t = pool.pop()
            got = synth._inject_one(c, t)
        if got is None:
            continue
        idx, exc, part, days = got
        if exc is None or len(idx) == 0:
            continue
        c.taken[days] = True
        y[idx] += exc
        dts = c.date[idx]
        truths.append(dict(type=str(t), cls=synth.TYPE_CLASS[t], start=str(pd.Timestamp(dts.min()).date()),
                           end=str(pd.Timestamp(dts.max()).date()), part=part, kwh=float(exc.sum()),
                           share=float(exc.sum() / E[idx].sum())))
    return y, truths


def _overlaps(r, q) -> bool:
    return r["part"] == q["part"] and r["start"] <= q["end"] and r["end"] >= q["start"]


def any_part(rows, truths) -> list[bool]:
    """Found at the right time, part of day ignored (each row takes the truth's part)."""
    out = []
    for tr in truths:
        res, _ = bench.score([dict(r, part=tr["part"]) for r in rows], [tr])
        out.append(res[0]["found"])
    return out


def building(args) -> list[dict]:
    b, k, params, use_model = args
    t0 = time.time()
    raw = b["raw"]
    try:
        df, pred, sigma, found = _engine(raw, params, use_model, f"{b['building']}_clean")
    except Exception as e:  # noqa: BLE001 — a building the engine refuses is reported, not fatal
        return [dict(building=b["building"], error=repr(e))]
    own = _rows(df, pred, found)
    E = np.maximum(np.asarray(pred, float), 0.05 * float(df["kwh"].mean()))
    recs = []
    for j in range(k):
        rng = np.random.default_rng([zlib.crc32(b["building"].encode()), j])
        y, truths = plant(df, E, rng)
        if not truths:
            continue
        raw2 = df[["ts", "date", "h", "dow", "doy", "part", "work", "kwh", "temp", "occ"]].copy()
        raw2["kwh"] = y
        df2, pred2, _, found2 = _engine(raw2, params, use_model, f"{b['building']}_{j}")
        rows = _rows(df2, pred2, found2)
        res, _ = bench.score(rows, truths)
        used = {i for x in res for i in x["rows"]}
        n_own = sum(1 for i, r in enumerate(rows) if i not in used and any(_overlaps(r, q) for q in own))
        n_false = sum(1 for i, r in enumerate(rows) if i not in used) - n_own
        recs.append(dict(building=b["building"], site=b["site"], use=b["use"], year=b["year"], test=b["test"], k=j,
                         truths=truths, rows=rows, res=res, any_part=any_part(rows, truths), own_rows=n_own,
                         false_rows=n_false, clean_rows=len(own), mean_kwh=float(df["kwh"].mean())))
    for r in recs:
        r["secs"] = (time.time() - t0) / (k + 1)
    return recs


def metrics(recs: list[dict]) -> dict:
    res = [x for r in recs for x in r["res"]]
    n = len(res)
    found = sum(x["found"] for x in res)
    ok = sum(x["kwh_ok"] for x in res)
    anyp = sum(v for r in recs for v in r["any_part"])
    yrs = max(len(recs), 1)
    return dict(years=len(recs), buildings=len({r["building"] for r in recs}), anomalies=n, recall=found / max(n, 1),
                any_part_recall=anyp / max(n, 1), kwh30_of_found=ok / max(found, 1), kwh30=ok / max(n, 1),
                false_rows_per_year=sum(r["false_rows"] for r in recs) / yrs,
                own_rows_per_year=sum(r["own_rows"] for r in recs) / yrs,
                clean_rows_per_building=float(np.mean([r["clean_rows"] for r in recs if r["k"] == 0] or [0])),
                jury=(found + bench.KWH_BONUS * ok - bench.FALSE_ROW_COST * sum(r["false_rows"] for r in recs)) / yrs)


def report(recs: list[dict], title: str) -> dict:
    out = {"all": metrics(recs), "test": metrics([r for r in recs if r["test"]]),
           "train": metrics([r for r in recs if not r["test"]]), "cause_all": bench.cause_accuracy(recs)}
    for use in USES:
        out[f"use_{use}"] = metrics([r for r in recs if r["use"] == use])
    print(f"== {title}")
    for k, v in out.items():
        print(f"  {k:14} " + "  ".join(f"{a}={b:.3f}" if isinstance(b, float) else f"{a}={b}" for a, b in v.items()))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "select", "run"])
    ap.add_argument("--n", type=int, default=150, help="buildings")
    ap.add_argument("--per-site", type=int, default=12)
    ap.add_argument("--k", type=int, default=5, help="planted years per building")
    ap.add_argument("--procs", type=int, default=10)
    ap.add_argument("--params", help="JSON file with detect.DEFAULTS overrides")
    ap.add_argument("--no-model", action="store_true", help="rule causes only")
    ap.add_argument("--tag", default="v1")
    ap.add_argument("--test-only", action="store_true", help="run only the held-out test buildings (index %% 5 == 0)")
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        return fetch()
    bs = select(a.n, a.per_site)
    print(f"{len(bs)} buildings, {sum(b['test'] for b in bs)} held out;",
          pd.Series([b["use"] for b in bs]).value_counts().to_dict(), pd.Series([b["site"] for b in bs]).nunique(), "sites")
    if a.cmd == "select":
        return bs
    params = json.loads(open(a.params).read()) if a.params else None
    if a.test_only:
        bs = [b for b in bs if b["test"]]
    t0 = time.time()
    with Pool(a.procs) as pool:
        got = pool.map(building, [(b, a.k, params, not a.no_model) for b in bs], chunksize=1)
    recs = [r for g in got for r in g if "error" not in r]
    errors = [r for g in got for r in g if "error" in r]
    wall = time.time() - t0
    out = report(recs, f"bdg2 {a.tag}: {len(recs)} planted years in {wall:.0f} s")
    t = pd.DataFrame([dict(x, any=v) for r in recs for x, v in zip(r["res"], r["any_part"])])
    by = t.groupby("type").agg(n=("found", "size"), recall=("found", "mean"), any_part=("any", "mean"),
                               kwh30=("kwh_ok", "mean"), share=("share", "median")).round(2)
    print(by.to_string())
    out.update(wall_s=wall, params=params, model=not a.no_model, errors=errors, by_type=by.reset_index().to_dict("records"))
    (synth.CACHE / f"bdg2_{a.tag}.pkl").write_bytes(pickle.dumps(recs))
    (synth.CACHE / f"bdg2_{a.tag}.json").write_text(json.dumps(out, indent=1, default=str))
    return recs


if __name__ == "__main__":
    main()
