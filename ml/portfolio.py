"""Portfolio run: the full engine on every selected BDG2 building's real, unmodified meter year.

`ml/bdg2.py` asks "does the engine find waste we planted?". This asks the scaling question instead:
point the same engine at a whole portfolio and see what it does. Per building it runs the path of
`backend/analysis.py::analyze()` minus Excel and the API (`ml/engine.py`): regularize → V2 OOF
baseline (fitted fresh, so the timing is honest) → detect → parts.calibrate → classify (deployed
cause ranker and day-part calibrator in e360/models/) → the 25-row table.

Nothing is planted and nothing is labelled: the findings are the engine's output, not verified waste.
The validated accuracy figures are the planted-waste test in ml/README.md.

Output: web/public/portfolio/bdg2.json (compact; read by web/app/portfolio/page.tsx).

    python -m ml.portfolio --procs 2     # 322 buildings: ~6.6 min with 5 processes on an M4, about twice that with 2
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pickle
import platform
import subprocess
import time
from datetime import date
from multiprocessing import Pool
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ[_v] = "1"

import numpy as np
import pandas as pd

from . import bdg2, engine
from e360 import causes, parts
from e360 import run as e_run

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web/public/portfolio/bdg2.json"
PARTS = ["gecə", "səhər tezdən", "iş saatları", "axşam", "bütün gün", "qeyri-iş günü"]
COUNTRY = {"Europe/London": "GB", "Europe/Dublin": "IE"}  # bdg2.COUNTRY: every other BDG2 site is in the US

# Planted-waste test, BDG2 held-out split, deployed calibrator (synthetic + BDG2). Source: ml/README.md,
# "Real buildings and day-part calibration (server run, 8 Dec 2026)", column "synthetic + BDG2 (deployed)".
VALIDATION = dict(
    source="ml/README.md#real-buildings-and-day-part-calibration-server-run-8-dec-2026",
    split="BDG2 held-out: 65 buildings never used for training, 325 planted years, 975 planted anomalies",
    buildings=65, years=325, anomalies=975,
    recall=0.550, any_part_recall=0.676, kwh30_of_all=0.304, kwh30_of_found=0.552, false_rows_per_year=2.44,
    cause_top1=0.842, synthetic_recall=0.778, synthetic_anomalies=935,
)


def _sha(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:12] if p.exists() else None


def _machine() -> str:
    chip = platform.processor() or platform.machine()
    if platform.system() == "Darwin":
        try:
            chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip() or chip
        except OSError:
            pass
    return f"{chip}, {os.cpu_count()} cores, {platform.system()}"


def _warm():
    """Load both deployed models once per worker, so a building's time is the engine, not unpickling."""
    causes._load()
    parts.load_model()


def _claimed(n: int, found) -> list[float]:
    """Each row's excess with every hour counted once. Rows can overlap in time (two 'bütün gün' rows over the
    same weeks, or one inside the year-long non-working-day row); the larger row claims a shared hour."""
    taken = np.zeros(n, bool)
    out = [0.0] * len(found)
    for i in sorted(range(len(found)), key=lambda i: -found[i].kwh):
        h = np.asarray(found[i].hours, int)
        x = np.asarray(found[i].excess_by_hour, float)
        free = ~taken[h]
        out[i] = float(x[free].sum())
        taken[h] = True
    return out


def one(b: dict) -> dict:
    t0 = time.perf_counter()
    try:
        df, _ = e_run.regularize(engine.to_dataset(b["raw"], None))
        pred, sigma = engine.baseline(df)
        found = e_run.findings(df, pred, sigma, None, None, None, True, occ_estimated=True)[: engine.MAX_ROWS]
    except Exception as e:  # noqa: BLE001 — a building the engine refuses is reported, not fatal
        return dict(id=b["building"], error=repr(e))
    secs = time.perf_counter() - t0
    cache = bdg2.YEARS / f"{b['building']}_clean.npz"
    drift = None
    if cache.exists():  # the baseline fitted now vs the one cached by ml/bdg2.py (determinism check)
        z = np.load(cache)
        drift = float(np.abs(z["pred"] - pred).max())
    total = float(df["kwh"].sum())
    x = float(sum(f.kwh for f in found))
    own = _claimed(len(df), found)
    by_cls: dict[str, list] = {}  # class -> [rows, kWh with each hour counted once]
    by_part: dict[str, list] = {}
    for f, k in zip(found, own):
        c = by_cls.setdefault(f.cls, [0, 0.0])
        c[0] += 1
        c[1] += k
        p = by_part.setdefault(f.part, [0, 0.0])
        p[0] += 1
        p[1] += k
    top = found[0] if found else None
    return dict(
        id=b["building"], site=b["site"], use=b["use"], sub=b["sub"], sqm=b["sqm"], year=b["year"],
        hours=int(len(df)), kwh=total, n=len(found), xr=x, x=sum(own),
        cls=by_cls, parts=by_part, rule_src=sum(f.detail.get("cls_source") == "rules" for f in found),
        top=[top.cls, top.part, str(top.start.date()), str(top.end.date()), top.kwh] if top else None,
        secs=secs, drift=drift, min_row=min((f.kwh for f in found), default=None),
    )


