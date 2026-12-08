"""Early-warning replay on planted waste: the old replay (stored out-of-fold baseline, per-file threshold) against
the causal one in backend/forecast.py (nothing at hour t uses data after t).

    python -m ml.early_warning synth --tune --sub 80      # pick k, h and the replay settings on 80 train years
    python -m ml.early_warning synth                      # held-out synthetic years, both replays side by side
    python -m ml.early_warning bdg2 --test-only --k 3     # BDG2 held-out buildings: cold start, and 2016 as history
    python -m ml.early_warning org                        # the organizer's file, per finding
Default 2 worker processes (--procs).

What is scored, per planted anomaly (truth = the injected kWh of every hour, known exactly):
* alerted: an alarm inside the anomaly's span in one of its regimes (an alarm on its own hours wins; for
  non-working-day anomalies the chronic non-working-day alarm also counts);
* lead = alarm − first wasted hour; shares alerted within 1 / 3 / 7 days of onset;
* avoidable kWh = injected kWh from alarm + 24 h (reaction lag) to the end, over all injected kWh;
* false alarms: alarm bursts (alarms < 24 h apart are one burst) and chronic alarms dated outside every planted
  anomaly ± 1 day, per year of monitoring (after the warm-up for the causal replay).
Synthetic years are all derived from dataset 1, so the threshold tuned on them has seen that building's noise
(not its anomalies); BDG2 is the independent check.
"""
from __future__ import annotations

import argparse
import json
import os
import pickle
import tempfile
import time
import zlib
from multiprocessing import Pool
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_v] = "1"
os.environ.setdefault("ENERGY_DB", str(Path(tempfile.gettempdir()) / "e360_ml_early_warning.sqlite"))

import numpy as np
import pandas as pd

from . import bench, engine, synth
from e360 import run as e_run

import backend.main  # noqa: F401,E402  (backend.forecast imports from main; main includes forecast)
from backend import forecast as F  # noqa: E402

OUT = synth.CACHE
LAG = 24
NONWORK = F.NONWORK
H_OLD = [4, 5, 6, 8, 10, 12, 15, 20, 25, 30]

# replay settings tried on the train split (the CUSUM k × h grid is scored for each)
K_GRID = [0.5, 1.0, 1.5]
H_GRID = [4, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 70]
STAGE1 = [dict(release_days=r, block_z=bz, support_min=sm) for r in (5, 7, 999) for bz in (2.8, 5.0) for sm in (0, 48)]


# ---------------------------------------------------------------- old (leaky) replay, verbatim logic of forecast.py
# before 8 Dec 2026: z from the stored out-of-fold baseline, sigma on all clean hours of the year, h = the smallest
# value with ≤ 2 false alarms per year against the final findings; chronic rows alarm 21 days after their start.

def _old_frame(df: pd.DataFrame, regime: np.ndarray, pred: np.ndarray) -> pd.DataFrame:
    f = pd.DataFrame({"ts": df["ts"].to_numpy(), "actual": df["kwh"].to_numpy(float), "baseline": pred,
                      "regime": regime})
    f["date"] = f["ts"].dt.normalize()
    f["h"] = f["ts"].dt.hour
    off = (f["regime"] == F.OFF_DAY).groupby(f["date"]).transform("all")
    f["work"] = ~off.to_numpy()
    f["part"] = f["h"].map(F.part_of_day)
    return f


def episodes_from_findings(found) -> list[dict]:
    return [dict(ep_id=i + 1, start_date=str(x.start.date()), end_date=str(x.end.date()), part_of_day=x.part,
                 kind=x.kind, excess_kwh=float(x.kwh)) for i, x in enumerate(found)]


def _robust_sigma(f, resid, clean):
    sig = np.zeros(len(f))
    for _, idx in f.groupby(["regime", "h"]).indices.items():
        c = idx[clean[idx]]
        x = resid[c] if len(c) >= 10 else resid[idx]
        sig[idx] = 1.4826 * np.median(np.abs(x - np.median(x))) + 0.5
    return sig


