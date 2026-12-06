"""CLI: python -m sentinel analyze <file.xlsx> [--equipment eq.xlsx] [-o out/] [--tariff 0.125]"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import export, pipeline


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="sentinel", description="Energy360 Sentinel: enerji israfının aşkarlanması")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="Excel faylını təhlil et, tapıntılar cədvəlini çıxar")
    a.add_argument("file")
    a.add_argument("--equipment", default=None)
    a.add_argument("-o", "--out", default="out")
    a.add_argument("--tariff", type=float, default=pipeline.DEFAULT_TARIFF)
    a.add_argument("--json", action="store_true", help="tam nəticəni JSON kimi də yaz")
    args = p.parse_args(argv)

    res = pipeline.run(args.file, args.equipment, args.tariff)
    out = Path(args.out)
    stem = Path(args.file).stem
    xlsx = export.to_excel(res, out / f"{stem}_tapintilar.xlsx")
    csv = export.to_csv(res, out / f"{stem}_tapintilar.csv")
    if args.json:
        (out / f"{stem}_result.json").write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")

    m, s = res["meta"], res["summary"]
    print(f"Fayl: {res['source']}  ({m['hours']} saat, {m['start']} – {m['end']}, cəm {m['total_kwh']:,.0f} kVt·saat)")
    for i in res["issues"]:
        print(f"  ! {i}")
    print(f"Model: MAE {res['model']['ensemble_mae']} kVt·saat/saat, təmiz saatlar {res['model']['clean_share']:.0%}")
    print(f"\n{'№':>2}  {'Başlanğıc':10}  {'Son':10}  {'Günün hissəsi':14} {'kVt·saat':>9}  Səbəb")
    for r in res["table"]:
        print(f"{r['№']:>2}  {r['Başlanğıc tarixi']}  {r['Son tarix']}  {r['Günün hissəsi']:14} "
              f"{r['Artıq istehlak, kVt·saat']:>9,}  {r['Ehtimal olunan səbəb'][:70]}")
    print(f"\nİsraf: {s['waste_kwh']:,.0f} kVt·saat ({s['waste_pct']}%).  Qənaət (aşağı/əsas/yuxarı): "
          f"{s['saved_kwh']['low']:,.0f} / {s['saved_kwh']['base']:,.0f} / {s['saved_kwh']['high']:,.0f} kVt·saat "
          f"≈ {s['saved_azn']['base']:,.0f} AZN/il (əsas)")
    print(f"Nəticə: {xlsx}\n        {csv}\nVaxt: {res['runtime_s']} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