def _q(v, qs=(0, 0.1, 0.25, 0.5, 0.75, 0.9, 1)) -> dict:
    a = np.asarray(v, float)
    return {f"p{int(q * 100)}": round(float(np.quantile(a, q)), 2) for q in qs} | {"mean": round(float(a.mean()), 2)}


def summarize(recs: list[dict], errors: list[dict], wall: float, procs: int, load_s: float) -> dict:
    pct = np.array([r["x"] / r["kwh"] * 100 for r in recs])  # each hour counted once (the headline)
    pct_rows = np.array([r["xr"] / r["kwh"] * 100 for r in recs])  # sum of table rows
    secs = np.array([r["secs"] for r in recs])
    width = 1.0 if np.quantile(pct, 0.9) <= 16 else 2.0
    top_edge = width * 15
    edges = np.r_[np.arange(0, top_edge, width), np.inf]
    hist = [dict(lo=float(lo), hi=None if not np.isfinite(hi) else float(hi), n=int(((pct >= lo) & (pct < hi)).sum()))
            for lo, hi in zip(edges[:-1], edges[1:])]
    cls_tot: dict[str, list] = {}
    for r in recs:
        for c, (n, k) in r["cls"].items():
            t = cls_tot.setdefault(c, [0, 0.0, 0])
            t[0] += n
            t[1] += k
            t[2] += 1
    part_tot = {p: [0, 0.0, 0] for p in PARTS}
    for r in recs:
        for p, (n, k) in r["parts"].items():
            t = part_tot.setdefault(p, [0, 0.0, 0])
            t[0] += n
            t[1] += k
            t[2] += 1
    sites = pd.DataFrame([dict(site=r["site"], country=r["country"], pct=r["x"] / r["kwh"] * 100) for r in recs])
    by_site = (sites.groupby(["site", "country"]).pct.agg(["size", "median"]).reset_index()
               .sort_values("site").to_dict("records"))
    by_use = {u: dict(buildings=int(len(g)), median_pct=round(float(np.median(g)), 2))
              for u, g in pd.Series(pct).groupby([r["use"] for r in recs])}
    excess = sum(r["x"] for r in recs)
    excess_rows = sum(r["xr"] for r in recs)
    total = sum(r["kwh"] for r in recs)
    drift = [r["drift"] for r in recs if r["drift"] is not None]
    return dict(
        buildings=len(recs), failed=len(errors), sites=int(sites.site.nunique()),
        countries={c: int(n) for c, n in sites.country.value_counts().items()},
        uses={u: v["buildings"] for u, v in by_use.items()},
        meter_hours=int(sum(r["hours"] for r in recs)), total_kwh=round(total), excess_kwh=round(excess),
        excess_kwh_rows=round(excess_rows), excess_pct_of_use=round(excess / total * 100, 2),
        rows_over_unique=round(excess_rows / max(excess, 1), 3),
        buildings_with_overlap=int(sum(r["xr"] - r["x"] > 0.01 * r["xr"] for r in recs)),
        findings=int(sum(r["n"] for r in recs)), findings_per_building=_q([r["n"] for r in recs]),
        zero_findings=int(sum(r["n"] == 0 for r in recs)), table_full=int(sum(r["n"] >= engine.MAX_ROWS for r in recs)),
        cause_label_from_rules=round(sum(r["rule_src"] for r in recs) / max(sum(r["n"] for r in recs), 1), 3),
        excess_pct=_q(pct), excess_pct_rows=_q(pct_rows), hist=hist, hist_width=width,
        secs=dict(median=round(float(np.median(secs)), 2), p90=round(float(np.quantile(secs, 0.9)), 2),
                  min=round(float(secs.min()), 2), max=round(float(secs.max()), 2), cpu_total=round(float(secs.sum()), 1)),
        wall_s=round(wall, 1), procs=procs, model_load_s=round(load_s, 2), machine=_machine(),
        causes=sorted([dict(code=c, n=t[0], kwh=round(t[1]), buildings=t[2]) for c, t in cls_tot.items()], key=lambda d: -d["kwh"]),
        parts=[dict(part=p, n=t[0], kwh=round(t[1]), buildings=t[2]) for p, t in part_tot.items()],
        by_use=by_use,
        by_site=[dict(site=d["site"], country=d["country"], buildings=int(d["size"]), median_pct=round(float(d["median"]), 2)) for d in by_site],
        baseline_cache_max_drift_kwh=float(max(drift)) if drift else None, baseline_cache_checked=len(drift),
    )