def leaky_alarms(df, regime, pred, eps) -> dict:
    f = _old_frame(df, regime, pred)
    resid = f["actual"].to_numpy() - f["baseline"].to_numpy()
    inside = F.finding_mask(f, eps)
    d = f["date"].to_numpy()
    margin = np.zeros(len(f), bool)
    for ep in eps:
        if ep.get("kind") == "nonwork_uplift":
            continue
        margin |= (d >= np.datetime64(ep["start_date"]) - np.timedelta64(1, "D")) & (
            d <= np.datetime64(ep["end_date"]) + np.timedelta64(1, "D"))
    z = resid / _robust_sigma(f, resid, ~inside)
    years = len(f) / 8760
    for h in H_OLD:
        al = F.cusum_alarms(z, regime, h, 1.0)
        ev = F.alarm_events(al)
        if (int((~margin[ev]).sum()) if len(ev) else 0) / years <= 2.0:
            break
    ts = f["ts"].to_numpy()
    chronic = []
    for ep in eps:
        if ep.get("kind") != "nonwork_uplift":
            continue
        idx = np.flatnonzero(F.episode_mask(f, ep))
        after = idx[ts[idx] >= np.datetime64(pd.Timestamp(ep["start_date"]) + pd.Timedelta(days=21))]
        if len(after):
            chronic.append(int(after[0]))
    return dict(alarms=al, chronic=np.array(sorted(chronic), int), h=h, judged_from=0)


# ---------------------------------------------------------------- scoring against planted truth

def truth_rows(df: pd.DataFrame, exc: np.ndarray, truths: list[dict]) -> list[dict]:
    d = df["date"].to_numpy()
    out = []
    for t in truths:
        m = (d >= np.datetime64(t["start"])) & (d <= np.datetime64(t["end"])) & (exc > 1e-9)
        idx = np.flatnonzero(m)
        if len(idx):
            out.append(dict(type=t["type"], part=t["part"], start=t["start"], end=t["end"], idx=idx, exc=exc[idx],
                            kwh=float(exc[idx].sum())))
    return out


def score(alarms: np.ndarray, chronic: np.ndarray, regime: np.ndarray, dates: np.ndarray, tr: list[dict],
          judged_from: int, own: np.ndarray | None = None) -> dict:
    """Per truth: (alerted, lead hours, avoidable kWh, total kWh); false alarm events. `own`: hours of the building's
    own (clean-run) findings, where an unplanted alarm is not counted as false (BDG2)."""
    res = []
    for t in tr:
        idx = t["idx"]
        cand = [x for x in (F._first_alarm(idx, regime, alarms),
                            F._first_alarm(idx, regime, chronic) if t["part"] == NONWORK else None) if x is not None]
        if cand:
            a = min(cand)
            res.append((True, int(a - idx[0]), float(t["exc"][idx >= a + LAG].sum()), t["kwh"]))
        else:
            res.append((False, None, 0.0, t["kwh"]))
    ok = np.zeros(len(dates), bool)
    for t in tr:
        ok |= (dates >= np.datetime64(t["start"]) - np.timedelta64(1, "D")) & (
            dates <= np.datetime64(t["end"]) + np.timedelta64(1, "D"))
    if own is not None:
        ok |= own
    ev = np.r_[F.alarm_events(alarms), chronic].astype(int)
    false = int((~ok[ev]).sum()) if len(ev) else 0
    years = max(len(dates) - judged_from, 1) / 8760
    return dict(res=res, false=false, years=years)


def metrics(recs: list[dict]) -> dict:
    res = [x for r in recs for x in r["res"]]
    n = max(len(res), 1)
    lead = np.array([x[1] for x in res if x[0]], float) / 24
    total = sum(x[3] for x in res)
    return dict(
        years=len(recs), anomalies=len(res),
        alerted=sum(x[0] for x in res) / n,
        within_1d=sum(x[0] and x[1] <= 24 for x in res) / n,
        within_3d=sum(x[0] and x[1] <= 72 for x in res) / n,
        within_7d=sum(x[0] and x[1] <= 168 for x in res) / n,
        median_lead_days=float(np.median(lead)) if len(lead) else None,
        false_per_year=sum(r["false"] for r in recs) / max(sum(r["years"] for r in recs), 1e-9),
        avoidable_share=sum(x[2] for x in res) / max(total, 1e-9),
    )


def _fmt(m: dict) -> str:
    return "  ".join(f"{k}={v:.3f}" if isinstance(v, float) else f"{k}={v}" for k, v in m.items())


