"""Robustness suite: will the live final's file break us?

Builds altered copies of the organisers' workbook (moved header, renamed or missing columns, gaps, duplicates,
units, text numbers, another year incl. a leap year, a year starting in July, junk rows…), runs the real
analyze() on each, and compares the findings with the original file's.

    python -m backend.check_robust hourly.xlsx equipment.xlsx [--only name,name]

PASS  = runs and finds the same waste (≥ 6 of the original findings: same part of day, overlapping dates).
DEGR  = runs, but finds less (expected when a needed column is removed); the reason is printed.
FAIL  = crashes or rejects a file it should read.
"""
from __future__ import annotations

import datetime as dt
import os
import random
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("ENERGY_DB", str(Path(tempfile.mkdtemp()) / "robust.sqlite"))

import openpyxl  # noqa: E402

from .analysis import analyze  # noqa: E402
from .main import Building  # noqa: E402

COLS = ["Tarix", "Saat", "Elektrik enerjisi sərfiyyatı (kVt·saat)", "İş / qeyri-iş günü", "İş / qeyri-iş saatı",
        "Xarici temperatur (°C)", "İşçi / istifadəçi sayı (mövcuddursa)", "Qeyd (mövcuddursa)"]


def read(path):
    ws = openpyxl.load_workbook(path, read_only=True).worksheets[0]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    h = next(i for i, r in enumerate(rows) if r and r[0] == "Tarix")
    meta = rows[:h]
    header = rows[h][: len(COLS)]
    data = [r[: len(COLS)] for r in rows[h + 1:] if r and r[0]]
    return meta, header, data


def write(path, meta, header, data, sheets_before=()):
    wb = openpyxl.Workbook()
    ws = wb.active
    for name, rows in sheets_before:
        s = wb.create_sheet(name, 0)
        for r in rows:
            s.append(r)
    ws.title = "Dataset"
    for r in meta:
        ws.append(list(r) if r else [])
    ws.append(header)
    for r in data:
        ws.append(r)
    wb.save(path)


def shift_year(data, year):
    out = []
    for r in data:
        d = dt.date.fromisoformat(r[0])
        out.append([d.replace(year=year).isoformat(), *r[1:]])
    return out


def col(header, name):
    return header.index(name)


# ---- variants: (meta, header, data) -> (meta, header, data, extra) ------------------------------------------------
def v_original(m, h, d):
    return m, h, d


def v_header_down(m, h, d):
    return m + [[], [], []], h, d


def v_no_meta(m, h, d):
    return [], h, d


def v_renamed(m, h, d):
    ren = {"Tarix": "Date", "Saat": "Hour", COLS[2]: "Enerji sərfiyyatı, kWh", COLS[5]: "Temperatur", COLS[6]: "İşçi sayı"}
    return m, [ren.get(x, x) for x in h], d


def v_shuffled(m, h, d):
    order = [0, 1, 5, 6, 2, 4, 3, 7]
    return m, [h[i] for i in order], [[r[i] for i in order] for r in d]


def v_missing_hours(m, h, d):
    rnd = random.Random(1)
    drop = set(rnd.sample(range(len(d)), 30))
    return m, h, [r for i, r in enumerate(d) if i not in drop]


def v_duplicates(m, h, d):
    rnd = random.Random(2)
    out = list(d)
    for i in sorted(rnd.sample(range(len(d)), 10), reverse=True):
        out.insert(i, list(d[i]))
    return m, h, out


def v_wh_units(m, h, d):
    i = col(h, COLS[2])
    hh = list(h)
    hh[i] = "Elektrik enerjisi sərfiyyatı (Vt·saat)"
    return m, hh, [[*r[:i], round(r[i] * 1000, 1), *r[i + 1:]] for r in d]


def v_comma_text(m, h, d):
    i, t = col(h, COLS[2]), col(h, COLS[5])
    out = []
    for r in d:
        r = list(r)
        r[i] = str(r[i]).replace(".", ",")
        r[t] = str(r[t]).replace(".", ",")
        out.append(r)
    return m, h, out


def v_real_datetimes(m, h, d):
    out = []
    for r in d:
        hh, mm = map(int, str(r[1]).split(":")[:2])
        out.append([dt.datetime.fromisoformat(r[0]), dt.time(hh, mm), *r[2:]])
    return m, h, out


def v_single_timestamp(m, h, d):
    return m, ["Tarix və saat", *h[2:]], [[f"{r[0]} {r[1]}", *r[2:]] for r in d]


def v_year_2026(m, h, d):
    return m, h, shift_year(d, 2026)


def v_leap_2024(m, h, d):
    d = shift_year(d, 2024)
    feb28 = [r for r in d if r[0] == "2024-02-28"]
    feb29 = [["2024-02-29", *r[1:]] for r in feb28]
    i = next(k for k, r in enumerate(d) if r[0] == "2024-03-01")
    return m, h, d[:i] + feb29 + d[i:]


def v_starts_july(m, h, d):
    first = [r for r in d if r[0] < "2025-07-01"]
    second = [r for r in d if r[0] >= "2025-07-01"]
    return m, h, second + shift_year(first, 2026)


def v_eleven_months(m, h, d):
    return m, h, [r for r in d if r[0] < "2025-12-01"]


