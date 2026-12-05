"""Canonical 7-column XLSX and UTF-8-BOM CSV exporter for Energy360 findings."""

from __future__ import annotations

import argparse
import csv
from datetime import date
import io
from pathlib import Path
import sys
from typing import Iterable, Mapping, Sequence

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import eval_rubric as er


def prepare_export_rows(
    items: Iterable[er.TableRow | Mapping[str, object]],
    include_rejected: bool = False,
) -> list[er.TableRow]:
    """Filter out rejected findings (unless requested) and re-number row_no 1..K."""
    prepared: list[er.TableRow] = []
    for item in items:
        if isinstance(item, er.TableRow):
            sd, ed = item.start_date, item.end_date
            pod = item.part_of_day
            kwh = float(item.excess_kwh)
            cause = item.cause
            evidence = item.evidence
            status = None
        else:
            decision = item.get("decision")
            if isinstance(decision, Mapping):
                status = decision.get("status")
            else:
                status = item.get("status")
            if not include_rejected and status == "rejected":
                continue
            raw_sd = item["start_date"]
            raw_ed = item["end_date"]
            sd = raw_sd if isinstance(raw_sd, date) else date.fromisoformat(str(raw_sd)[:10])
            ed = raw_ed if isinstance(raw_ed, date) else date.fromisoformat(str(raw_ed)[:10])
            pod = str(item["part_of_day"])
            kwh = float(item["excess_kwh"])
            cause = str(item.get("cause", ""))
            evidence = str(item.get("evidence", ""))

        if len(prepared) >= er.MAX_ROWS:
            break
        prepared.append(
            er.TableRow(
                row_no=len(prepared) + 1,
                start_date=sd,
                end_date=ed,
                part_of_day=pod,
                excess_kwh=round(kwh, 2),
                cause=cause,
                evidence=evidence,
            )
        )
    return prepared