# ---------------------------------------------------------------- honest replay with a parameter grid

def honest_grid(ts, y, temp, occ, regime, base: dict, kh: list[tuple[float, float]], tr, dates, own=None,
                start: int = 0) -> dict:
    """One causal replay (settings `base`), then every (k, h) of the CUSUM grid. `start`: first replayed hour
    (earlier hours are history: they train the model but are not scored)."""
    R = F.causal_replay(ts, y, temp, occ, regime, base)
    chronic = F.chronic_alarms(R["day"], R["hour"], y, temp, regime != F.OFF_DAY, R["admit_day"], base)
    chronic = chronic[chronic >= start]
    judged = R["judged"].copy()
    judged[:start] = False
    warm = int(np.searchsorted(R["day"], int(base.get("warmup_days", F.EW["warmup_days"]))))
    out = {}
    for k, h in kh:
        al = F.cusum_alarms(R["z"], regime, h, k, judged)
        out[(k, h)] = score(al - start, chronic - start, regime[start:], dates[start:], tr,
                            max(warm - start, 0), None if own is None else own[start:])
    return out


# ---------------------------------------------------------------- synthetic years

_SRC = None


def _init():
    global _SRC
    _SRC = synth.source()


def synth_year(args) -> dict:
    seed, configs, kh, leaky = args
    src = _SRC or synth.source()
    raw, staff, truths, info, E = synth.make_year(seed, src)
    y0 = np.maximum(E + info["noise_k"] * info["scale"] * src["resid"], 0.05 * E)
    exc = raw["kwh"].to_numpy(float) - y0
    df, _ = e_run.regularize(engine.to_dataset(raw, staff))
    assert len(df) == len(raw)
    regime = e_run.regimes(df).astype(str)
    dates = df["date"].to_numpy()
    tr = truth_rows(df, exc, info["truths"])
    ts = df["ts"].to_numpy()
    y, temp, occ = df["kwh"].to_numpy(float), df["temp"].to_numpy(float), df["occ"].to_numpy(float)
    rec = dict(seed=seed, test=bench.is_test(seed), truths=[dict(type=t["type"], part=t["part"], start=t["start"],
                                                               kwh=t["kwh"]) for t in tr])
    if leaky:
        z = np.load(bench.YEARS / f"{seed}.npz")
        pred, sigma = z["pred"], z["sigma"]
        found = e_run.findings(df, pred, sigma, None, staff, None, False)[: engine.MAX_ROWS]
        L = leaky_alarms(df, regime, pred, episodes_from_findings(found))
        rec["leaky"] = score(L["alarms"], L["chronic"], regime, dates, tr, 0)
        rec["leaky_h"] = L["h"]
    rec["honest"] = {}
    for name, cfg in configs.items():
        g = honest_grid(ts, y, temp, occ, regime, cfg, kh, tr, dates)
        for key, v in g.items():
            rec["honest"][(name, *key)] = v
    return rec


def run_synth(seeds, configs, kh, leaky, procs) -> list[dict]:
    with Pool(procs, initializer=_init) as pool:
        return list(pool.imap_unordered(synth_year, [(s, configs, kh, leaky) for s in seeds], chunksize=2))


def pick(recs: list[dict], max_false: float = 2.0) -> tuple:
    """Best (config, k, h) on these years: largest avoidable share with ≤ max_false false alarms per year."""
    keys = recs[0]["honest"].keys()
    best = None
    table = []
    for key in keys:
        m = metrics([r["honest"][key] for r in recs])
        table.append((key, m))
        if m["false_per_year"] <= max_false and (best is None or m["avoidable_share"] > best[1]["avoidable_share"]):
            best = (key, m)
    if best is None:  # nothing meets the cap: the fewest false alarms
        best = min(table, key=lambda q: q[1]["false_per_year"])
    return best, table


