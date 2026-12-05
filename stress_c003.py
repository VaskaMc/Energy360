"""Reproducible A-building stress test. No changes to production models."""

import csv
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import detector_v2 as d
from detector_v2 import lr, er

ROOT = Path(__file__).resolve().parent
H = lr.ONE_HOUR


def suites(t, seed):
    rng = random.Random(seed)
    # One event per disjoint six-day block. Twenty-four events per family.
    kinds = [
        ("peak", 1, 60),
        ("weak", 16, 8),
        ("overnight", 6, 22),
        ("medium", 4, 30),
        ("short", 2, 15),
    ]
    for batch in range(12):
        events = kinds * 2
        rng.shuffle(events)
        delta = np.zeros(len(t))
        truth = []
        for j, (kind, n, power) in enumerate(events):
            i = (6 * j + rng.randrange(5)) * 24 + (
                22 if kind == "overnight" else rng.randrange(24)
            )
            level = round(power * rng.uniform(0.75, 1.25), 2)
            assert not delta[i : i + n].any() and i + n < len(t)
            delta[i : i + n] = level
            truth.append(
                er.HourlyEpisode(t[i], t[i] + n * H, n * level, kind, "stress")
            )
        yield batch, delta, truth, events


def run(path):
    data = lr.read_workbook(path)
    cal = er.load_offday_calendar(path)
    t = [r.time for r in data]
    y, temp, occ = np.array(
        [(r.kwh, r.temperature, r.occupancy) for r in data], float
    ).T
    reg = np.array([r.regime for r in data])
    off = reg == "Qeyri-iş günü"
    hours = np.array([v.hour for v in t])
    X = d.build_design_matrix(reg, hours, temp, occ)
    days = np.arange(len(t)) // 24
    pred, sigma = d.run_oof_12m(t, y, reg, hours, days, X)
    blocks, _, _ = d.detect_and_cluster(t, y - pred, sigma, is_offday=cal, max_rows=24)
    vec = np.zeros_like(y)
    used = np.zeros(len(y), bool)
    for b in blocks:
        for ep in b["sub_eps"]:
            i = t.index(ep.start)
            sl = slice(i, i + len(ep.weights))
            assert not used[sl].any()
            used[sl] = True
            vec[sl] = ep.weights
    chronic = d.measure_chronic_offday(
        t, y, np.where(off, "Qeyri-iş günü", "İş günü"), temp, occ, hours
    )["net_kwh"]
    print(
        "top24, chronic, shared positive hours, offday mass, adjusted",
        vec.sum(),
        chronic,
        np.sum(off & (vec > 0)),
        vec[off].sum(),
        vec.sum() + max(0, chronic - vec[off].sum()),
    )
    night = np.median(y[~off & (hours < 6)])
    evening = ~off & np.isin(hours, [18, 19])
    idle = np.maximum(y[off] - night, 0).sum()
    late = np.maximum(y[evening] - night, 0).sum()
    from scenario import excel_rows

    equipment = {k: v for k, v, _ in excel_rows(Path(sys.argv[2]), 5)}
    assert abs(equipment["CƏMİ"] - y.sum()) < 0.01
    hvac = (
        0.10 * equipment["Mərkəzi çiller və VRF soyutma"]
        + 0.08 * equipment["AHU ventilyasiyası və VAV"]
    )
    expert = 0.9 * (0.70 * idle + 0.65 * late + hvac)
    print(
        "expert schedule, energy, percent, AZN",
        night,
        idle,
        late,
        expert,
        100 * expert / y.sum(),
        0.125 * expert,
    )
    print("expert evening overlap with top 24 (not additive)", vec[evening].sum())
    benchmark(data, t, y, reg, hours, X, days, cal, 20261205, "stress_c003")
    # Independent synthetic building with no faults before injection.
    normal = (
        37
        + 0.24 * occ
        + 1.5 * np.maximum(temp - 20, 0)
        + 0.65 * np.maximum(12 - temp, 0)
    )
    normal += np.random.default_rng(1071).normal(0, 2, len(y))
    clean = [
        lr.Reading(r.time, float(v), r.regime, r.temperature, r.occupancy)
        for r, v in zip(data, normal)
    ]
    benchmark(clean, t, normal, reg, hours, X, days, cal, 871231, "stress_clean_c003")


def benchmark(data, t, y, reg, hours, X, days, cal, seed, filename):
    print(filename)
    cut, p, s = d.run_causal_nov_dec(t, y, reg, hours, days, X)
    c = t.index(lr.CALIBRATION_START)
    mat = lr.design(data)
    legacy = np.maximum(0, mat @ lr.huber_fit(mat[:c], y[:c]))
    ridge = X @ np.linalg.solve(X[:c].T @ X[:c] + np.eye(X.shape[1]), X[:c].T @ y[:c])
    models = {"V2": (y[cut:] - p, s)}
    for name, base in [
        ("Median", lr.median_baseline(data, c)),
        ("Huber", legacy),
        ("Ridge", ridge),
    ]:
        res = y - base
        q = {
            r: max(0, np.quantile(res[c:cut][reg[c:cut] == r], lr.QUANTILE))
            for r in lr.REGIMES
        }
        models[name] = (res[cut:], np.array([q[r] for r in reg[cut:]]))
    te = t[cut:]
    records = []
    for name, (res, threshold) in models.items():

        def detect(signal):
            if name == "V2":
                clusters, _, _ = d.detect_and_cluster(
                    te, signal, threshold, is_offday=cal
                )
                return [
                    er.TableRow(
                        j, b["sd"], b["ed"], b["pod"], round(b["ekwh"], 2), name, "test"
                    )
                    for j, b in enumerate(clusters, 1)
                ]
            events, _ = lr.detect(signal, threshold)
            return er.episodes_to_table_rows(
                [
                    er.HourlyEpisode(
                        te[e.start], te[0] + e.end * H, e.energy, name, "test"
                    )
                    for e in events
                ],
                cal,
            )

        native = detect(res)
        totals = Counter()
        for batch, delta, truth, events in suites(te, seed):
            rows = detect(res + delta)
            score = er.evaluate_table(rows, truth, is_offday=cal)
            control = er.evaluate_table(native, truth, is_offday=cal)
            assert len(rows) <= 25
            totals.update(
                valid=score.valid_findings,
                bonus=score.energy_bonus_findings,
                unmatched=score.unmatched_rows,
                submitted=len(rows),
                control=control.valid_findings,
            )
            for ep, case, detail, prior in zip(
                truth, events, score.details, control.details, strict=True
            ):
                records.append(
                    [
                        name,
                        batch,
                        case[0],
                        ep.start,
                        ep.hours,
                        round(ep.excess_kwh, 2),
                        detail["status"],
                        prior["status"],
                    ]
                )
        print(
            name,
            "MAE",
            round(np.abs(res).mean(), 3),
            "native",
            len(native),
            dict(totals),
        )
    with (ROOT / (filename + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "model",
                "batch",
                "family",
                "start",
                "hours",
                "added_kwh",
                "status",
                "before_injection",
            ]
        )
        writer.writerows(records)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