def compact(r: dict) -> dict:
    """One building in the published JSON (short keys, rounded)."""
    cls = sorted(r["cls"].items(), key=lambda kv: -kv[1][1])[:3]
    return dict(
        id=r["id"], site=r["site"], cc=r["country"], use=r["use"], sub=r["sub"],
        sqm=round(r["sqm"]) if r["sqm"] else None, year=r["year"], hours=r["hours"], kwh=round(r["kwh"]),
        n=r["n"], x=round(r["x"]), xr=round(r["xr"]), pct=round(r["x"] / r["kwh"] * 100, 2),
        causes=[[c, n, round(k)] for c, (n, k) in cls],
        parts={p: [n, round(k)] for p, (n, k) in r["parts"].items()},
        top=[*r["top"][:4], round(r["top"][4])] if r["top"] else None,
        secs=round(r["secs"], 2),
    )


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--procs", type=int, default=2, help="worker processes (capped at 5)")
    ap.add_argument("--n", type=int, default=0, help="first n buildings only (0 = all)")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    procs = min(a.procs, 5)
    cached = bdg2.synth.CACHE / "bdg2_buildings.pkl"
    # The selection of `ml.bdg2 run --n 400 --per-site 25` (322 buildings; every candidate that passes).
    # Read the cache as is: select(400, ...) would rebuild it because it holds fewer than 400.
    bs = pickle.loads(cached.read_bytes()) if cached.exists() else bdg2.select(400, 25)
    if a.n:
        bs = bs[: a.n]
    meta = pd.read_csv(bdg2.DIR / "metadata.csv", usecols=["building_id", "timezone"]).set_index("building_id")["timezone"]
    print(f"{len(bs)} buildings, {len({b['site'] for b in bs})} sites, {procs} processes")
    t = time.perf_counter()
    _warm()
    load_s = time.perf_counter() - t
    t0 = time.perf_counter()
    with Pool(procs, initializer=_warm) as pool:
        got = []
        for i, r in enumerate(pool.imap(one, bs, chunksize=1)):
            got.append(r)
            if (i + 1) % 25 == 0:
                print(f"  {i + 1}/{len(bs)}  {time.perf_counter() - t0:.0f} s", flush=True)
    wall = time.perf_counter() - t0
    recs = [r for r in got if "error" not in r]
    errors = [r for r in got if "error" in r]
    for r in recs:
        r["country"] = COUNTRY.get(meta.get(r["id"], ""), "US")
    s = summarize(recs, errors, wall, procs, load_s)
    out = dict(
        version=1,
        generated=str(date.today()),
        title="Energy360 on Building Data Genome 2: every selected building, real meter, no planted waste",
        source=dict(
            name="Building Data Genome 2 (BDG2)",
            cite="Miller, C. et al. The Building Data Genome Project 2, energy meter data from the ASHRAE Great Energy "
                 "Predictor III competition. Scientific Data 7, 368 (2020). doi:10.1038/s41597-020-00712-x",
            url="https://github.com/buds-lab/building-data-genome-project-2",
            license="CC BY-SA 4.0",
            selection="ml/bdg2.py select(): office and education buildings with electricity, one year (2017, else 2016) "
                      "with >= 97 % of hours present, mean >= 5 kWh/h, no meter stuck > 48 h, site air temperature; "
                      "at most 25 buildings per site",
        ),
        engine=dict(
            path="ml/engine.py = backend/analysis.py::analyze() minus Excel and the API: regularize -> V2 OOF baseline "
                 "(fitted fresh per building) -> detect -> parts.calibrate -> classify -> first 25 rows",
            thresholds="e360/detect.py DEFAULTS (untuned)", equipment=None,
            occupancy="schedule proxy (workdays 08-17), as analyze() does for files without occupancy; shoulder-hour check off",
            cause_model=_sha(causes.MODEL_PATH), part_model=_sha(parts.MODEL_PATH), max_rows=engine.MAX_ROWS,
        ),
        notes=[
            "These are public research buildings (universities and offices in the US, the UK and Ireland) from BDG2, "
            "not SOCAR buildings. Their meter years are used as published: nothing was added or removed.",
            "No one has labelled the real waste in these buildings. The findings, excess kWh and causes below are the "
            "engine's output, not verified waste; some of it may be legitimate use the engine cannot know about "
            "(events, term dates, new equipment).",
            "The validated accuracy figures come from the planted-waste test in ml/README.md (validation below): waste "
            "of known size is added to 65 held-out real buildings and the engine is scored on finding it.",
            "Excess kWh ('x', 'pct', excess_kwh) counts each hour once. The engine's table rows can overlap in time "
            "(several 'bütün gün' rows over the same weeks, or a 'bütün gün' row inside the year-long non-working-day "
            "row), so the plain sum of rows ('xr', excess_kwh_rows) counts some hours twice and is higher. Cause and "
            "part-of-day kWh are split the same way: a shared hour goes to the larger row.",
            "Timing: one building = regularize + baseline fit + detection + calibration + cause ranking, measured "
            "in a worker process with the models already loaded, " + f"{procs} buildings at a time on {s['machine']}.",
            "Parts of day follow each building's local clock; workdays are Mon-Fri minus national holidays (US, GB, IE).",
        ],
        validation=VALIDATION,
        summary=s,
        errors=errors,
        buildings=[compact(r) for r in sorted(recs, key=lambda r: r["id"])],
    )
    path = Path(a.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(out, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    path.write_text(text)
    print(f"wrote {path} ({len(text) / 1024:.0f} KB)")
    print(json.dumps({k: v for k, v in s.items() if k not in ("by_site", "hist")}, ensure_ascii=False, indent=1))
    return out


if __name__ == "__main__":
    main()