def cmd_synth(a):
    synth.source()
    seeds = list(range(a.n))
    kh = [(k, h) for k in K_GRID for h in H_GRID]
    t0 = time.time()
    if a.tune:
        train = [s for s in seeds if not bench.is_test(s)][: a.sub]
        if a.base:  # stage 1 already done: start stage 2 from its winner
            c1 = json.loads(a.base)
        else:
            cfgs = {f"r{c['release_days']}_b{c['block_z']}_s{c['support_min']}": c for c in STAGE1}
            recs = run_synth(train, cfgs, kh, False, a.procs)
            (OUT / "early_warning_stage1.pkl").write_bytes(pickle.dumps(recs))
            best, table = pick(recs, a.max_false)
            print(f"stage 1: {len(recs)} train years, {len(cfgs)} settings × {len(kh)} (k, h) in {time.time() - t0:.0f} s")
            by_cfg = {}
            for key, m in table:
                if m["false_per_year"] <= a.max_false and m["avoidable_share"] > by_cfg.get(key[0], (None, {"avoidable_share": -1}))[1]["avoidable_share"]:
                    by_cfg[key[0]] = (key, m)
            for name, (key, m) in sorted(by_cfg.items(), key=lambda kv: -kv[1][1]["avoidable_share"]):
                print(f"  {name:22} k={key[1]} h={key[2]}  {_fmt(m)}", flush=True)
            c1 = cfgs[best[0][0]]
            print("stage 1 winner:", json.dumps(c1), flush=True)
        cfgs2 = {f"w{w}_c{cr}": {**c1, "warmup_days": w, "cell_ridge": cr} for w in (14, 21, 28) for cr in (1.0, 10.0)}
        recs2 = run_synth(train, cfgs2, kh, False, a.procs)
        (OUT / "early_warning_stage2.pkl").write_bytes(pickle.dumps(recs2))
        best2, table2 = pick(recs2, a.max_false)
        for w in cfgs2:
            ms = [(key, m) for key, m in table2 if key[0] == w and m["false_per_year"] <= a.max_false]
            if ms:
                key, m = max(ms, key=lambda q: q[1]["avoidable_share"])
                print(f"  {w:22} k={key[1]} h={key[2]}  {_fmt(m)}", flush=True)
        chosen = {**cfgs2[best2[0][0]], "k": best2[0][1], "h": best2[0][2]}
        print("chosen:", chosen, _fmt(best2[1]))
        (OUT / "early_warning_tuned.json").write_text(json.dumps(dict(chosen=chosen, train=best2[1], n_train=len(train),
                                                                      wall_s=time.time() - t0), indent=1))
        return chosen
    p = {k: F.EW[k] for k in F.EW}
    test = [s for s in seeds if bench.is_test(s)][: a.sub or None]
    # the shipped (k, h) plus lower thresholds: the frontier is reported, never used to choose
    kh_test = [(p["k"], p["h"])] + [(p["k"], h) for h in (10, 15, 20, 25, 30) if h != p["h"]]
    recs = run_synth(test, {"chosen": p}, kh_test, True, a.procs)
    recs.sort(key=lambda r: r["seed"])
    key = ("chosen", p["k"], p["h"])
    out = dict(n_years=len(recs), params=p, leaky=metrics([r["leaky"] for r in recs]),
               honest=metrics([r["honest"][key] for r in recs]), wall_s=time.time() - t0,
               frontier={f"h={h:g}": metrics([r["honest"][("chosen", k, h)] for r in recs]) for k, h in kh_test})
    for name, m in out["frontier"].items():
        print(f"  honest {name:6} {_fmt(m)}")
    # by type and by onset month (cold start: the causal model has seen only the months before)
    rows = []
    for r in recs:
        for t, xl, xh in zip(r["truths"], r["leaky"]["res"], r["honest"][key]["res"]):
            rows.append(dict(type=t["type"], month=int(t["start"][5:7]), kwh=t["kwh"], l_ok=xl[0], h_ok=xh[0],
                             l_lead=xl[1], h_lead=xh[1], l_av=xl[2], h_av=xh[2]))
    t = pd.DataFrame(rows)
    for col in ("type", "month"):
        g = t.groupby(col).agg(n=("kwh", "size"), leaky_alerted=("l_ok", "mean"), honest_alerted=("h_ok", "mean"),
                               leaky_avoid=("l_av", "sum"), honest_avoid=("h_av", "sum"), kwh=("kwh", "sum"))
        g["leaky_avoid"] = g["leaky_avoid"] / g["kwh"]
        g["honest_avoid"] = g["honest_avoid"] / g["kwh"]
        out[f"by_{col}"] = g.drop(columns="kwh").round(3).reset_index().to_dict("records")
        print(g.drop(columns="kwh").round(2).to_string())
    print(f"held-out synthetic: {len(recs)} years in {time.time() - t0:.0f} s")
    print("  leaky  ", _fmt(out["leaky"]))
    print("  honest ", _fmt(out["honest"]))
    (OUT / "early_warning_synth.json").write_text(json.dumps(out, indent=1, default=str))
    (OUT / "early_warning_synth.pkl").write_bytes(pickle.dumps(recs))
    return out


