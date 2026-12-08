"""Batch run: the official findings table for every hourly meter workbook in a folder, fully offline.

    python -m backend.batch <files or folders...> --out <dir> [--equipment file] [--format xlsx|csv]
                            [--procs N] [--recursive] [--tariff 0.125] [--pdf]

Each hourly workbook goes through the same path as an upload in the web app (backend.analysis.analyze:
tolerant reader -> leak-free baseline -> e360 findings) and its table is written with the same row
building and exporter as GET /api/analyses/{id}/export: <out>/<name>_findings.xlsx (or .csv, UTF-8 with BOM).
One row per file goes to <out>/batch_summary.<format>. A file that cannot be read is recorded with its
error and the batch goes on. Exit code: 0 if at least one file was analysed, 1 if every file failed,
2 for usage errors (no input files, output folder not writable, bad --equipment).

Equipment workbooks (annual sub-meter totals per group) found among the inputs are recognised and not
analysed as meters. If a folder holds exactly one hourly and one equipment workbook they are paired, which
enables the savings scenario (savings_* columns); --equipment applies one file to every hourly workbook.
--pdf also writes the printable audit report (backend/report.py) per analysed file: <out>/<name>_report.pdf.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import os
import sys
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

# Same thread setting the web app gets from backend.analysis, set before anything imports numpy.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

INPUT_SUFFIXES = {".xlsx", ".xlsm"}
SCANNED_SUFFIXES = INPUT_SUFFIXES | {".xls", ".csv"}  # scanned so a wrong format shows up as an error row
SUMMARY_STEM = "batch_summary"
FINDINGS_SUFFIX = "_findings"
REPORT_SUFFIX = "_report"


@dataclass(frozen=True)
class BuildingConfig:
    """The web app's default building ("A binası", backend.main.Building defaults). Findings do not depend
    on it; only the savings scenario uses the room/area numbers. backend/check_batch.py keeps it in sync."""

    name: str = "batch"
    floors: int = 12
    rooms_per_floor: int = 55
    area: float = 18600
    common_ratio: float = 0.2
    tariff: float = 0.125
    protected_rooms: int = 12


@dataclass(frozen=True)
class Scenario:
    """The "Əsas" (base) preset of the Savings page = backend.main.Options defaults, for one building:
    react within 3 h, capture half of the episodic excess and half of the chronic non-working-day load,
    10 % rebound."""

    delay_hours: int = 3
    capture_rate: float = 0.5
    chronic_share: float = 0.5
    rebound: float = 0.1
    tariff: float | None = None
    commercial_mode: str = "portfolio"
    building_count: int = 1
    annual_license_azn: float = 15000
    integration_cost_per_building_azn: float = 500
    esco_share: float = 0.25


COLUMNS = (
    "file", "status", "hours", "hours_filled", "period_start", "period_end", "total_kwh",
    "findings", "excess_kwh", "excess_pct", "excess_azn", "savings_kwh_yr", "savings_azn_yr",
    "seconds", "equipment", "findings_file", "report_file", "error", "notes",
)


@dataclass
class Job:
    index: int
    label: str  # shown in progress and in the summary's "file" column
    path: Path
    equipment: Path | None
    out_file: Path
    fmt: str
    tariff: float
    pdf_file: Path | None = None


# ---------------------------------------------------------------- one file
def run_one(job: Job) -> dict:
    """Analyse one hourly workbook and write its findings table. Never raises for a bad file."""
    from exporter import export_rows, prepare_export_rows  # repo root is on sys.path

    from .analysis import analyze  # imported before the clock starts: "seconds" is the analysis only
    from .simulation import simulate

    t0 = time.perf_counter()
    row = dict.fromkeys(COLUMNS, "")
    row.update(file=job.label, equipment=job.equipment.name if job.equipment else "")
    try:
        if job.path.suffix.lower() not in INPUT_SUFFIXES:
            raise ValueError(f"only .xlsx/.xlsm workbooks are read (got {job.path.suffix or 'no extension'}); "
                             "open the file in Excel and save it as .xlsx")
        res = analyze(job.path, job.equipment, BuildingConfig(tariff=job.tariff))
        rows = prepare_export_rows(res["episodes"])  # same 7 columns, renumbered 1..K, at most 25
        job.out_file.write_bytes(export_rows(rows, job.fmt))

        series = res["series"]
        total, excess = float(res["total_kwh"]), float(sum(r.excess_kwh for r in rows))
        row.update(
            status="ok",
            hours=len(series),
            hours_filled=sum(not s.get("meter_observed", True) for s in series),
            period_start=series[0]["timestamp"][:10],
            period_end=series[-1]["timestamp"][:10],
            total_kwh=round(total, 2),
            findings=len(rows),
            excess_kwh=round(excess, 2),
            excess_pct=round(100 * excess / total, 2) if total > 0 else "",
            excess_azn=round(excess * job.tariff, 2),
            findings_file=job.out_file.name,
            notes="; ".join(res.get("issues") or []),
        )
        if res.get("cache"):  # needs the equipment workbook (sub-meter split)
            kwh = float(simulate(res["cache"], Scenario(), job.tariff)["annual_kwh_per_building"])
            row.update(savings_kwh_yr=round(kwh, 2), savings_azn_yr=round(kwh * job.tariff, 2))
        if job.pdf_file:  # the table above is already written; a failed PDF only notes the error
            try:
                from .report import report_pdf

                sha = hashlib.sha256(job.path.read_bytes()).hexdigest()
                pdf = report_pdf({**res, "sha256": sha}, building=dict(name=job.path.stem, tariff=job.tariff))
                job.pdf_file.write_bytes(pdf)
                row["report_file"] = job.pdf_file.name
            except Exception as exc:
                row["error"] = "PDF report failed: " + describe(exc)
    except Exception as exc:  # one bad file must not stop the batch
        row.update(status="error", error=describe(exc))
    row["seconds"] = round(time.perf_counter() - t0, 2)
    return row


def describe(exc: Exception) -> str:
    if isinstance(exc, zipfile.BadZipFile):
        return "not an .xlsx workbook (Excel 2007+ format); open it in Excel and save it as .xlsx"
    msg = str(exc).strip() or type(exc).__name__
    rows = getattr(exc, "rows", None)
    if rows:
        msg += f" (Excel rows: {', '.join(map(str, rows[:10]))}{' ...' if len(rows) > 10 else ''})"
    return msg if type(exc).__name__ in ("Invalid", "ValueError") else f"{type(exc).__name__}: {msg}"


# ---------------------------------------------------------------- inputs
def norm(v) -> str:
    return str(v or "").replace("İ", "i").replace("\u0307", "").lower()


def is_equipment(path: Path) -> bool:
    """The organisers' equipment workbook: a short table "Avadanlıq qrupu | İllik istehlak, kVt·saat"."""
    if path.suffix.lower() not in INPUT_SUFFIXES:
        return False
    try:
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            for r in wb.active.iter_rows(max_row=12, max_col=3, values_only=True):
                if len(r) >= 2 and "avadanlıq" in norm(r[0]) and "kvt" in norm(r[1]):
                    return True
        finally:
            wb.close()
    except Exception:
        return False
    return False


