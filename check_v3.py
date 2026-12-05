"""Compare fixed detectors on development and unseen injections, using identical inputs."""

import csv
import sys
from pathlib import Path
from collections import Counter
import numpy as np
from stress_c003 import suites, lr, d, er, H
from detector_v3 import consolidate


def holdout(t, seed):
    rng = np.random.default_rng(seed)
    for batch in range(12):
        delta = np.zeros(len(t))
        truth = []
        for j in range(10):
            kind, n, level = [
                ("weak", int(rng.integers(11, 23)), rng.uniform(5, 12)),
                ("peak", 1, rng.uniform(35, 85)),
                ("short", 2, rng.uniform(10, 24)),
                ("medium", int(rng.integers(3, 8)), rng.uniform(18, 40)),
                ("overnight", int(rng.integers(5, 10)), rng.uniform(13, 28)),
            ][j % 5]
            i = int(
                (j * 6 + rng.integers(0, 5)) * 24
                + (22 if kind == "overnight" else rng.integers(24))
            )
            values = level * rng.uniform(0.8, 1.2, n)
            delta[i : i + n] = values
            truth.append(
                er.HourlyEpisode(
                    t[i], t[i] + n * H, float(values.sum()), kind, weights=tuple(values)
                )
            )
        yield batch, delta, truth, None


def score(blocks, truth, cal):
    rows = [
        er.TableRow(
            i, b["sd"], b["ed"], b["pod"], round(b["ekwh"], 2), "candidate", "test"
        )
        for i, b in enumerate(blocks, 1)
    ]
    assert len(rows) <= 25
    return er.evaluate_table(rows, truth, is_offday=cal)


def active(blocks):
    return {
        e.start + i * H for b in blocks for e in b["sub_eps"] for i in range(e.hours)
    }


def compare(path):
    data = lr.read_workbook(path)
    cal = er.load_offday_calendar(path)
    times = [r.time for r in data]
    y, temp, occ = np.array(
        [(r.kwh, r.temperature, r.occupancy) for r in data], float
    ).T
    reg = np.array([r.regime for r in data])
    hours = np.array([t.hour for t in times])
    X = d.build_design_matrix(reg, hours, temp, occ)
    normal = (
        45 + 0.18 * occ + 2 * np.maximum(temp - 22, 0) + 0.9 * np.maximum(15 - temp, 0)
    )
    normal += np.random.default_rng(7718).normal(0, 2.4, len(y))
    records = []
    for label, values, seed, gen in [
        ("dev", y, 20261205, suites),
        ("new", y, 641992, holdout),
        ("clean", normal, 157732, holdout),
        ("final_A", y, 903715, holdout),
        ("final_B", normal, 218451, holdout),
    ]:
        cut, p, sig = d.run_causal_nov_dec(
            times, values, reg, hours, np.arange(len(y)) // 24, X
        )
        te = times[cut:]
        residual = values[cut:] - p

        def detect(signal):
            blocks = d.detect_and_cluster(te, signal, sig, is_offday=cal)[0]
            return [blocks, consolidate(te, signal, sig, cal, blocks)]

        native = detect(residual)
        totals = [Counter(), Counter()]
        for batch, delta, truth, _ in gen(te, seed):
            for m, blocks in enumerate(detect(residual + delta)):
                scored = score(blocks, truth, cal)
                prior = score(native[m], truth, cal)
                hours_found = active(blocks)
                totals[m].update(
                    valid=scored.valid_findings,
                    bonus=scored.energy_bonus_findings,
                    unmatched=scored.unmatched_rows,
                    rows=len(blocks),
                )
                for ep, row, prev in zip(
                    truth, scored.details, prior.details, strict=True
                ):
                    overlap = sum(
                        ep.start + i * H in hours_found for i in range(ep.hours)
                    )
                    ok = row["status"].startswith("valid")
                    if ok and not prev["status"].startswith("valid"):
                        totals[m]["new_match"] += 1
                    if ep.cause == "weak":
                        totals[m].update(
                            weak=int(ok), weak_hours=overlap, possible=ep.hours
                        )
                    records.append(
                        [
                            label,
                            batch,
                            m + 2,
                            ep.start,
                            ep.cause,
                            ep.hours,
                            overlap,
                            row["status"],
                            prev["status"],
                        ]
                    )
        for i, total in enumerate(totals):
            print(label, i + 2, len(native[i]), dict(total))
    with (
        Path(__file__)
        .with_suffix(".csv")
        .open("w", encoding="utf-8-sig", newline="") as f
    ):
        writer = csv.writer(f)
        writer.writerow(
            "dataset batch version start family duration covered_hours status control".split()
        )
        writer.writerows(records)


if __name__ == "__main__":
    compare(Path(sys.argv[1]))
