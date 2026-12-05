"""Reproduce the Energy360 workbook evaluation without altering source readings."""
import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import cached_property
from pathlib import Path

import numpy as np
from openpyxl import load_workbook


OUTPUT = Path(__file__).resolve().parent
CALIBRATION_START = datetime(2025, 10, 1)
TEST_START = datetime(2025, 11, 1)
END = datetime(2026, 1, 1)
ONE_HOUR = timedelta(hours=1)
REGIMES = ("İş saatı", "Qeyri-iş saatı", "Qeyri-iş günü")
QUANTILE = 0.99
MIN_HOURS = 2
CAP = 25

# Fixed scenarios, expressed as additional kWh in each affected one-hour interval.
SCENARIOS = (
    ("2025-11-03T02:00", 4, 25),
    ("2025-11-06T09:00", 3, 40),
    ("2025-11-09T13:00", 5, 18),
    ("2025-11-15T00:00", 4, 10),
    ("2025-11-24T19:00", 6, 22),
    ("2025-12-06T12:00", 1, 60),
    ("2025-12-10T11:00", 5, 8),
    ("2025-12-17T23:00", 5, 35),
    ("2025-12-22T06:00", 2, 15),
    ("2025-12-28T16:00", 7, 28),
)


@dataclass(frozen=True)
class Reading:
    time: datetime
    kwh: float
    regime: str
    temperature: float
    occupancy: int


@dataclass(frozen=True)
class Event:
    start: int
    end: int
    energy: float

    @cached_property
    def hours(self):
        return self.end - self.start


def read_workbook(path):
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = workbook.active.values
        for _ in range(9):
            next(rows)
        headers = next(rows)
        if headers[:3] != ("Tarix", "Saat", "Elektrik enerjisi sərfiyyatı (kVt·saat)"):
            raise ValueError("Unexpected workbook layout")
        data = [
            Reading(datetime.fromisoformat(f"{date}T{hour}"), kwh, regime, temp, occupancy)
            for date, hour, kwh, _, regime, temp, occupancy, _ in rows
        ]
    finally:
        workbook.close()
    data.sort(key=lambda reading: reading.time)
    start = datetime(2025, 1, 1)
    expected_hours = int((END - start) / ONE_HOUR)
    if len(data) != expected_hours or any(
        row.time != start + i * ONE_HOUR for i, row in enumerate(data)
    ):
        raise ValueError("Expected exactly one observation per hour of 2025")
    if any(row.regime not in REGIMES for row in data):
        raise ValueError("Unexpected schedule regime")
    return data


def design(data):
    temperature = np.array([row.temperature for row in data])
    occupancy = np.array([row.occupancy for row in data]) / 1000
    angle = 2 * np.pi * np.array([row.time.hour for row in data]) / 24
    context = np.column_stack(
        [
            np.ones(len(data)),
            (temperature - 18) / 10,
            np.maximum(0, 12 - temperature) / 10,
            np.maximum(0, temperature - 23) / 10,
            occupancy,
            np.sin(angle),
            np.cos(angle),
            np.sin(2 * angle),
            np.cos(2 * angle),
        ]
    )
    return np.column_stack(
        [context * np.array([row.regime == regime for row in data])[:, None] for regime in REGIMES]
    )


def huber_fit(design_matrix, target):
    coefficients = np.linalg.lstsq(design_matrix, target, rcond=None)[0]
    for _ in range(50):
        error = target - design_matrix @ coefficients
        scale = 1.4826 * np.median(np.abs(error - np.median(error)))
        cutoff = max(1.345 * scale, 1e-6)
        weights = np.sqrt(cutoff / np.maximum(cutoff, np.abs(error)))
        updated = np.linalg.lstsq(design_matrix * weights[:, None], target * weights, rcond=None)[0]
        if np.max(np.abs(updated - coefficients)) < 1e-7:
            return updated
        coefficients = updated
    return coefficients


def median_baseline(data, train):
    groups = {}
    all_hours = {}
    for row in data[:train]:
        groups.setdefault((row.regime, row.time.hour), []).append(row.kwh)
        all_hours.setdefault(row.regime, []).append(row.kwh)
    group_medians = {key: np.median(values) for key, values in groups.items()}
    regime_medians = {key: np.median(values) for key, values in all_hours.items()}
    return np.array(
        [group_medians.get((row.regime, row.time.hour), regime_medians[row.regime]) for row in data]
    )


def detect(residuals, thresholds):
    above = np.flatnonzero(residuals > thresholds)
    runs = np.split(above, np.flatnonzero(np.diff(above) > 1) + 1)
    events = []
    for run in runs:
        if len(run) >= MIN_HOURS:
            start, end = int(run[0]), int(run[-1]) + 1
            events.append(Event(start, end, float(np.sum(np.maximum(0, residuals[start:end])))))
    ranked = sorted(events, key=lambda event: (-event.energy, event.start))
    return sorted(ranked[:CAP], key=lambda event: event.start), len(ranked)


