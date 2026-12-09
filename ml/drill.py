"""Rehearsal for the final: practice files in the organisers' exact format, with hidden answers, and a scorer.

    python -m ml.drill make --out ~/Desktop/energy360-drill          # 3 practice years (held-out seeds)
    python -m ml.drill score ~/Desktop/energy360-drill/answers/drill-1.json Energy360.xlsx

`make` writes, per practice year, the hourly workbook and the equipment workbook laid out like the organisers'
files (same title rows, column names, text dates and hours), plus the answer file in answers/ (do not open it
before scoring). `score` reads a findings table (xlsx or csv, the official 7 columns) and grades it with the jury
rules from the brief: the period overlaps the truth, is at most 2× as long, the part of day is exact; split rows of
one truth are merged and their kWh summed; kWh within ±30 % earns the bonus; rows without evidence do not count.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(os.environ.get("E360_DATA_DIR", Path.home() / "dev/fullstack-projects/socar-energy-hackathon/data"))
HOURLY = DATA / "Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx"
EQUIP = DATA / "Avadanliqlar_Uzre_Illik_Istehlak_2025_v2.xlsx"
FIRST_ROW = 11  # data starts here in the organisers' workbook (header on row 10)
SEEDS = [100, 270, 180]  # held-out years (seed % 5 == 0) with long and short problems; the engine alone misses some in each


def write_hourly(df: pd.DataFrame, path: Path):
    import openpyxl

    wb = openpyxl.load_workbook(HOURLY)
    ws = wb.active
    for i, row in enumerate(df.itertuples(index=False)):
        r = FIRST_ROW + i
        h = int(row.h)
        work = bool(row.work)
        part = "Qeyri-iş günü" if not work else ("İş saatı" if 8 <= h < 18 else "Qeyri-iş saatı")
        vals = [str(pd.Timestamp(row.date).date()), f"{h:02d}:00", round(float(row.kwh), 2),
                "İş günü" if work else "Qeyri-iş günü", part, round(float(row.temp), 1), int(round(float(row.occ))), None]
        for c, v in enumerate(vals, 1):
            ws.cell(row=r, column=c, value=v)
    wb.save(path)


def write_equipment(total: float, path: Path):
    import openpyxl

    wb = openpyxl.load_workbook(EQUIP)
    ws = wb.active
    rows = [r for r in range(1, ws.max_row + 1) if isinstance(ws.cell(row=r, column=2).value, (int, float))]
    orig = {r: float(ws.cell(row=r, column=2).value) for r in rows}
    tot_row = max(rows, key=lambda r: orig[r])  # the CƏMİ row is the largest
    k = total / orig[tot_row]
    for r in rows:
        ws.cell(row=r, column=2, value=round(orig[r] * k, 2))
    wb.save(path)


def make(out: Path, seeds: list[int]):
    from ml import synth

    out = out.expanduser()
    (out / "answers").mkdir(parents=True, exist_ok=True)
    src = synth.source()
    for n, seed in enumerate(seeds, 1):
        raw, staff, _t, info, _E = synth.make_year(seed, src)
        write_hourly(raw, out / f"drill-{n}_Dataset.xlsx")
        write_equipment(float(raw["kwh"].sum()), out / f"drill-{n}_Avadanliqlar.xlsx")
        truths = [dict(t) for t in info["truths"]]
        (out / "answers" / f"drill-{n}.json").write_text(json.dumps(dict(seed=seed, truths=truths), ensure_ascii=False, indent=1, default=str))
        print(f"drill-{n}: {len(truths)} hidden problems  ({out / f'drill-{n}_Dataset.xlsx'})")
    (out / "README.txt").write_text(
        "Energy360 rehearsal: three practice years in the organisers' format.\n"
        "1. Upload drill-N_Dataset.xlsx (+ drill-N_Avadanliqlar.xlsx) in Energy360, review, export the final table.\n"
        "2. Score it:  .venv/bin/python -m ml.drill score answers/drill-N.json <your table .xlsx or .csv>\n"
        "Do not open answers/ before scoring.\n", encoding="utf-8")


def read_table(path: Path) -> list[dict]:
    if path.suffix.lower() == ".csv":
        t = pd.read_csv(path, encoding="utf-8-sig")
    else:
        t = pd.read_excel(path)
    cols = list(t.columns)
    need = ["Başlanğıc tarixi", "Son tarix", "Günün hissəsi", "Artıq istehlak, kVt·saat", "Sübut (qısa)"]
    miss = [c for c in need if c not in cols]
    if miss:
        raise SystemExit(f"Columns missing: {miss}")
    rows = []
    for _, r in t.iterrows():
        ev = str(r["Sübut (qısa)"] if pd.notna(r["Sübut (qısa)"]) else "").strip()
        rows.append(dict(start=str(pd.Timestamp(r["Başlanğıc tarixi"]).date()), end=str(pd.Timestamp(r["Son tarix"]).date()),
                         part=str(r["Günün hissəsi"]).strip(), kwh=float(r["Artıq istehlak, kVt·saat"]), evidence=ev))
    return rows


def score_file(answer: Path, table: Path, quiet: bool = False) -> dict:
    from ml import bench

    truths = json.loads(Path(answer).read_text())["truths"]
    rows = read_table(Path(table))
    if len(rows) > 25:
        print(f"WARNING: {len(rows)} rows, the brief allows at most 25")
    counted = [r for r in rows if r["evidence"]]
    res, false_rows = bench.score(counted, truths)
    found = sum(x["found"] for x in res)
    ok = sum(x["kwh_ok"] for x in res)
    out = dict(problems=len(truths), found=found, kwh_ok=ok, false_rows=false_rows, rows=len(rows),
               no_evidence=len(rows) - len(counted), objective=found + 0.5 * ok - 0.25 * false_rows)
    if not quiet:
        extra = f", {out['no_evidence']} rows without evidence (not counted)" if out["no_evidence"] else ""
        print(f"{found}/{len(truths)} problems found, kWh within ±30 % on {ok}, {false_rows} rows matched nothing{extra}")
        print(f"score (found + 0.5·kWh-ok − 0.25·false; our weights, the jury's are not published): {out['objective']:.2f}")
        print("\nThe hidden problems:")
        for t, x in zip(truths, res):
            mark = "FOUND" if x["found"] else "missed"
            kw = f", your kWh {x['kwh_found']:.0f} ({'ok' if x['kwh_ok'] else 'outside ±30 %'})" if x["found"] else ""
            print(f"  {mark:6s} {t['start']} – {t['end']}  {t['part']:14s} {t['kwh']:8.0f} kWh  ({t['type']}){kw}")
    return out


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--out", default="~/Desktop/energy360-drill")
    m.add_argument("--seeds", default=",".join(map(str, SEEDS)))
    s = sub.add_parser("score")
    s.add_argument("answer")
    s.add_argument("table")
    a = ap.parse_args()
    if a.cmd == "make":
        make(Path(a.out), [int(x) for x in a.seeds.split(",")])
    else:
        score_file(Path(a.answer), Path(a.table))


if __name__ == "__main__":
    main()
