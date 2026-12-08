"""Plain sentences for every finding the engine produces on held-out data (the plan's template-coverage check).

    python -m ml.check_plain_bench --procs 2

Runs the engine (cached baselines, the deployed cause and day-part models) on the 300 held-out synthetic years and
the 65 held-out real BDG2 buildings' unmodified meters, turns every finding into the stored episode shape and checks
backend.plain on it with backend.check_plain.check: complete sentences, no unfilled value, no jargon.
"""
from __future__ import annotations

import argparse
import collections
from multiprocessing import Pool

import numpy as np

from . import bdg2, bench, engine, synth

_SRC = None


def _init():
    global _SRC
    _SRC = synth.source()


def _episode(f) -> dict:
    return dict(start_date=str(f.start.date()), end_date=str(f.end.date()), part_of_day=f.part, cause_class=f.cls,
                cause=f.cause, evidence=f.evidence, causes=f.causes, confidence=f.confidence, signal_z=float(f.z),
                kind=f.kind, excess_kwh=float(f.kwh), peer_hours=[], reference_hour=None)


def _check(eps: list[dict]) -> list[tuple]:
    from backend.check_plain import check
    from backend.plain import plain

    out = []
    for e in eps:
        try:
            p = plain(e)
            check(e, p)
            out.append(("ok", e["cause_class"], p["pct"] is not None, bool(p["also"])))
        except Exception as exc:  # noqa: BLE001 — reported, not raised
            out.append(("fail", e["cause_class"], repr(exc)[:300], e.get("evidence", "")[:200]))
    return out


def synth_year(seed: int):
    raw, staff, _, _, _ = synth.make_year(seed, _SRC)
    z = np.load(bench.YEARS / f"{seed}.npz")
    _, _, _, found = engine.run(raw, staff, None, z["pred"], z["sigma"], True)
    return _check([_episode(f) for f in found])


def real_building(b: dict):
    _, _, _, found = bdg2._engine(b["raw"], None, True, f"{b['building']}_clean")
    return _check([_episode(f) for f in found])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--procs", type=int, default=2)
    a = ap.parse_args(argv)
    seeds = [s for s in range(1500) if bench.is_test(s)]
    buildings = [b for b in bdg2.select(10**6, 25) if b["test"]]
    with Pool(a.procs, initializer=_init) as pool:
        res = {"synthetic": [r for g in pool.imap_unordered(synth_year, seeds, chunksize=4) for r in g],
               "real": [r for g in pool.imap_unordered(real_building, buildings, chunksize=1) for r in g]}
    bad = 0
    for name, rows in res.items():
        ok = [r for r in rows if r[0] == "ok"]
        fails = [r for r in rows if r[0] == "fail"]
        bad += len(fails)
        cls = collections.Counter(r[1] for r in ok)
        print(f"{name}: {len(rows)} findings, {len(fails)} failed; with a size in the sentence {sum(r[2] for r in ok)}; "
              f"two causes named {sum(r[3] for r in ok)}; classes {len(cls)}")
        for r in fails[:5]:
            print("   FAIL", r[1:])
    print("PASS" if not bad else f"FAIL ({bad})")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