def overlap(left, right):
    return max(0, min(left.end, right.end) - max(left.start, right.start))


def match_events(detected, injected):
    candidates = sorted(
        (-overlap(alert, truth), i, j)
        for i, alert in enumerate(detected)
        for j, truth in enumerate(injected)
        if overlap(alert, truth)
    )
    matches = {}
    seen_truth = set()
    for _, i, j in candidates:
        if i not in matches and j not in seen_truth:
            matches[i] = j
            seen_truth.add(j)
    return matches


def interval(event):
    return (
        (TEST_START + event.start * ONE_HOUR).isoformat(timespec="minutes"),
        (TEST_START + event.end * ONE_HOUR).isoformat(timespec="minutes"),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", type=Path, help="Original hourly Energy360 XLSX")
    args = parser.parse_args()

    data = read_workbook(args.workbook)
    train = next(i for i, row in enumerate(data) if row.time == CALIBRATION_START)
    test = next(i for i, row in enumerate(data) if row.time == TEST_START)
    targets = np.array([row.kwh for row in data])
    matrix = design(data)
    robust = np.maximum(0, matrix @ huber_fit(matrix[:train], targets[:train]))
    baseline = median_baseline(data, train)

    injection = np.zeros(len(data) - test)
    injected = []
    for timestamp, duration, extra_kwh in SCENARIOS:
        start = int((datetime.fromisoformat(timestamp) - TEST_START) / ONE_HOUR)
        end = start + duration
        if start < 0 or end > len(injection) or np.any(injection[start:end]):
            raise ValueError(f"Invalid scenario {timestamp}")
        injection[start:end] = extra_kwh
        injected.append(Event(start, end, extra_kwh * duration))

    metrics = []
    scenario_report = []
    events = []
    for model, prediction in (("median", baseline), ("huber", robust)):
        residual = targets - prediction
        calibration = residual[train:test]
        calibration_regimes = np.array([row.regime for row in data[train:test]])
        quantiles = {
            regime: max(0.0, float(np.quantile(calibration[calibration_regimes == regime], QUANTILE)))
            for regime in REGIMES
        }
        thresholds = np.array([quantiles[row.regime] for row in data[test:]])
        native_residual = residual[test:]
        native, total_native = detect(native_residual, thresholds)
        simulated, total_simulated = detect(native_residual + injection, thresholds)
        matches = match_events(simulated, injected)
        covered_energy = sum(
            np.sum(injection[max(simulated[i].start, injected[j].start):min(simulated[i].end, injected[j].end)])
            for i, j in matches.items()
        )
        matched_energy = sum(simulated[i].energy for i in matches)
        for run, alerts in (("native", native), ("injected", simulated)):
            for i, alert in enumerate(alerts):
                truth_index = matches.get(i) if run == "injected" else None
                hours = overlap(alert, injected[truth_index]) if truth_index is not None else 0
                events.append((model, run, *interval(alert), alert.hours, f"{alert.energy:.2f}",
                               truth_index + 1 if truth_index is not None else "", hours,
                               any(overlap(alert, item) for item in native) if run == "injected" else ""))
        scenario_report.append(
            {
                j: (overlap(simulated[i], injected[j]), simulated[i].energy)
                for i, j in matches.items()
            }
        )
        metrics.append(
            (
                model,
                np.mean(np.abs(native_residual)),
                np.sqrt(np.mean(native_residual ** 2)),
                np.mean(native_residual),
                ", ".join(f"{q:.2f}" for q in quantiles.values()),
                len(native),
                sum(event.energy for event in native),
                len(simulated),
                len(matches),
                len(simulated) - len(matches),
                int(sum(i in matches and any(overlap(alert, item) for item in native)
                        for i, alert in enumerate(simulated))),
                covered_energy,
                matched_energy,
                total_native,
                total_simulated,
            )
        )

    with (OUTPUT / "events.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(("model", "run", "start_local", "end_local_exclusive", "hours",
                         "positive_residual_kwh", "injection_id", "injection_overlap_hours",
                         "overlaps_native_alert"))
        writer.writerows(events)

    lines = [
        "# Energy360 — ilkin lokal sınaq",
        "",
        "Mənbə hakatonun `Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx` faylındakı Bakı inzibati binasının saatlıq ölçmələridir. "
        f"2025 üzrə {len(data):,} ardıcıl saat və {np.sum(targets):,.2f} kVt·saat qeydə alınıb. "
        "Temperatur, iş rejimi və istifadəçi sayı bütün saatlarda göstərilib. Qeyd sütunu boşdur.",
        "",
        "## Metod",
        "",
        f"- Təlim 1 yanvar–30 sentyabr ({train:,} saat), həddin kalibrasiyası 1–31 oktyabr ({test-train:,} saat), "
        f"test 1 noyabr–31 dekabr ({len(data)-test:,} saat). Tarixlər Bakı yerli vaxtındadır.",
        "- Sadə baza təlimdə iş rejimi və saat üzrə median sərfiyyatdır. Huber reqressiyası iş rejiminə görə ayrıca "
        "temperatur, istifadəçi sayı və dövri saat dəyişənlərindən istifadə edir. Temperatur üçün 12 və 23 °C-də "
        "xətti hissələr ayrılıb.",
        f"- Hər model və rejim üçün oktyabr qalıqlarının 99-cu persentili hədd seçilib, minimum hədd 0 kVt·saatdır. "
        f"Həddi aşan ən azı {MIN_HOURS} ardıcıl saat bir hadisədir. Hər model və sınaq üzrə ən çox {CAP} hadisə saxlanılır, "
        "sıralama hadisə müddətindəki müsbət qalıqların cəminə əsaslanır.",
        "- Eyni test saatları iki dəfə qiymətləndirilib. Birinci keçid orijinal sərfiyyatdan, ikinci keçid cədvəldə "
        "göstərilən süni əlavələrdən istifadə edib. Uyğunluq zaman kəsişməsinə görə, ən böyük kəsişmədən başlayaraq "
        "bir hadisə və bir alert arasında qurulub.",
        "",
        "## Orijinal test üzrə proqnoz",
        "",
        "| Model | MAE (kVt·saat) | RMSE (kVt·saat) | Orta qalıq (kVt·saat) | İş saatı / qeyri-iş saatı / qeyri-iş günü həddi |",
        "|---|---:|---:|---:|---|",
    ]
    for model, mae, rmse, bias, cutoffs, *_ in metrics:
        lines.append(f"| {model} | {mae:.2f} | {rmse:.2f} | {bias:.2f} | {cutoffs} |")
    lines += [
        "",
        "## Hadisə nəticələri",
        "",
        f"Qabaqcadan təyin edilmiş {len(injected)} ssenari üzrə testə {sum(event.energy for event in injected):.0f} kVt·saat əlavə edilib.",
        "",
        "| Model | Orijinal alert (saxlanılan/cəmi) | Orijinal müsbət qalıq (kVt·saat) | Süni əlavəli alert (saxlanılan/cəmi) | Uyğun | Uyğun gəlməyən alert | Orijinal alertlə də kəsişən uyğunluq | Uyğun saatlardakı həqiqi əlavə (kVt·saat) | Uyğun alertin hesabladığı müsbət qalıq (kVt·saat) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for model, _, _, _, _, originals, native_kwh, alerts, matches, unmatched, preexisting, covered, estimated, total_native, total_simulated in metrics:
        lines.append(
            f"| {model} | {originals}/{total_native} | {native_kwh:.2f} | {alerts}/{total_simulated} | {matches}/{len(injected)} | "
            f"{unmatched} | {preexisting} | {covered:.2f} | {estimated:.2f} |"
        )
    lines += [
        "",
        "| ID | Başlanğıc | Müddət (saat) | Əlavə (kVt·saat/saat) | Cəmi (kVt·saat) | Median uyğun saat / hesablanan qalıq | Huber uyğun saat / hesablanan qalıq |",
        "|---:|---|---:|---:|---:|---|---|",
    ]
    for j, truth in enumerate(injected):
        start, _ = interval(truth)
        summaries = []
        for report in scenario_report:
            match = report.get(j)
            summaries.append(f"{match[0]} / {match[1]:.2f}" if match else "—")
        lines.append(
            f"| {j+1} | {start.replace('T', ' ')} | {truth.hours} | {truth.energy/truth.hours:g} | "
            f"{truth.energy:g} | {summaries[0]} | {summaries[1]} |"
        )
    lines += [
        "",
        "Orijinal alertlər araşdırma namizədləridir. Faylda itki və avadanlıq nasazlığı üzrə təsdiqlənmiş etiket "
        "olmadığı üçün real yanlış alert nisbəti, təsdiqlənmiş israf və faktiki qənaət bu sınaqla ölçülmür. "
        "Süni ssenarilər sabit müsbət əlavələrdir. Nəticə bir bina və bir test dövrünü əhatə edir.",
        "",
        "## Təkrarlamaq",
        "",
        "Python mühitində `numpy` və `openpyxl` tələb olunur. İş qovluğundan orijinal faylın yolunu verin.",
        "",
        "```powershell",
        'python .\\Energy360\\local_run.py "C:\\yol\\Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx"',
        "```",
        "",
        "Alertlərin intervalı, enerjisi və ssenari uyğunluğu `events.csv` faylındadır. Son saat sərhədi intervala daxil deyil.",
    ]
    (OUTPUT / "local_results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
