"""Dry run of the final: unseen files in the organizers' format, through the app's HTTP API, scored by the jury's rules.

    python -m ml.dryrun --n 10                                  # local API at http://127.0.0.1:8765
    python -m ml.dryrun --n 10 --url https://energy360.artoghrul.com --building b_x

For each held-out synthetic year (``bench.is_test``; never used for training or tuning) it writes an Excel
workbook laid out exactly like the organizers' 2025 file (title block, header on row 10, the same 8 columns),
uploads it the way the web app does, downloads the official findings table from ``/export`` (the file the
jury receives) and scores it with ``bench.score``: period overlap, length ≤ 2× the true period, exact part of
day, kWh within ±30 %. Upload-to-table time is measured per file.

Files and truths are kept in ``ml/data/dryrun/`` so a run can be repeated or inspected by hand.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import httpx
import numpy as np
from openpyxl import Workbook, load_workbook

from . import bench, synth

OUT = synth.CACHE / "dryrun"
TITLE = [
    ("HAKATON ÜÇÜN ENERJİ İSTEHLAKI DATASETİ ({y})",),
    ("Obyektin adı:", "Sınaq binası {seed} — sintetik il (quru məşq)", None, None, "Obyektin təyinatı:", "İnzibati / dövlət binası"),
    ("Obyektin sahəsi (m²):", 18600, None, None, "İşçi sayı:", "{staff} (ştat) / qeyri-iş günləri növbətçi heyət"),
    ("İş günləri:", "Bazar ertəsi – cümə (binanın iş təqviminə görə qeyri-iş günləri istisna)", None, None, "İş saatları:", "08:00 - 18:00"),
    ("Məlumatların əhatə etdiyi dövr:", "{start} / {end}", None, None, "Məlumat intervalı:", "1 saatlıq "),
    ("Əsas enerji istehlak edən sistem və avadanlıqlar:", "Mərkəzi çiller/VRF soyutma, qazanxana ilə isitmə, işıqlandırma, AHU ventilyasiyası"),
    ('Qeyd: "Saat" sütunu saatlıq intervalın başlanğıcını göstərir (məs., 08:00 = 08:00–08:59).',),
    (),
    ("ENERJİ İSTEHLAKI MƏLUMATLARI",),
]
HEADER = ("Tarix", "Saat", "Elektrik enerjisi sərfiyyatı (kVt·saat)", "İş / qeyri-iş günü", "İş / qeyri-iş saatı",
          "Xarici temperatur (°C)", "İşçi / istifadəçi sayı (mövcuddursa)", "Qeyd (mövcuddursa)")


def write_year(seed: int, src: dict) -> tuple[Path, list[dict]]:
    df, staff, truths, info, _ = synth.make_year(seed, src)
    y = str(df["ts"].iat[0].year)
    fill = dict(y=y, seed=seed, staff=staff, start=str(df["ts"].iat[0].date()), end=str(df["ts"].iat[-1].date()))
    wb = Workbook()
    ws = wb.active
    ws.title = "Dataset"
    for row in TITLE:
        ws.append([c.format(**fill) if isinstance(c, str) else c for c in row])
    ws.append(HEADER)
    work, h = df["work"].to_numpy(bool), df["h"].to_numpy()
    for i, r in enumerate(df.itertuples()):
        day = "İş günü" if work[i] else "Qeyri-iş günü"
        hour = "Qeyri-iş günü" if not work[i] else ("İş saatı" if 8 <= h[i] < 18 else "Qeyri-iş saatı")
        ws.append([r.ts.strftime("%Y-%m-%d"), r.ts.strftime("%H:00"), round(float(r.kwh), 2), day, hour,
                   round(float(r.temp), 1), int(r.occ), None])
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"year_{seed}.xlsx"
    wb.save(path)
    truth = [dict(t) for t in info["truths"]]
    (OUT / f"year_{seed}.truth.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1))
    return path, truth


def read_table(data: bytes) -> list[dict]:
    """The official findings workbook → rows for bench.score."""
    p = OUT / "_export.xlsx"
    p.write_bytes(data)
    ws = load_workbook(p, read_only=True).worksheets[0]
    rows, cols = [], None
    for r in ws.iter_rows(values_only=True):
        if cols is None:
            if r and any(isinstance(c, str) and c.startswith("Başlanğıc") for c in r):
                cols = {str(c).split(",")[0].strip(): i for i, c in enumerate(r) if c}
            continue
        if not r or r[cols["Başlanğıc tarixi"]] is None:
            continue
        kwh_col = next(i for k, i in cols.items() if k.startswith("Artıq"))
        rows.append(dict(start=str(r[cols["Başlanğıc tarixi"]])[:10], end=str(r[cols["Son tarix"]])[:10],
                         part=str(r[cols["Günün hissəsi"]]).strip(), kwh=float(str(r[kwh_col]).replace(" ", "").replace(",", "."))))
    return rows


def run_one(client: httpx.Client, url: str, building: str, path: Path) -> tuple[list[dict], float, dict]:
    t0 = time.time()
    with path.open("rb") as f:
        r = client.post(f"{url}/api/analyses/upload", data={"building_id": building},
                        files={"hourly": (path.name, f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    r.raise_for_status()
    meta = r.json()
    x = client.get(f"{url}/api/analyses/{meta['analysis_id']}/export", params={"format": "xlsx"})
    x.raise_for_status()
    return read_table(x.content), time.time() - t0, meta


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10, help="held-out years to run")
    ap.add_argument("--url", default="http://127.0.0.1:8765")
    ap.add_argument("--building", default="b_a")
    ap.add_argument("--user", default="u_engineer")
    a = ap.parse_args(argv)
    src = synth.source()
    seeds = [s for s in range(100000, 200000) if bench.is_test(s)][: a.n]
    found = kwh_ok = n_truth = false = 0
    times, lines = [], []
    with httpx.Client(headers={"X-User-Id": a.user}, timeout=180) as client:
        for seed in seeds:
            path, truth = write_year(seed, src)
            rows, sec, meta = run_one(client, a.url, a.building, path)
            res, n_false = bench.score(rows, truth)
            f = sum(r["found"] for r in res)
            k = sum(r.get("kwh_ok", False) for r in res)
            found, kwh_ok, n_truth, false = found + f, kwh_ok + k, n_truth + len(truth), false + n_false
            times.append(sec)
            lines.append(f"  year {seed}: {len(truth)} planted, {f} found, {k} kWh ±30 %, {len(rows)} rows ({n_false} false), {sec:.1f} s")
            print(lines[-1], flush=True)
    summary = dict(files=len(seeds), planted=n_truth, recall=round(found / max(n_truth, 1), 3),
                   kwh30=round(kwh_ok / max(n_truth, 1), 3), false_rows_per_file=round(false / len(seeds), 2),
                   median_seconds=round(float(np.median(times)), 1), max_seconds=round(max(times), 1), url=a.url)
    print(json.dumps(summary, indent=1))
    (OUT / "summary.json").write_text(json.dumps(dict(summary, lines=lines), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