def check_equipment(path: Path) -> str | None:
    """None if the equipment workbook is usable, else the reason (same validation as an upload)."""
    try:
        from .analysis import read_equipment

        read_equipment(path)
        return None
    except Exception as exc:
        return describe(exc)


def discover(args_paths: list[Path], recursive: bool, out_dir: Path):
    """-> list of (label, path, folder) for files found, list of (label, error) for missing paths."""
    found, missing, seen = [], [], set()
    for arg in args_paths:
        if arg.is_dir():
            files = sorted(arg.rglob("*") if recursive else arg.iterdir())
            for f in files:
                if not f.is_file() or f.suffix.lower() not in SCANNED_SUFFIXES or f.name.startswith((".", "~$")):
                    continue
                if f.parent.resolve() == out_dir and (f.stem == SUMMARY_STEM or f.stem.endswith(FINDINGS_SUFFIX)):
                    continue  # our own output from an earlier run
                key = f.resolve()
                if key not in seen:
                    seen.add(key)
                    found.append((str(f.relative_to(arg)), f, f.parent.resolve()))
        elif arg.is_file():
            key = arg.resolve()
            if key not in seen:
                seen.add(key)
                found.append((arg.name, arg, arg.parent.resolve()))
        else:
            missing.append((str(arg), "file or folder not found"))
    return found, missing


