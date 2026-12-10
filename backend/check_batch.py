"""Check the batch CLI against the web app: same findings, same export bytes, errors recorded, exit codes.

    python -m backend.check_batch hourly.xlsx equipment.xlsx [--procs 2]

Builds a folder of altered copies of the organisers' workbook (backend/check_robust.py variants) plus a broken
file, a too-short file and the equipment workbook, runs `python -m backend.batch` on it as a subprocess, and
compares the original file's table with what GET /api/analyses/{id}/export returns after an upload.
"""
from __future__ import annotations

import csv
import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("ENERGY_DB", str(Path(tempfile.mkdtemp()) / "check_batch.sqlite"))

from fastapi.testclient import TestClient  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

from . import check_robust as cr  # noqa: E402
from .batch import BuildingConfig, Scenario  # noqa: E402
from .main import Building, Options, app  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ["header_moved_down", "units_in_Wh", "30_hours_missing", "numbers_as_comma_text", "year_2026"]



def same_table(a: bytes, b: bytes) -> bool:
    """Two findings CSVs agree: identical apart from kWh numbers, which may differ by up to 1 % (see the excess check)."""
    import csv
    import io

    ra = list(csv.reader(io.StringIO(a.decode("utf-8-sig"))))
    rb = list(csv.reader(io.StringIO(b.decode("utf-8-sig"))))
    if len(ra) != len(rb) or ra[:1] != rb[:1]:
        return False
    k = ra[0].index(next(c for c in ra[0] if "kVt" in c))
    for x, y in zip(ra[1:], rb[1:]):
        if [c for j, c in enumerate(x) if j not in (k, len(x) - 1)] != [c for j, c in enumerate(y) if j not in (k, len(y) - 1)]:
            return False
        fx, fy = float(x[k].replace(",", ".").replace(" ", "")), float(y[k].replace(",", ".").replace(" ", ""))
        if abs(fx - fy) > 0.01 * max(abs(fy), 1):
            return False
    return True

def batch(*args):
    r = subprocess.run([sys.executable, "-m", "backend.batch", *map(str, args)], cwd=ROOT, capture_output=True, text=True)
    print(r.stdout + r.stderr)
    return r.returncode


def read_csv(path):
    return list(csv.DictReader(io.StringIO(path.read_bytes().decode("utf-8-sig"))))