# ---------------------------------------------------------------- BDG2: real meters, planted waste

def _bdg2_raw(b: dict, Y: int, elec: pd.DataFrame, wx: pd.DataFrame, meta: pd.Series) -> pd.DataFrame | None:
    """Same frame as ml/bdg2.select builds, for another calendar year of the same building (None if unusable)."""
    import holidays

    from e360 import ingest

    ts = pd.date_range(f"{Y}-01-01", f"{Y}-12-31 23:00", freq="h")
    s = elec[b["building"]].reindex(ts)
    t = wx[b["site"]].reindex(ts)
    if s.notna().mean() < 0.97 or (s > 0).mean() < 0.97 or t.notna().mean() < 0.9 or s.mean() < 5:
        return None
    from .bdg2 import COUNTRY, _stuck_hours

    if _stuck_hours(s.dropna()) > 48:
        return None
    hol = holidays.country_holidays(COUNTRY.get(meta["timezone"], "US"), years=Y)
    date = ts.normalize()
    work = (ts.day_of_week < 5) & ~pd.Index(date.date).isin(list(hol.keys()))
    h = ts.hour.to_numpy()
    raw = pd.DataFrame({"ts": ts, "date": date, "h": h, "dow": ts.day_of_week, "doy": ts.day_of_year,
                        "part": pd.Series(h).map(ingest.part_of_day).to_numpy(), "work": np.asarray(work),
                        "kwh": s.interpolate(limit=6, limit_direction="both").to_numpy(),
                        "temp": t.interpolate(limit_direction="both").to_numpy(),
                        "occ": np.where(np.asarray(work) & (h >= 8) & (h <= 17), 100.0, 4.0)})
    return raw[raw["kwh"].notna()].reset_index(drop=True)


def bdg2_history() -> dict:
    """{building: previous-year raw frame} for the cached BDG2 buildings whose replay year is 2017."""
    path = OUT / "bdg2_history.pkl"
    if path.exists():
        return pickle.loads(path.read_bytes())
    from . import bdg2

    bs = _bdg2_cached()
    want = [b for b in bs if b["year"] == 2017]
    meta = pd.read_csv(bdg2.DIR / "metadata.csv").set_index("building_id")
    elec = pd.read_csv(bdg2.DIR / "electricity_cleaned.csv", index_col=0, parse_dates=True,
                       usecols=lambda c: c == "timestamp" or c in {b["building"] for b in want})
    wx = pd.read_csv(bdg2.DIR / "weather.csv", parse_dates=["timestamp"]).pivot_table(
        index="timestamp", columns="site_id", values="airTemperature")
    out = {}
    for b in want:
        raw = _bdg2_raw(b, 2016, elec, wx, meta.loc[b["building"]])
        if raw is not None and len(raw) >= 8000:
            out[b["building"]] = raw
    path.write_bytes(pickle.dumps(out))
    return out


def own_mask(df, regime, pred, eps) -> np.ndarray:
    """Days of the building's own (clean-run) findings ± 1 day, and the non-working days of its chronic uplift:
    an alarm there is real but not planted, so it is neither a hit nor a false alarm."""
    f = _old_frame(df, regime, pred)
    d = f["date"].to_numpy()
    m = F.finding_mask(f, [e for e in eps if e["kind"] == "nonwork_uplift"], chronic=True)
    for ep in eps:
        if ep["kind"] != "nonwork_uplift":
            m |= (d >= np.datetime64(ep["start_date"]) - np.timedelta64(1, "D")) & (
                d <= np.datetime64(ep["end_date"]) + np.timedelta64(1, "D"))
    return m