def plan(found, equipment: Path | None):
    """Split inputs into hourly workbooks and equipment workbooks and pair them."""
    hourly, eq_files = [], []
    for label, path, folder in found:
        (eq_files if is_equipment(path) else hourly).append((label, path, folder))
    notes, pair = [], {}
    for label, _, _ in eq_files:
        notes.append(f"{label}: equipment workbook, not a meter file" + (" (ignored: --equipment given)" if equipment else ""))
    if equipment is None:
        for folder in {f for _, _, f in eq_files}:
            here_eq = [p for _, p, f in eq_files if f == folder]
            here_h = [p for _, p, f in hourly if f == folder]
            if len(here_eq) == 1 and len(here_h) == 1:
                why = check_equipment(here_eq[0])
                if why:
                    notes.append(f"{here_eq[0].name}: not used ({why})")
                else:
                    pair[here_h[0]] = here_eq[0]
                    notes.append(f"{here_h[0].name} paired with {here_eq[0].name} (savings scenario on)")
            elif here_eq:
                notes.append(f"{len(here_eq)} equipment and {len(here_h)} hourly workbooks in {folder.name or folder}: "
                             "not paired automatically; use --equipment to apply one to all")
    return hourly, pair, notes


def out_stems(hourly) -> list[str]:
    """One output stem per input; same-named files from different folders get _2, _3..."""
    used, stems = set(), []
    for _, path, _ in hourly:
        stem, n = path.stem, 1
        while (stem if n == 1 else f"{stem}_{n}").lower() in used:
            n += 1
        stem = stem if n == 1 else f"{stem}_{n}"
        used.add(stem.lower())
        stems.append(stem)
    return stems


# ---------------------------------------------------------------- output
def write_summary(rows: list[dict], path: Path, fmt: str) -> None:
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.DictWriter(buf, COLUMNS, lineterminator="\r\n")
        w.writeheader()
        w.writerows(rows)
        path.write_bytes(buf.getvalue().encode("utf-8-sig"))
        return
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(list(COLUMNS))
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill(fill_type="solid", fgColor="10202E")
        c.alignment = Alignment(vertical="center")
    for r in rows:
        ws.append([None if r[k] == "" else r[k] for k in COLUMNS])
    widths = dict(file=34, status=8, period_start=12, period_end=12, total_kwh=14, excess_kwh=13, excess_azn=12,
                  savings_kwh_yr=15, savings_azn_yr=15, equipment=30, findings_file=36, report_file=34, error=60, notes=80)
    for i, k in enumerate(COLUMNS, 1):
        col = ws.cell(row=1, column=i).column_letter
        ws.column_dimensions[col].width = widths.get(k, 11)
        if k in ("total_kwh", "excess_kwh", "excess_azn", "savings_kwh_yr", "savings_azn_yr"):
            for cell in ws[col][1:]:
                cell.number_format = "#,##0.00"
    ws.freeze_panes = "B2"
    wb.save(path)


def progress(done: int, n: int, row: dict) -> None:
    w = len(str(n))
    if row["status"] == "ok":
        pct = f" ({row['excess_pct']:.2f} %)" if row["excess_pct"] != "" else ""
        money = f", saves ~{row['savings_azn_yr']:,.0f} AZN/yr" if row["savings_azn_yr"] != "" else ""
        text = f"ok     {row['findings']:>2} findings, {row['excess_kwh']:,.2f} kWh excess{pct}{money}"
    else:
        text = ("FAILED " if row["status"] == "error" else row["status"].upper() + " ") + row["error"]
    print(f"[{done:>{w}}/{n}] {row['file']}  {text}  [{row['seconds']:.1f} s]", flush=True)


# ---------------------------------------------------------------- main
def parse(argv):
    p = argparse.ArgumentParser(
        prog="python -m backend.batch",
        description="Energy360 batch run: the official findings table (7 columns, at most 25 rows) for every hourly "
                    "meter workbook, plus one summary row per file. Fully offline.",
    )
    p.add_argument("inputs", nargs="+", type=Path, help="hourly .xlsx files and/or folders that contain them")
    p.add_argument("--out", "-o", required=True, type=Path, help="output folder (created if missing)")
    p.add_argument("--equipment", "-e", type=Path,
                   help="equipment workbook (annual kWh per group) applied to every hourly file; enables savings_* columns")
    p.add_argument("--format", "-f", choices=("xlsx", "csv"), default="xlsx", help="findings and summary format (default xlsx)")
    p.add_argument("--procs", "-j", type=int, default=1, help="files analysed in parallel (default 1; ~0.4 GB RAM each)")
    p.add_argument("--recursive", "-r", action="store_true", help="also look in subfolders")
    p.add_argument("--tariff", type=float, default=0.125, help="AZN per kWh for the *_azn columns (default 0.125)")
    p.add_argument("--pdf", action="store_true", help="also write the printable audit report per file (<name>_report.pdf)")
    a = p.parse_args(argv)
    if a.procs < 1:
        p.error("--procs must be at least 1")
    if not 0 <= a.tariff <= 100:
        p.error("--tariff must be between 0 and 100 AZN/kWh")
    return a