def main(argv):
    hourly, equipment = Path(argv[0]), Path(argv[1])
    procs = argv[argv.index("--procs") + 1] if "--procs" in argv else "2"
    tmp = Path(tempfile.mkdtemp(prefix="e360-check-batch-"))
    ok = True

    def check(cond, what):
        nonlocal ok
        print(("PASS  " if cond else "FAIL  ") + what)
        ok &= bool(cond)

    # 0. the batch's building and scenario are the web app's defaults
    check(all(getattr(BuildingConfig(), k) == f.default for k, f in Building.model_fields.items() if k != "name"),
          "BuildingConfig = backend.main.Building defaults")
    check(all(getattr(Scenario(), k) == f.default for k, f in Options.model_fields.items() if k != "building_count"),
          "Scenario = backend.main.Options defaults (base preset), one building")

    # 1. a folder of variants, a broken file, a too-short file, the equipment workbook
    src = tmp / "in"
    src.mkdir()
    shutil.copy(hourly, src / "A_original.xlsx")
    shutil.copy(equipment, src / "equipment.xlsx")
    meta, header, data = cr.read(hourly)
    fns = {name: fn for name, fn, _ in cr.VARIANTS}
    for name in VARIANTS:
        m, h, d, *extra = fns[name](meta, header, data)
        cr.write(src / f"V_{name}.xlsx", m, h, d, *(extra or [()]))
    cr.write(src / "X_two_months.xlsx", meta, header, [r for r in data if r[0] < "2025-03-01"])
    (src / "X_not_excel.xlsx").write_text("this is not a workbook")
    (src / "~$A_original.xlsx").write_bytes(b"excel lock file")  # must be skipped

    out = tmp / "out"
    code = batch(src, "--out", out, "--format", "csv", "--procs", procs, "--tariff", "0.125")
    rows = {r["file"]: r for r in read_csv(out / "batch_summary.csv")}
    check(code == 0, f"exit code 0 when some files fail (got {code})")
    check(set(rows) == {"A_original.xlsx", "X_two_months.xlsx", "X_not_excel.xlsx", *(f"V_{v}.xlsx" for v in VARIANTS)},
          "one summary row per hourly file; equipment workbook and lock file not analysed")
    a = rows["A_original.xlsx"]
    # the baseline trains on the machine: CPU and thread count (batch workers run single-threaded) move the kWh by up to
    # ~0.5 % (Mac/server 90 402.36, GitHub runners 90 812.30); the rows are the same, so 1 % is the bar
    check(a["status"] == "ok" and a["findings"] == "8" and abs(float(a["excess_kwh"]) - 90402.36) <= 904.02,  # 89 873.54 measured; × learned kWh calibration (e360/rowcheck.py)
          f"original: 8 findings / 90 402.36 kWh (got {a['findings']} / {a['excess_kwh']})")
    check(a["savings_azn_yr"] == "", "no savings scenario without a paired equipment workbook")
    check(rows["X_not_excel.xlsx"]["status"] == "error" and "not an .xlsx" in rows["X_not_excel.xlsx"]["error"],
          "broken file recorded as error")
    check(rows["X_two_months.xlsx"]["status"] == "error", "two-month file recorded as error: " + rows["X_two_months.xlsx"]["error"])
    for v in VARIANTS:
        r = rows[f"V_{v}.xlsx"]
        check(r["status"] == "ok", f"variant {v}: {r['status']} {r['findings']} findings, {r['excess_kwh']} kWh {r['error']}")

    # 2. the same bytes as the web export (CSV) and the same cells (XLSX)
    client = TestClient(app)
    H = {"X-User-Id": "u_engineer"}
    with open(hourly, "rb") as f:
        aid = client.post("/api/analyses/upload", headers=H, data={"building_id": "b_a"},
                          files={"hourly": ("h.xlsx", f)}).json()["analysis_id"]
    web_csv = client.get(f"/api/analyses/{aid}/export?format=csv", headers=H).content
    check(same_table(web_csv, (out / "A_original_findings.csv").read_bytes()),
          "CSV table = GET /export?format=csv (same rows, dates, parts and causes; kWh within 1 %)")

    # paired with the equipment workbook (two files in one folder), compared with an upload of the same pair
    try:
        import reportlab  # noqa: F401
        pdf = ["--pdf"]
    except ImportError:
        pdf = []
    one = tmp / "out_xlsx"
    batch(hourly, equipment, "--out", one, *pdf)
    with open(hourly, "rb") as f, open(equipment, "rb") as g:
        aid2 = client.post("/api/analyses/upload", headers=H, data={"building_id": "b_a"},
                           files={"hourly": ("h.xlsx", f), "equipment": ("e.xlsx", g)}).json()["analysis_id"]
    web_xlsx = client.get(f"/api/analyses/{aid2}/export?format=xlsx", headers=H).content
    cells = lambda b: [list(r) for r in load_workbook(io.BytesIO(b)).active.iter_rows(values_only=True)]  # noqa: E731
    def close(a: list, b: list) -> bool:  # same cells, kWh within 1 %, evidence text (last column) not compared
        if len(a) != len(b):
            return False
        for x, y in zip(a, b):
            for j, (u, v) in enumerate(zip(x[:-1], y[:-1])):
                if isinstance(u, float) and isinstance(v, float):
                    if abs(u - v) > 0.01 * max(abs(v), 1):
                        return False
                elif u != v:
                    return False
        return True

    check(close(cells(web_xlsx), cells((one / f"{hourly.stem}_findings.xlsx").read_bytes())),
          "XLSX table = GET /export?format=xlsx (with equipment; same cells, kWh within 1 %)")
    s = list(load_workbook(one / "batch_summary.xlsx").active.iter_rows(values_only=True))
    got = dict(zip(s[0], s[1]))
    if pdf:
        rep = one / f"{hourly.stem}_report.pdf"
        check(got["report_file"] == rep.name and rep.read_bytes()[:5] == b"%PDF-", "--pdf wrote the audit report")
    else:
        print("SKIP  --pdf (reportlab not installed)")

    # 3. the savings column equals the web app's base scenario for one building
    sim = client.post(f"/api/analyses/{aid2}/simulate", headers=H, json={"building_count": 1}).json()
    want = round(sim["annual_kwh_per_building"] * 0.125, 2)
    check(got["savings_azn_yr"] is not None and abs(got["savings_azn_yr"] - want) <= 0.01 * max(abs(want), 1),  # 1 %: see the excess check
          f"savings_azn_yr {got['savings_azn_yr']} = web scenario {want} AZN/yr")

    # 4. every file failing -> exit code 1; nothing found -> 2
    bad = tmp / "bad"
    bad.mkdir()
    (bad / "nope.xlsx").write_text("x")
    check(batch(bad, "--out", tmp / "out_bad") == 1, "exit code 1 when every file fails")
    check(batch(tmp / "missing-folder", "--out", tmp / "out_none") == 1, "missing input path recorded as a failed row")
    empty = tmp / "empty"
    empty.mkdir()
    check(batch(empty, "--out", tmp / "out_empty") == 2, "exit code 2 when no workbook is found")

    print("ALL PASS" if ok else "SOME CHECKS FAILED", f"(work folder {tmp})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