def export_rows(rows: Sequence[er.TableRow], format: str = "xlsx") -> bytes:
    """Serialize validated official TableRow items to XLSX or UTF-8-SIG CSV bytes."""
    fmt = format.strip().lower()
    if fmt not in {"xlsx", "csv"}:
        raise ValueError(f"Unsupported export format: {format!r}. Expected 'xlsx' or 'csv'.")

    row_list = [
        er.TableRow(
            row_no=idx,
            start_date=r.start_date,
            end_date=r.end_date,
            part_of_day=r.part_of_day,
            excess_kwh=round(float(r.excess_kwh), 2),
            cause=r.cause,
            evidence=r.evidence,
        )
        for idx, r in enumerate(rows, 1)
    ]
    errors = er.validate_table_rows(row_list)
    if errors:
        raise ValueError("; ".join(errors))

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\r\n")
        writer.writerow(er.OFFICIAL_COLUMNS)
        for r in row_list:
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
        return buf.getvalue().encode("utf-8-sig")

    wb = Workbook()
    ws = wb.active
    ws.title = "Tapıntılar"
    ws.append(list(er.OFFICIAL_COLUMNS))

    header_fill = PatternFill(fill_type="solid", fgColor="10202E")
    header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
    body_font = Font(name="Segoe UI", size=10, color="10202E")
    thin_side = Side(border_style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    for col_idx in range(1, len(er.OFFICIAL_COLUMNS) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center" if col_idx <= 5 else "left", vertical="center", wrap_text=True)
        cell.border = cell_border
    ws.row_dimensions[1].height = 26

    for r_idx, r in enumerate(row_list, start=2):
        ws.append(
            [
                int(r.row_no),
                r.start_date.isoformat(),
                r.end_date.isoformat(),
                r.part_of_day,
                round(float(r.excess_kwh), 2),
                r.cause,
                r.evidence,
            ]
        )
        for col_idx in range(1, 8):
            c = ws.cell(row=r_idx, column=col_idx)
            c.font = body_font
            c.border = cell_border
            if col_idx == 1:
                c.alignment = Alignment(horizontal="center", vertical="top")
            elif col_idx in (2, 3, 4):
                c.alignment = Alignment(horizontal="center", vertical="top")
            elif col_idx == 5:
                c.number_format = "#,##0.00"
                c.alignment = Alignment(horizontal="right", vertical="top")
            else:
                c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)

    widths = (6, 15, 15, 16, 22, 44, 62)
    for col_idx, width in enumerate(widths, start=1):
        col_letter = ws.cell(row=1, column=col_idx).column_letter
        ws.column_dimensions[col_letter].width = width
    ws.freeze_panes = "A2"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def load_findings_csv(path: Path) -> list[er.TableRow]:
    with path.open("r", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        header = next(reader)
        if tuple(header) != er.OFFICIAL_COLUMNS:
            raise ValueError(f"Unexpected CSV header: {header}")
        return [
            er.TableRow(
                row_no=int(r[0]),
                start_date=date.fromisoformat(r[1]),
                end_date=date.fromisoformat(r[2]),
                part_of_day=r[3],
                excess_kwh=float(r[4]),
                cause=r[5],
                evidence=r[6],
            )
            for r in reader
        ]


def run_self_tests() -> None:
    findings_path = HERE / "findings_v2.csv"
    rows = load_findings_csv(findings_path)
    assert len(rows) == 25

    # 1. CSV UTF-8-SIG BOM & Azerbaijani characters check
    csv_bytes = export_rows(rows, "csv")
    assert csv_bytes.startswith(b"\xef\xbb\xbf"), "CSV must start with UTF-8 BOM for Windows Excel"
    decoded = csv_bytes.decode("utf-8-sig")
    parsed = list(csv.reader(io.StringIO(decoded)))
    assert tuple(parsed[0]) == er.OFFICIAL_COLUMNS
    assert len(parsed) == 26
    assert "iş saatları" in decoded and "qeyri-iş günü" in decoded

    # 2. XLSX round-trip & numeric kWh check
    xlsx_bytes = export_rows(rows, "xlsx")
    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
    ws = wb["Tapıntılar"]
    ws_rows = list(ws.iter_rows(values_only=True))
    assert tuple(ws_rows[0]) == er.OFFICIAL_COLUMNS
    assert len(ws_rows) == 26
    assert isinstance(ws_rows[1][4], (int, float))
    assert abs(sum(float(r[4]) for r in ws_rows[1:]) - sum(r.excess_kwh for r in rows)) < 0.01

    # 3. Rejected row filtering & 1..K re-indexing
    dict_items = [
        {
            "start_date": r.start_date.isoformat(),
            "end_date": r.end_date.isoformat(),
            "part_of_day": r.part_of_day,
            "excess_kwh": r.excess_kwh,
            "cause": r.cause,
            "evidence": r.evidence,
            "decision": {"status": "rejected"} if r.row_no in (3, 10) else {"status": "approved"},
        }
        for r in rows
    ]
    filtered = prepare_export_rows(dict_items, include_rejected=False)
    assert len(filtered) == 23
    assert [r.row_no for r in filtered] == list(range(1, 24))

    # 4. Validator error -> ValueError (for FastAPI 422 mapping)
    bad_row = [er.TableRow(1, date(2025, 5, 1), date(2025, 5, 1), "iş saatları", 100.0, "x", "   ")]
    try:
        export_rows(bad_row, "csv")
        raise AssertionError("Expected ValueError for empty evidence")
    except ValueError:
        pass

    try:
        export_rows(rows * 2, "xlsx")
        raise AssertionError("Expected ValueError for >25 rows")
    except ValueError:
        pass

    print("EXPORTER SELF-TEST OK (5/5)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="Run exporter unit tests")
    parser.add_argument("--input-csv", type=Path, default=HERE / "findings_v2.csv")
    parser.add_argument("--output", type=Path, help="Optional output .xlsx or .csv path")
    args = parser.parse_args()

    if args.self_test:
        run_self_tests()
        if not args.output:
            return

    if args.output:
        rows = load_findings_csv(args.input_csv)
        fmt = args.output.suffix.lstrip(".").lower()
        args.output.write_bytes(export_rows(rows, fmt))
        print(f"Wrote {len(rows)} rows to {args.output}")
    elif not args.self_test:
        parser.print_help()


if __name__ == "__main__":
    main()