def _bdg2_cached() -> list[dict]:
    return pickle.loads((OUT / "bdg2_buildings.pkl").read_bytes())


def bdg2_building(args) -> list[dict]:
    from . import bdg2

    b, hist, k, p = args
    try:
        df, pred, sigma, found = bdg2._engine(b["raw"], None, False, f"{b['building']}_clean")
    except Exception as e:  # noqa: BLE001
        return [dict(building=b["building"], error=repr(e))]
    own_eps = episodes_from_findings(found)
    E = np.maximum(np.asarray(pred, float), 0.05 * float(df["kwh"].mean()))
    regime = e_run.regimes(df).astype(str)
    own = own_mask(df, regime, pred, own_eps)
    kh = [(p["k"], p["h"])]
    recs = []
    hdf = None
    if hist is not None:
        hdf, _ = e_run.regularize(engine.to_dataset(hist, None))
    for j in range(k):
        rng = np.random.default_rng([zlib.crc32(b["building"].encode()), j])
        y, truths = bdg2.plant(df, E, rng)
        if not truths:
            continue
        exc = y - df["kwh"].to_numpy(float)
        raw2 = df[["ts", "date", "h", "dow", "doy", "part", "work", "kwh", "temp", "occ"]].copy()
        raw2["kwh"] = y
        df2, pred2, _, found2 = bdg2._engine(raw2, None, False, f"{b['building']}_{j}")
        tr = truth_rows(df2, exc, truths)
        dates = df2["date"].to_numpy()
        L = leaky_alarms(df2, regime, pred2, episodes_from_findings(found2))
        rec = dict(building=b["building"], test=b["test"], k=j, truths=[dict(type=t["type"], part=t["part"],
                   start=t["start"], kwh=t["kwh"]) for t in tr],
                   leaky=score(L["alarms"], L["chronic"], regime, dates, tr, 0, own))
        ts, temp, occ = df2["ts"].to_numpy(), df2["temp"].to_numpy(float), df2["occ"].to_numpy(float)
        rec["cold"] = honest_grid(ts, y, temp, occ, regime, p, kh, tr, dates, own)[kh[0]]
        if hdf is not None:
            hr = e_run.regimes(hdf).astype(str)
            start = len(hdf)
            ts2 = np.r_[hdf["ts"].to_numpy(), ts]
            cat = lambda a, b_: np.r_[np.asarray(a, float), np.asarray(b_, float)]  # noqa: E731
            rec["history"] = honest_grid(ts2, cat(hdf["kwh"], y), cat(hdf["temp"], temp), cat(hdf["occ"], occ),
                                         np.r_[hr, regime], p, kh, tr,
                                         np.r_[hdf["date"].to_numpy(), dates], np.r_[np.zeros(start, bool), own],
                                         start)[kh[0]]
        recs.append(rec)
    return recs


def cmd_bdg2(a):
    bs = _bdg2_cached()
    if a.test_only:
        bs = [b for b in bs if b["test"]]
    hist = bdg2_history()
    p = {k: F.EW[k] for k in F.EW}
    t0 = time.time()
    with Pool(a.procs) as pool:
        got = pool.map(bdg2_building, [(b, hist.get(b["building"]), a.k, p) for b in bs], chunksize=1)
    recs = [r for g in got for r in g if "error" not in r]
    out = dict(params=p, buildings=len({r["building"] for r in recs}), wall_s=time.time() - t0)
    for split, sel in (("test", [r for r in recs if r["test"]]), ("all", recs)):
        hs = [r for r in sel if "history" in r]
        out[split] = dict(leaky=metrics([r["leaky"] for r in sel]), honest_cold=metrics([r["cold"] for r in sel]),
                          subset_with_history=dict(buildings=len({r["building"] for r in hs}),
                                                   leaky=metrics([r["leaky"] for r in hs]),
                                                   honest_cold=metrics([r["cold"] for r in hs]),
                                                   honest_history=metrics([r["history"] for r in hs])))
        print(f"== BDG2 {split}: {len(sel)} planted years, {len({r['building'] for r in sel})} buildings")
        for kk, v in out[split].items():
            if kk != "subset_with_history":
                print(f"  {kk:15} {_fmt(v)}")
        sh = out[split]["subset_with_history"]
        print(f"  with a 2016 history ({sh['buildings']} buildings):")
        for kk in ("leaky", "honest_cold", "honest_history"):
            print(f"    {kk:15} {_fmt(sh[kk])}")
    (OUT / "early_warning_bdg2.json").write_text(json.dumps(out, indent=1, default=str))
    (OUT / "early_warning_bdg2.pkl").write_bytes(pickle.dumps(recs))
    return out