def v_drop(name):
    def f(m, h, d):
        i = col(h, name)
        return m, h[:i] + h[i + 1:], [r[:i] + r[i + 1:] for r in d]

    return f


def v_no_calendar(m, h, d):
    keep = [i for i, x in enumerate(h) if x not in (COLS[3], COLS[4])]
    return m, [h[i] for i in keep], [[r[i] for i in keep] for r in d]


def v_regime_case(m, h, d):
    a, b = col(h, COLS[3]), col(h, COLS[4])
    out = []
    for k, r in enumerate(d):
        r = list(r)
        f = str.upper if k % 3 == 0 else (str.lower if k % 3 == 1 else (lambda s: s))
        r[a], r[b] = f(str(r[a])), f(str(r[b]))
        out.append(r)
    return m, h, out


def v_trailing_junk(m, h, d):
    i = col(h, COLS[2])
    total = sum(r[i] for r in d)
    junk = [[None] * len(h)] * 3 + [["Cəmi", None, round(total, 2), None, None, None, None, None]]
    return m, h, d + junk


def v_blanks(m, h, d):
    i = col(h, COLS[2])
    out = [list(r) for r in d]
    for k in (100, 2000, 2001, 5000, 7000):
        out[k][i] = None
    return m, h, out


def v_meter_glitch(m, h, d):
    i = col(h, COLS[2])
    out = [list(r) for r in d]
    out[3000][i] = 0
    out[3001][i] = -12.5
    out[6000][i] = out[6000][i] * 40  # single absurd spike
    return m, h, out


def v_extra_sheet(m, h, d):
    return m, h, d, [("Məlumat", [["Bu fayl hakaton üçündür"], ["Versiya", 2]])]


VARIANTS = [
    ("original", v_original, True),
    ("header_moved_down", v_header_down, True),
    ("no_info_block", v_no_meta, True),
    ("renamed_columns", v_renamed, True),
    ("shuffled_columns", v_shuffled, True),
    ("30_hours_missing", v_missing_hours, True),
    ("10_duplicate_hours", v_duplicates, True),
    ("units_in_Wh", v_wh_units, True),
    ("numbers_as_comma_text", v_comma_text, True),
    ("real_datetime_cells", v_real_datetimes, True),
    ("single_timestamp_column", v_single_timestamp, True),
    ("year_2026", v_year_2026, True),
    ("leap_year_2024", v_leap_2024, True),
    ("starts_in_july", v_starts_july, True),
    ("eleven_months", v_eleven_months, True),
    ("no_occupancy", v_drop(COLS[6]), False),
    ("no_temperature", v_drop(COLS[5]), False),
    ("no_note_column", v_drop(COLS[7]), True),
    ("no_calendar_columns", v_no_calendar, False),
    ("regime_text_case", v_regime_case, True),
    ("trailing_total_row", v_trailing_junk, True),
    ("blank_energy_cells", v_blanks, True),
    ("meter_glitches", v_meter_glitch, True),
    ("extra_sheet_first", v_extra_sheet, True),
]


def _md(v):
    return str(v)[5:10]  # month-day, so a file moved to another year still compares


def overlaps(a, b):
    return a["part_of_day"] == b["part_of_day"] and _md(a["start_date"]) <= _md(b["end_date"]) and _md(b["start_date"]) <= _md(a["end_date"])


def same_waste(base, got):
    return sum(any(overlaps(b, g) for g in got) for b in base)


def main(argv):
    hourly, equipment = Path(argv[0]), Path(argv[1])
    only = set(argv[argv.index("--only") + 1].split(",")) if "--only" in argv else None
    meta, header, data = read(hourly)
    tmp = Path(tempfile.mkdtemp())
    base = None
    results = []
    for name, fn, preserves in VARIANTS:
        if only and name not in only and name != "original":
            continue
        out = fn(meta, header, data)
        m, h, d = out[:3]
        extra = out[3] if len(out) > 3 else ()
        path = tmp / f"{name}.xlsx"
        write(path, m, h, d, extra)
        t0 = time.time()
        try:
            res = analyze(path, equipment, Building(name="A binası"))
            eps = res["episodes"]
            secs = time.time() - t0
            if base is None:
                base = eps
            match = same_waste(base, eps)
            ok = match >= min(6, len(base))
            status = "PASS" if ok else ("DEGR" if not preserves else "FAIL")
            note = "; ".join(res.get("issues", []))[:120]
            results.append((status, name, len(eps), res["excess_kwh"], match, secs, note))
        except Exception as exc:  # noqa: BLE001
            secs = time.time() - t0
            msg = f"{type(exc).__name__}: {exc}"[:140]
            results.append(("DEGR" if not preserves else "FAIL", name, 0, 0.0, 0, secs, msg))
        r = results[-1]
        print(f"{r[0]:4s}  {r[1]:26s} rows={r[2]:2d}  kWh={r[3]:>9,.0f}  same={r[4]}/{len(base or [])}  {r[5]:4.1f}s  {r[6]}", flush=True)
    fails = [r for r in results if r[0] == "FAIL"]
    print(f"\n{len(results) - len(fails)}/{len(results)} OK ({sum(r[0] == 'PASS' for r in results)} PASS, {sum(r[0] == 'DEGR' for r in results)} DEGR), {len(fails)} FAIL")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