def main(argv=None) -> int:
    a = parse(argv)
    t0 = time.perf_counter()
    out_dir = a.out.resolve()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        probe = out_dir / ".e360-write-test"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as exc:
        print(f"error: cannot write to {a.out}: {exc.strerror or exc}", file=sys.stderr)
        if Path("/.dockerenv").exists():
            print('hint: on Linux run the container with --user "$(id -u):$(id -g)" so it can write to the mounted folder',
                  file=sys.stderr)
        return 2
    if a.equipment is not None:
        why = "file not found" if not a.equipment.is_file() else check_equipment(a.equipment)
        if why:
            print(f"error: --equipment {a.equipment}: {why}", file=sys.stderr)
            return 2

    if a.pdf:
        try:
            from backend.report import report_pdf  # noqa: F401  (checked here, used in run_one)
        except Exception as exc:
            print(f"error: --pdf needs backend/report.py and reportlab (pip install reportlab): {exc}", file=sys.stderr)
            return 2

    found, missing = discover(a.inputs, a.recursive, out_dir)
    hourly, pair, notes = plan(found, a.equipment)
    for note in notes:
        print("note: " + note, flush=True)
    stems = out_stems(hourly)
    jobs = [Job(i, label, path, a.equipment or pair.get(path), out_dir / f"{stems[i]}{FINDINGS_SUFFIX}.{a.format}",
                a.format, a.tariff, out_dir / f"{stems[i]}{REPORT_SUFFIX}.pdf" if a.pdf else None)
            for i, (label, path, _) in enumerate(hourly)]
    rows: list[dict | None] = [None] * len(jobs)
    for label, err in missing:
        rows.append({**dict.fromkeys(COLUMNS, ""), "file": label, "status": "error", "error": err, "seconds": 0.0})
    n = len(rows)
    if n == 0:
        print("error: no .xlsx workbooks found in " + ", ".join(map(str, a.inputs)), file=sys.stderr)
        return 2
    procs = min(a.procs, len(jobs)) or 1
    print(f"Energy360 batch: {len(jobs)} hourly workbook(s), {procs} process(es), {a.format} -> {a.out}", flush=True)
    done = 0
    for row in rows[len(jobs):]:
        done += 1
        progress(done, n, row)

    interrupted = False
    try:
        if procs == 1:
            for job in jobs:
                rows[job.index] = run_one(job)
                done += 1
                progress(done, n, rows[job.index])
        else:
            os.environ.setdefault("OMP_NUM_THREADS", "1")  # no thread oversubscription across processes
            with ProcessPoolExecutor(max_workers=procs) as pool:
                futures = {pool.submit(run_one, job): job for job in jobs}
                try:
                    for fut in as_completed(futures):
                        job = futures[fut]
                        try:
                            rows[job.index] = fut.result()
                        except Exception as exc:  # the worker process itself died (e.g. out of memory)
                            rows[job.index] = {**dict.fromkeys(COLUMNS, ""), "file": job.label, "status": "error",
                                               "error": f"worker crashed: {describe(exc)}", "seconds": 0.0}
                        done += 1
                        progress(done, n, rows[job.index])
                except KeyboardInterrupt:
                    pool.shutdown(wait=False, cancel_futures=True)
                    raise
    except KeyboardInterrupt:
        interrupted = True
        print("\ninterrupted: writing the summary for the files finished so far", file=sys.stderr)
    for job in jobs:
        if rows[job.index] is None:
            rows[job.index] = {**dict.fromkeys(COLUMNS, ""), "file": job.label, "status": "cancelled",
                               "error": "batch interrupted", "seconds": 0.0}

    summary = out_dir / f"{SUMMARY_STEM}.{a.format}"
    write_summary(rows, summary, a.format)
    ok = [r for r in rows if r["status"] == "ok"]
    total = sum(r["total_kwh"] for r in ok)
    excess = sum(r["excess_kwh"] for r in ok)
    print(f"Done in {time.perf_counter() - t0:.1f} s: {len(ok)} of {n} analysed, {n - len(ok)} failed. "
          f"{sum(r['findings'] for r in ok)} findings, {excess:,.2f} kWh excess"
          + (f" of {total:,.2f} kWh ({100 * excess / total:.2f} %)" if total > 0 else "")
          + f". Summary: {summary}", flush=True)
    if interrupted:
        return 130
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