# ---------------------------------------------------------------- organizer's file

def cmd_org(a):
    from fastapi.testclient import TestClient

    from backend.main import app, db

    client = TestClient(app)
    files = {k: (k + ".xlsx", Path(f).read_bytes()) for k, f in (("hourly", engine.HOURLY), ("equipment", engine.EQUIPMENT))}
    r = client.post("/api/analyses/upload", data={"building_id": "b_a"}, files=files)
    aid = r.json()["analysis_id"]
    with db() as c:
        m, res = c.execute("select meta,result from analyses where id=?", (aid,)).fetchone()
    an = {**json.loads(m), **json.loads(res)}
    f = F.frame(an)
    regime = f["regime"].to_numpy().astype(str)
    L = leaky_alarms(pd.DataFrame({"ts": f["ts"], "kwh": f["actual"]}), regime, f["baseline"].to_numpy(),
                     an["episodes"])
    t0 = time.time()
    ew = F.early_warning(an)
    secs = time.time() - t0
    rows = []
    for it, ep in zip(ew["items"], an["episodes"]):
        idx, ex = F.episode_hours(f, ep)
        if ep.get("kind") == "nonwork_uplift":
            in_span = L["chronic"][(L["chronic"] >= idx.min()) & (L["chronic"] <= idx.max())]
            la = int(in_span[0]) if len(in_span) else None
        else:
            la = F._first_alarm(idx, regime, L["alarms"])
        start = pd.Timestamp(ep["start_date"])
        l_at = f["ts"].iat[la] if la is not None else None
        rows.append(dict(ep_id=ep["ep_id"], cls=ep.get("cause_class"), start=ep["start_date"], end=ep["end_date"],
                         excess_kwh=round(float(ep["excess_kwh"])),
                         leaky_alarm=str(l_at)[:16] if l_at is not None else None,
                         leaky_lead=round((l_at - start).total_seconds() / 86400, 2) if l_at is not None else None,
                         leaky_avoid=round(float(ex[f["ts"].to_numpy()[idx] >= np.datetime64(l_at + pd.Timedelta(hours=LAG))].sum()))
                         if l_at is not None else 0,
                         honest_alarm=(it["alarm_at"] or "")[:16].replace("T", " ") or None,
                         honest_lead=it["lead_days"], honest_avoid=round(it["avoidable_kwh"]), status=it["status"]))
    t = pd.DataFrame(rows)
    print(t.to_string(index=False))
    print(f"totals: excess {t.excess_kwh.sum()}  leaky avoidable {t.leaky_avoid.sum()}  honest avoidable "
          f"{t.honest_avoid.sum()}; old h={L['h']}; honest false alarms/yr {ew['false_alarms_per_year']}; "
          f"request {secs:.2f} s")
    (OUT / "early_warning_org.json").write_text(json.dumps(dict(rows=rows, honest={k: v for k, v in ew.items()
                                                                                    if k != "items"}, secs=secs,
                                                                old_h=L["h"]), indent=1, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["synth", "bdg2", "org"])
    ap.add_argument("--n", type=int, default=1500)
    ap.add_argument("--sub", type=int, default=0, help="at most this many years (tuning: train years)")
    ap.add_argument("--tune", action="store_true")
    ap.add_argument("--procs", type=int, default=2)
    ap.add_argument("--k", type=int, default=5, help="BDG2: planted years per building")
    ap.add_argument("--test-only", action="store_true")
    ap.add_argument("--max-false", type=float, default=2.0, help="tuning: false alarms per year allowed on train")
    ap.add_argument("--base", help="tuning: JSON settings of the stage-1 winner (skips stage 1)")
    a = ap.parse_args(argv)
    return {"synth": cmd_synth, "bdg2": cmd_bdg2, "org": cmd_org}[a.cmd](a)


if __name__ == "__main__":
    main()
