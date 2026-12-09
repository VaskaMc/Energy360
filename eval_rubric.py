"""Official Energy360 hackathon rubric evaluator and table exporter."""

from __future__ import annotations

import argparse
import math
import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterable, Sequence

OFFICIAL_PARTS_OF_DAY = (
    "gecə",
    "səhər tezdən",
    "iş saatları",
    "axşam",
    "bütün gün",
    "qeyri-iş günü",
)
CLOCK_BANDS = ("gecə", "səhər tezdən", "iş saatları", "axşam")
OFFICIAL_COLUMNS = (
    "№",
    "Başlanğıc tarixi",
    "Son tarix",
    "Günün hissəsi",
    "Artıq istehlak, kVt·saat",
    "Ehtimal olunan səbəb",
    "Sübut (qısa)",
)
MAX_ROWS = 25
DURATION_RATIO_LIMIT = 2.0
ENERGY_TOLERANCE = 0.30
ONE_HOUR = timedelta(hours=1)

# 2025 public/administrative holidays falling on weekdays in the Energy360 dataset.
AZ_2025_WEEKDAY_HOLIDAYS = frozenset(
    {
        "2025-01-01",
        "2025-01-02",
        "2025-01-03",
        "2025-01-20",
        "2025-03-10",
        "2025-03-20",
        "2025-03-21",
        "2025-03-24",
        "2025-03-25",
        "2025-03-26",
        "2025-03-31",
        "2025-04-01",
        "2025-05-09",
        "2025-05-28",
        "2025-06-06",
        "2025-06-09",
        "2025-06-16",
        "2025-06-26",
        "2025-11-10",
        "2025-11-11",
        "2025-12-31",
    }
)

# Synthetic benchmark scenarios from local_run.py: (start_iso, hours, extra_kwh_per_hour).
BENCHMARK_SCENARIOS_V1 = (
    ("2025-11-03T02:00", 4, 25.0),
    ("2025-11-06T09:00", 3, 40.0),
    ("2025-11-09T13:00", 5, 18.0),
    ("2025-11-15T00:00", 4, 10.0),
    ("2025-11-24T19:00", 6, 22.0),
    ("2025-12-06T12:00", 1, 60.0),
    ("2025-12-10T11:00", 5, 8.0),
    ("2025-12-17T23:00", 5, 35.0),
    ("2025-12-22T06:00", 2, 15.0),
    ("2025-12-28T16:00", 7, 28.0),
)


