"""Hourly counterfactual for after-hours lighting, anchored to two workbooks."""

import argparse
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import load_workbook


DEFAULT_INDEX = Path("demo-data/index.json")
LIGHTING_GROUP = "İşıqlandırma, liftlər və İT avadanlıqları"


@dataclass(frozen=True)
class Hour:
    energy: float
    working: bool
    people: int


def excel_rows(path, first_row):
    with path.open("rb") as stream:
        workbook = load_workbook(stream, read_only=True, data_only=True)
        try:
            return list(workbook.active.iter_rows(min_row=first_row, values_only=True))
        finally:
            workbook.close()


def inputs(hourly_path, equipment_path):
    hours = []
    expected = datetime(2025, 1, 1)
    for date, time, energy, _, category, _, people, _ in excel_rows(hourly_path, 11):
        timestamp = datetime.fromisoformat(f"{date}T{time}")
        if timestamp != expected or not math.isfinite(energy) or energy < 0:
            raise ValueError(f"Invalid hourly series at {date} {time}")
        if category not in {"İş saatı", "Qeyri-iş saatı", "Qeyri-iş günü"}:
            raise ValueError(f"Unknown schedule category at {date} {time}")
        if not isinstance(people, int) or people < 0:
            raise ValueError(f"Invalid occupancy at {date} {time}")
        hours.append(Hour(energy, category == "İş saatı", people))
        expected += timedelta(hours=1)
    if expected != datetime(2026, 1, 1):
        raise ValueError("Expected the complete 2025 hourly series")

    equipment = {name: energy for name, energy, _ in excel_rows(equipment_path, 5)}
    annual_energy = math.fsum(hour.energy for hour in hours)
    if not math.isclose(annual_energy, equipment["CƏMİ"], abs_tol=0.01):
        raise ValueError("Hourly and equipment totals do not match")
    group_energy = equipment[LIGHTING_GROUP]
    if not math.isfinite(group_energy) or not 0 <= group_energy <= annual_energy:
        raise ValueError("Invalid annual lighting, lifts and IT total")
    return hours, group_energy


def simulate(hours, group_energy, settings, lighting_share, after_hours_lit):
    total_rooms = settings.floors * settings.rooms_per_floor
    power_kw = settings.area * settings.lighting_w_m2 / 1000
    modelled_load = []
    avoidable_fractions = []
    for hour in hours:
        if hour.working:
            modelled_load.append(min(hour.energy, power_kw * settings.work_lit))
            avoidable_fractions.append(0)
            continue
        # People are an aggregate count. Spread them using the assumed occupancy proxy.
        occupied_rooms = math.ceil(hour.people / settings.people_per_room)
        protected_rooms = min(total_rooms, occupied_rooms + settings.protected_rooms)
        protected_fraction = protected_rooms / total_rooms
        baseline_fraction = max(after_hours_lit, protected_fraction)
        modelled_load.append(min(hour.energy, power_kw * baseline_fraction))
        avoidable_fractions.append(1 - protected_fraction / baseline_fraction
                                   if baseline_fraction else 0)

    unconstrained_total = math.fsum(modelled_load)
    lighting_budget = group_energy * lighting_share
    scale = min(1, lighting_budget / unconstrained_total) if unconstrained_total else 0
    modelled_annual_lighting = unconstrained_total * scale
    gross_saving = math.fsum(load * fraction for load, fraction in
                             zip(modelled_load, avoidable_fractions)) * scale
    net_saving = gross_saving * (1 - settings.rebound)
    return {
        "modelled_annual_lighting_kwh": modelled_annual_lighting,
        "gross_savings_kwh": gross_saving,
        "net_savings_kwh": net_saving,
        "net_savings_azn": net_saving * settings.tariff,
        "modelled_remaining_building_kwh": math.fsum(h.energy for h in hours) - net_saving,
    }


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("Enter a positive integer")
    return number


def nonnegative(value):
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("Enter a finite non-negative number")
    return number


def fraction(value):
    number = nonnegative(value)
    if number > 1:
        raise argparse.ArgumentTypeError("Enter a fraction between 0 and 1")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--hourly", type=Path)
    parser.add_argument("--equipment", type=Path)
    parser.add_argument("--floors", type=positive_int, default=12)
    parser.add_argument("--rooms-per-floor", type=positive_int, default=55)
    parser.add_argument("--area", type=nonnegative, default=18600)
    parser.add_argument("--lighting-w-m2", type=nonnegative, default=8)
    parser.add_argument("--work-lit", type=fraction, default=0.8)
    parser.add_argument("--after-hours-lit", type=fraction, default=0.15)
    parser.add_argument("--lighting-share", type=fraction, default=0.55)
    parser.add_argument("--people-per-room", type=positive_int, default=2)
    parser.add_argument("--protected-rooms", type=int, default=12)
    parser.add_argument("--rebound", type=fraction, default=0.10)
    parser.add_argument("--tariff", type=nonnegative, default=0.125)
    settings = parser.parse_args()
    if settings.area == 0 or settings.protected_rooms < 0:
        parser.error("Area must be positive and protected rooms cannot be negative")

    if settings.hourly is None or settings.equipment is None:
        with settings.index.open(encoding="utf-8-sig") as index_file:
            files = {row[3]: Path(row[2]) for row in json.load(index_file)}
        settings.hourly = settings.hourly or files["Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx"]
        settings.equipment = settings.equipment or files["Avadanliqlar_Uzre_Illik_Istehlak_2025_v2.xlsx"]

    hours, group_energy = inputs(settings.hourly, settings.equipment)
    report = {
        "configuration": {key: value for key, value in vars(settings).items()
                          if key not in {"index", "hourly", "equipment"}},
        "measured": {
            "hours": len(hours),
            "year_kwh": math.fsum(hour.energy for hour in hours),
            "after_hours": sum(not hour.working for hour in hours),
            "after_hours_kwh": math.fsum(hour.energy for hour in hours if not hour.working),
            "lighting_lifts_it_kwh": group_energy,
        },
        "modelled": simulate(hours, group_energy, settings, settings.lighting_share,
                             settings.after_hours_lit),
        "sensitivity": [
            {"lighting_share": share, "after_hours_lit": lit,
             **simulate(hours, group_energy, settings, share, lit)}
            for share in (0.35, 0.55, 0.75)
            for lit in (0.05, 0.15, 0.30)
        ],
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
