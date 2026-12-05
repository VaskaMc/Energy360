"""Conservative hybrid. Keep V2 when boundary support is weak."""

import csv
import sys
from datetime import datetime
from pathlib import Path
from collections import Counter
import numpy as np
from check_v3 import holdout, score, active, consolidate, lr, d, er, H


def hybrid(t, signal, sigma, cal, v2, v3):
    result = list(v2)
    review = []
    for proposal in v3:
        if any(proposal is b for b in v2):
            continue
        i, j = proposal["s"], proposal["e"]
        old = [b for b in v2 if b["s"] < j and b["e"] > i]
        if not old:
            continue
        span = signal[i:j]
        level = proposal["ekwh"] / (j - i)
        support = float(
            np.mean(np.abs(span - level) <= np.maximum(0.55 * level, sigma[i:j]))
        )
        # Require both ends to be measured and at least half the interval already flagged.
        if (
            support < 0.8
            or min(span[0], span[-1]) < 0.55 * level
            or len(active(old)) < (j - i) * 0.5
            or len(active(old)) == j - i
        ):
            review.append((i, j, support))
            continue
        result = [b for b in result if b not in old] + [proposal]
    return sorted(result, key=lambda b: b["s"]), review


def run(path):
    data = [r for r in lr.read_workbook(path) if r.time.month < 10]
    cal = er.load_offday_calendar(path)
    times = [r.time for r in data]
    y, temp, occ = np.array(
        [(r.kwh, r.temperature, r.occupancy) for r in data], float
    ).T
    reg = np.array([r.regime for r in data])
    hours = np.array([t.hour for t in times])
    X = d.build_design_matrix(reg, hours, temp, occ)
    synthetic = (
        40
        + 0.21 * occ
        + 1.8 * np.maximum(temp - 21, 0)
        + np.random.default_rng(8207).normal(0, 2.6, len(y))
    )
    records = []
    for label, values, seed in [("A", y, 51091), ("synthetic", synthetic, 881210)]:
        cut, p, sig = d.run_causal_nov_dec(
            times, values, reg, hours, np.arange(len(y)) // 24, X, datetime(2025, 8, 1)
        )
        t = times[cut:]

        def detect(signal):
            v2 = d.detect_and_cluster(t, signal, sig, is_offday=cal)[0]
            v3 = consolidate(t, signal, sig, cal, v2)
            v4, review = hybrid(t, signal, sig, cal, v2, v3)
            return [v2, v3, v4], len(review)

        base, _ = detect(values[cut:] - p)
        counts = [Counter() for _ in base]
        for batch, delta, truth, _ in holdout(t, seed):
            variants, review = detect(values[cut:] - p + delta)
            expected = {t[i] for i in np.flatnonzero(delta)}
            for idx, blocks in enumerate(variants):
                scored = score(blocks, truth, cal)
                prior = score(base[idx], truth, cal)
                found = active(blocks)
                new = found - active(base[idx])
                row = dict(
                    valid=scored.valid_findings,
                    bonus=scored.energy_bonus_findings,
                    fresh=sum(
                        a["status"].startswith("valid")
                        and not b["status"].startswith("valid")
                        for a, b in zip(scored.details, prior.details)
                    ),
                    weak=sum(
                        a["status"].startswith("valid") and e.cause == "weak"
                        for a, e in zip(scored.details, truth)
                    ),
                    hit=len(found & expected),
                    possible=len(expected),
                    extra=len(new - expected),
                    review=review if idx == 2 else 0,
                )
                counts[idx].update(row)
                records.append(
                    dict(background=label, batch=batch, version=idx + 2, **row)
                )
        for idx, c in enumerate(counts):
            print(label, idx + 2, dict(c))
    with (
        Path(__file__)
        .with_suffix(".csv")
        .open("w", encoding="utf-8-sig", newline="") as f
    ):
        writer = csv.DictWriter(f, fieldnames=records[0])
        writer.writeheader()
        writer.writerows(records)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