@dataclass(frozen=True)
class HourlyEpisode:
    start: datetime
    end: datetime  # exclusive
    excess_kwh: float
    cause: str = ""
    evidence: str = "auto"
    weights: tuple[float, ...] | None = None

    @property
    def hours(self) -> int:
        delta = self.end - self.start
        if delta <= timedelta(0) or delta.total_seconds() % 3600 != 0:
            raise ValueError(f"Episode must span a positive integer number of hours: {self}")
        return int(delta.total_seconds() // 3600)


@dataclass(frozen=True)
class TableRow:
    row_no: int
    start_date: date
    end_date: date
    part_of_day: str
    excess_kwh: float
    cause: str
    evidence: str


@dataclass(frozen=True)
class EvalSummary:
    mode: str
    submitted_rows: int
    evaluated_rows: int
    overflow_rows: int
    missing_evidence_rows: int
    invalid_format_rows: int
    unmatched_rows: int
    duplicate_or_split_rows: int
    truth_count: int
    valid_findings: int
    energy_bonus_findings: int
    wrong_part_of_day: int
    exceeded_duration_limit: int
    details: tuple[dict, ...]


def default_is_offday(day: date) -> bool:
    return day.weekday() >= 5 or day.isoformat() in AZ_2025_WEEKDAY_HOLIDAYS


def load_offday_calendar(workbook_path: Path) -> Callable[[date], bool]:
    from openpyxl import load_workbook

    wb = load_workbook(workbook_path, read_only=True, data_only=True)
    offdays: dict[date, bool] = {}
    try:
        ws = wb.active
        for row in ws.iter_rows(min_row=11, values_only=True):
            if not row or row[0] is None:
                continue
            d_val = row[0] if isinstance(row[0], date) else date.fromisoformat(str(row[0])[:10])
            offdays[d_val] = str(row[3]).strip() == "Qeyri-iş günü"
    finally:
        wb.close()
    return lambda d: offdays.get(d, d.weekday() >= 5)


def hour_band(hour: int) -> str:
    if hour in (23, 0, 1, 2, 3, 4):
        return "gecə"
    if hour in (5, 6, 7):
        return "səhər tezdən"
    if 8 <= hour <= 17:
        return "iş saatları"
    if 18 <= hour <= 22:
        return "axşam"
    raise ValueError(f"Invalid hour: {hour}")


def _active_hours(start_dt: datetime, end_dt_exclusive: datetime) -> list[datetime]:
    delta = end_dt_exclusive - start_dt
    if delta <= timedelta(0) or delta.total_seconds() % 3600 != 0:
        raise ValueError(f"Invalid hourly interval: {start_dt} .. {end_dt_exclusive}")
    n_hours = int(delta.total_seconds() // 3600)
    return [start_dt + k * ONE_HOUR for k in range(n_hours)]


def classify_part_of_day(
    start_dt: datetime,
    end_dt_exclusive: datetime,
    is_offday: Callable[[date], bool] = default_is_offday,
    hourly_weights: Sequence[float] | None = None,
) -> str:
    hrs = _active_hours(start_dt, end_dt_exclusive)
    if all(is_offday(h.date()) for h in hrs):
        return "qeyri-iş günü"

    weights = list(hourly_weights) if hourly_weights is not None else [1.0] * len(hrs)
    if len(weights) != len(hrs):
        raise ValueError("hourly_weights length must match episode hours")
    weights = [max(0.0, float(w)) for w in weights]
    if sum(weights) <= 0:
        weights = [1.0] * len(hrs)

    by_day_count: dict[date, int] = {}
    band_weights = {b: 0.0 for b in CLOCK_BANDS}
    for h, w in zip(hrs, weights):
        by_day_count[h.date()] = by_day_count.get(h.date(), 0) + 1
        band_weights[hour_band(h.hour)] += w

    total_w = sum(band_weights.values())
    all_four_active = len(hrs) >= 18 and all(band_weights[b] / total_w >= 0.10 for b in CLOCK_BANDS)
    if max(by_day_count.values()) >= 16 or all_four_active:
        return "bütün gün"

    first_band = hour_band(hrs[0].hour)
    return max(CLOCK_BANDS, key=lambda b: (band_weights[b], b == first_band))


def episode_to_table_fields(
    episode: HourlyEpisode,
    is_offday: Callable[[date], bool] = default_is_offday,
) -> tuple[date, date, str]:
    hrs = _active_hours(episode.start, episode.end)
    pod = classify_part_of_day(episode.start, episode.end, is_offday, episode.weights)
    return hrs[0].date(), hrs[-1].date(), pod


def episodes_to_table_rows(
    episodes: Sequence[HourlyEpisode],
    is_offday: Callable[[date], bool] = default_is_offday,
) -> list[TableRow]:
    rows: list[TableRow] = []
    for idx, ep in enumerate(episodes[:MAX_ROWS], 1):
        sd, ed, pod = episode_to_table_fields(ep, is_offday)
        rows.append(
            TableRow(
                row_no=idx,
                start_date=sd,
                end_date=ed,
                part_of_day=pod,
                excess_kwh=round(ep.excess_kwh, 2),
                cause=ep.cause,
                evidence=ep.evidence,
            )
        )
    return rows


def write_official_csv(path: Path, rows: Sequence[TableRow]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(OFFICIAL_COLUMNS)
        for r in rows[:MAX_ROWS]:
            writer.writerow(
                (
                    r.row_no,
                    r.start_date.isoformat(),
                    r.end_date.isoformat(),
                    r.part_of_day,
                    f"{r.excess_kwh:.2f}",
                    r.cause,
                    r.evidence,
                )
            )


def validate_table_rows(rows: Sequence[TableRow]) -> list[str]:
    errors: list[str] = []
    if len(rows) > MAX_ROWS:
        errors.append(f"Row count {len(rows)} exceeds {MAX_ROWS}")
    for i, r in enumerate(rows, 1):
        if r.end_date < r.start_date:
            errors.append(f"Row {i}: end_date {r.end_date} < start_date {r.start_date}")
        if r.part_of_day not in OFFICIAL_PARTS_OF_DAY:
            errors.append(f"Row {i}: invalid part_of_day {r.part_of_day!r}")
        if not r.evidence.strip():
            errors.append(f"Row {i}: empty evidence")
        if not r.cause.strip() or r.cause.strip().lower() == "none":
            errors.append(f"Row {i}: missing hypothesis")
        if not math.isfinite(r.excess_kwh) or r.excess_kwh <= 0:
            errors.append(f"Row {i}: excess_kwh must be a positive number, got {r.excess_kwh}")
    return errors


def table_span_units(start_date: date, end_date: date, part_of_day: str) -> int:
    if part_of_day == "gecə":
        return max(1, (end_date - start_date).days)
    return (end_date - start_date).days + 1


def _hourly_overlap(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> int:
    sec = (min(a_end, b_end) - max(a_start, b_start)).total_seconds()
    return max(0, int(sec // 3600))


def _date_overlap(a_start: date, a_end: date, b_start: date, b_end: date) -> int:
    return max(0, (min(a_end, b_end) - max(a_start, b_start)).days + 1)


def evaluate_hourly(
    predictions: Sequence[HourlyEpisode],
    truths: Sequence[HourlyEpisode],
    is_offday: Callable[[date], bool] = default_is_offday,
    require_evidence: bool = True,
) -> EvalSummary:
    capped = list(predictions[:MAX_ROWS])
    overflow = max(0, len(predictions) - MAX_ROWS)

    missing_evidence = 0
    invalid_format = 0
    valid_preds: list[tuple[int, HourlyEpisode, str]] = []
    for idx, ep in enumerate(capped):
        if require_evidence and not ep.evidence.strip():
            missing_evidence += 1
            continue
        try:
            _ = ep.hours
        except ValueError:
            invalid_format += 1
            continue
        pod = classify_part_of_day(ep.start, ep.end, is_offday, ep.weights)
        valid_preds.append((idx, ep, pod))

    truth_pods = [classify_part_of_day(t.start, t.end, is_offday, t.weights) for t in truths]

    # Assign each prediction row to at most one truth (largest overlap, tie-break by matching part_of_day).
    assigned: dict[int, list[tuple[HourlyEpisode, str]]] = {j: [] for j in range(len(truths))}
    unmatched = 0
    for _, ep, pod in valid_preds:
        best_j = None
        best_key = (0, -1, 0)
        for j, truth in enumerate(truths):
            ov = _hourly_overlap(ep.start, ep.end, truth.start, truth.end)
            if ov > 0:
                key = (ov, 1 if pod == truth_pods[j] else 0, -j)
                if key > best_key:
                    best_key = key
                    best_j = j
        if best_j is None:
            unmatched += 1
        else:
            assigned[best_j].append((ep, pod))

    valid_findings = 0
    bonus_findings = 0
    wrong_pod = 0
    exceeded_dur = 0
    dup_or_split = 0
    details: list[dict] = []

    for j, truth in enumerate(truths):
        group = assigned[j]
        if not group:
            details.append({"truth_id": j + 1, "status": "missed"})
            continue
        dup_or_split += len(group) - 1
        matching = [(ep, pod) for ep, pod in group if pod == truth_pods[j]]
        if not matching:
            wrong_pod += 1
            details.append(
                {
                    "truth_id": j + 1,
                    "status": "wrong_part_of_day",
                    "truth_pod": truth_pods[j],
                    "pred_pods": [pod for _, pod in group],
                }
            )
            continue

        covered_hours: set[datetime] = set()
        summed_kwh = 0.0
        for ep, _ in matching:
            covered_hours.update(_active_hours(ep.start, ep.end))
            summed_kwh += ep.excess_kwh
        pred_hours = len(covered_hours)
        dur_ok = pred_hours <= DURATION_RATIO_LIMIT * truth.hours
        energy_ok = abs(summed_kwh - truth.excess_kwh) <= ENERGY_TOLERANCE * truth.excess_kwh
        if dur_ok:
            valid_findings += 1
            if energy_ok:
                bonus_findings += 1
            status = "valid_with_bonus" if energy_ok else "valid"
        else:
            exceeded_dur += 1
            status = "exceeded_2x_duration"
        details.append(
            {
                "truth_id": j + 1,
                "status": status,
                "truth_hours": truth.hours,
                "pred_hours": pred_hours,
                "truth_kwh": truth.excess_kwh,
                "pred_kwh": round(summed_kwh, 2),
                "parts_merged": len(matching),
            }
        )

    return EvalSummary(
        mode="strict_hourly",
        submitted_rows=len(predictions),
        evaluated_rows=len(capped),
        overflow_rows=overflow,
        missing_evidence_rows=missing_evidence,
        invalid_format_rows=invalid_format,
        unmatched_rows=unmatched,
        duplicate_or_split_rows=dup_or_split,
        truth_count=len(truths),
        valid_findings=valid_findings,
        energy_bonus_findings=bonus_findings,
        wrong_part_of_day=wrong_pod,
        exceeded_duration_limit=exceeded_dur,
        details=tuple(details),
    )


def evaluate_table(
    rows: Sequence[TableRow],
    truths: Sequence[HourlyEpisode],
    is_offday: Callable[[date], bool] = default_is_offday,
    require_evidence: bool = True,
) -> EvalSummary:
    capped = list(rows[:MAX_ROWS])
    overflow = max(0, len(rows) - MAX_ROWS)

    missing_evidence = 0
    invalid_format = 0
    valid_rows: list[TableRow] = []
    for r in capped:
        if require_evidence and not r.evidence.strip():
            missing_evidence += 1
            continue
        if r.end_date < r.start_date or r.part_of_day not in OFFICIAL_PARTS_OF_DAY:
            invalid_format += 1
            continue
        valid_rows.append(r)

    truth_fields = [episode_to_table_fields(t, is_offday) for t in truths]
    assigned: dict[int, list[TableRow]] = {j: [] for j in range(len(truths))}
    unmatched = 0

    for r in valid_rows:
        best_j = None
        best_key = (0, -1, 0)
        for j, (t_sd, t_ed, t_pod) in enumerate(truth_fields):
            ov = _date_overlap(r.start_date, r.end_date, t_sd, t_ed)
            if ov > 0:
                key = (ov, 1 if r.part_of_day == t_pod else 0, -j)
                if key > best_key:
                    best_key = key
                    best_j = j
        if best_j is None:
            unmatched += 1
        else:
            assigned[best_j].append(r)

    valid_findings = 0
    bonus_findings = 0
    wrong_pod = 0
    exceeded_dur = 0
    dup_or_split = 0
    details: list[dict] = []

    for j, (t_sd, t_ed, t_pod) in enumerate(truth_fields):
        group = assigned[j]
        if not group:
            details.append({"truth_id": j + 1, "status": "missed"})
            continue
        dup_or_split += len(group) - 1
        matching = [r for r in group if r.part_of_day == t_pod]
        if not matching:
            wrong_pod += 1
            details.append(
                {
                    "truth_id": j + 1,
                    "status": "wrong_part_of_day",
                    "truth_pod": t_pod,
                    "pred_pods": [r.part_of_day for r in group],
                }
            )
            continue

        min_sd = min(r.start_date for r in matching)
        max_ed = max(r.end_date for r in matching)
        pred_units = table_span_units(min_sd, max_ed, t_pod)
        truth_units = table_span_units(t_sd, t_ed, t_pod)
        summed_kwh = sum(r.excess_kwh for r in matching)
        dur_ok = pred_units <= DURATION_RATIO_LIMIT * truth_units
        energy_ok = abs(summed_kwh - truths[j].excess_kwh) <= ENERGY_TOLERANCE * truths[j].excess_kwh
        if dur_ok:
            valid_findings += 1
            if energy_ok:
                bonus_findings += 1
            status = "valid_with_bonus" if energy_ok else "valid"
        else:
            exceeded_dur += 1
            status = "exceeded_2x_duration"
        details.append(
            {
                "truth_id": j + 1,
                "status": status,
                "truth_units": truth_units,
                "pred_units": pred_units,
                "truth_kwh": truths[j].excess_kwh,
                "pred_kwh": round(summed_kwh, 2),
                "parts_merged": len(matching),
            }
        )

    return EvalSummary(
        mode="official_table",
        submitted_rows=len(rows),
        evaluated_rows=len(capped),
        overflow_rows=overflow,
        missing_evidence_rows=missing_evidence,
        invalid_format_rows=invalid_format,
        unmatched_rows=unmatched,
        duplicate_or_split_rows=dup_or_split,
        truth_count=len(truths),
        valid_findings=valid_findings,
        energy_bonus_findings=bonus_findings,
        wrong_part_of_day=wrong_pod,
        exceeded_duration_limit=exceeded_dur,
        details=tuple(details),
    )


def benchmark_truths_v1() -> list[HourlyEpisode]:
    return [
        HourlyEpisode(
            start=datetime.fromisoformat(ts),
            end=datetime.fromisoformat(ts) + hours * ONE_HOUR,
            excess_kwh=hours * extra,
            cause=f"scenario_{idx}",
            evidence=f"injected +{extra} kWh/h x {hours}h",
        )
        for idx, (ts, hours, extra) in enumerate(BENCHMARK_SCENARIOS_V1, 1)
    ]


def evaluate_events_csv(events_path: Path, is_offday: Callable[[date], bool] = default_is_offday) -> None:
    truths = benchmark_truths_v1()
    with events_path.open("r", encoding="utf-8") as f:
        all_rows = list(csv.DictReader(f))

    for model in ("median", "huber"):
        injected = [
            HourlyEpisode(
                start=datetime.fromisoformat(r["start_local"]),
                end=datetime.fromisoformat(r["end_local_exclusive"]),
                excess_kwh=float(r["positive_residual_kwh"]),
                cause=model,
                evidence="local_run residual",
            )
            for r in all_rows
            if r["model"] == model and r["run"] == "injected"
        ]
        legacy_overlap = sum(
            1
            for t in truths
            if any(_hourly_overlap(p.start, p.end, t.start, t.end) > 0 for p in injected[:MAX_ROWS])
        )
        strict_res = evaluate_hourly(injected, truths, is_offday=is_offday)
        table_res = evaluate_table(episodes_to_table_rows(injected, is_offday), truths, is_offday=is_offday)

        native = [
            HourlyEpisode(
                start=datetime.fromisoformat(r["start_local"]),
                end=datetime.fromisoformat(r["end_local_exclusive"]),
                excess_kwh=float(r["positive_residual_kwh"]),
                cause=model,
                evidence="native",
            )
            for r in all_rows
            if r["model"] == model and r["run"] == "native"
        ]
        native_keys = [episode_to_table_fields(ep, is_offday) for ep in native]
        same_day_pod = len(native_keys) - len(set((sd, pod) for sd, _, pod in native_keys))

        print(f"=== {model.upper()} ===")
        print(
            f"  legacy(overlap>0): {legacy_overlap}/{len(truths)} | "
            f"strict_hourly: valid={strict_res.valid_findings}/{len(truths)}, "
            f"bonus(+-30%)={strict_res.energy_bonus_findings}/{len(truths)}, "
            f"wrong_pod={strict_res.wrong_part_of_day}, >2x={strict_res.exceeded_duration_limit}, "
            f"unmatched={strict_res.unmatched_rows}"
        )
        print(
            f"  official_table:    valid={table_res.valid_findings}/{len(truths)}, "
            f"bonus(+-30%)={table_res.energy_bonus_findings}/{len(truths)}, "
            f"wrong_pod={table_res.wrong_part_of_day}, >2x={table_res.exceeded_duration_limit}, "
            f"unmatched={table_res.unmatched_rows}"
        )
        print(f"  native_rows={len(native)}, same_date_and_pod_duplicates={same_day_pod}")


def run_self_tests() -> None:
    truth_s02 = HourlyEpisode(
        start=datetime(2025, 11, 6, 9),
        end=datetime(2025, 11, 6, 12),
        excess_kwh=120.0,
    )
    # 1. Exact match + +-30% bonus
    pred_ok = [HourlyEpisode(datetime(2025, 11, 6, 9), datetime(2025, 11, 6, 12), 110.0, "hvac", "e1")]
    res = evaluate_hourly(pred_ok, [truth_s02])
    assert res.valid_findings == 1 and res.energy_bonus_findings == 1

    # 2. Exceeds 2x duration (13h vs 2h truth)
    truth_s09 = HourlyEpisode(datetime(2025, 12, 22, 6), datetime(2025, 12, 22, 8), 30.0)
    pred_long = [HourlyEpisode(datetime(2025, 12, 21, 21), datetime(2025, 12, 22, 10), 246.09, "x", "e2")]
    res = evaluate_hourly(pred_long, [truth_s09])
    assert res.valid_findings == 0 and (res.exceeded_duration_limit + res.wrong_part_of_day) == 1

    # 3. Wrong part of day (Sunday evening spilling into Monday workday)
    truth_s10 = HourlyEpisode(datetime(2025, 12, 28, 16), datetime(2025, 12, 28, 23), 196.0)
    pred_spill = [HourlyEpisode(datetime(2025, 12, 28, 16), datetime(2025, 12, 29, 4), 280.06, "x", "e3")]
    res = evaluate_hourly(pred_spill, [truth_s10])
    assert res.valid_findings == 0 and res.wrong_part_of_day == 1

    # 4. Midnight-crossing single night event (2025-12-17 23:00 .. 2025-12-18 04:00)
    truth_night = HourlyEpisode(datetime(2025, 12, 17, 23), datetime(2025, 12, 18, 4), 175.0)
    sd, ed, pod = episode_to_table_fields(truth_night)
    assert (sd, ed, pod) == (date(2025, 12, 17), date(2025, 12, 18), "gecə")
    row_night = episodes_to_table_rows([truth_night])
    assert evaluate_hourly([truth_night], [truth_night]).valid_findings == 1
    assert evaluate_table(row_night, [truth_night]).valid_findings == 1
    row_too_many_nights = [TableRow(1, date(2025, 12, 16), date(2025, 12, 20), "gecə", 175.0, "x", "e4")]
    res_n = evaluate_table(row_too_many_nights, [truth_night])
    assert res_n.valid_findings == 0 and res_n.exceeded_duration_limit == 1

    # 5. Split rows for same finding merge into 1 finding and sum kWh
    split_preds = [
        HourlyEpisode(datetime(2025, 11, 6, 9), datetime(2025, 11, 6, 10), 60.0, "c", "e5a"),
        HourlyEpisode(datetime(2025, 11, 6, 10), datetime(2025, 11, 6, 12), 65.0, "c", "e5b"),
    ]
    res_split = evaluate_hourly(split_preds, [truth_s02])
    assert res_split.valid_findings == 1 and res_split.energy_bonus_findings == 1
    assert res_split.duplicate_or_split_rows == 1

    # 6. Missing evidence ignored
    row_no_ev = [TableRow(1, date(2025, 11, 6), date(2025, 11, 6), "iş saatları", 120.0, "c", "   ")]
    res_ev = evaluate_table(row_no_ev, [truth_s02], require_evidence=True)
    assert res_ev.missing_evidence_rows == 1 and res_ev.valid_findings == 0

    # 7. >25 rows capped at 25
    many = [
        HourlyEpisode(datetime(2025, 11, 6, 9), datetime(2025, 11, 6, 12), 120.0, "c", "e7")
        for _ in range(27)
    ]
    res_cap = evaluate_hourly(many, [truth_s02])
    assert res_cap.evaluated_rows == 25 and res_cap.overflow_rows == 2

    print("SELF-TEST OK (7/7)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="Run built-in unit tests")
    parser.add_argument("--events", type=Path, help="Evaluate legacy events.csv under official rules")
    parser.add_argument("--workbook", type=Path, help="Optional XLSX to load exact off-day calendar")
    args = parser.parse_args()

    is_offday = load_offday_calendar(args.workbook) if args.workbook else default_is_offday
    if args.self_test:
        run_self_tests()
    if args.events:
        evaluate_events_csv(args.events, is_offday=is_offday)
    if not args.self_test and not args.events:
        parser.print_help()


if __name__ == "__main__":
    main()
