"""Official deliverable: the findings table in the organisers' format, plus evidence and
savings sheets for the jury."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def to_excel(result: dict, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(result["table"])
    detail = pd.DataFrame(
        [
            {
                "№": f["no"],
                "Növ": f["kind"],
                "Sinif": f["cls"],
                "Başlanğıc": f["start"],
                "Son": f["end"],
                "Günün hissəsi": f["part"],
                "Artıq kVt·saat": f["kwh"],
                "Saat sayı": f["hours"],
                "z": f["z"],
                "Etibar": f["confidence"],
                "Avadanlıq": f["equipment"],
                "Tədbir": f["action"],
                "Xəbərdarlıq tarixi (replay)": f["alarm_date"],
                "Qənaət, aşağı": f["saved_kwh"]["low"],
                "Qənaət, əsas": f["saved_kwh"]["base"],
                "Qənaət, yuxarı": f["saved_kwh"]["high"],
            }
            for f in result["findings"]
        ]
    )
    s = result["summary"]
    summary = pd.DataFrame(
        [
            ["Fayl", result["source"]],
            ["Dövr", f"{result['meta']['start']} – {result['meta']['end']}"],
            ["Ümumi sərf, kVt·saat", result["meta"]["total_kwh"]],
            ["Aşkarlanan israf, kVt·saat", s["waste_kwh"]],
            ["İsraf payı, %", s["waste_pct"]],
            ["Qənaət (aşağı / əsas / yuxarı), kVt·saat",
             f"{s['saved_kwh']['low']:.0f} / {s['saved_kwh']['base']:.0f} / {s['saved_kwh']['high']:.0f}"],
            ["Qənaət (əsas), AZN/il", s["saved_azn"]["base"]],
            ["Tarif", s["assumptions"]["tariff"]],
            ["Xəbərdarlıq qaydası", s["assumptions"]["alarm"]],
            ["Düzəliş payı", s["assumptions"]["fixability"]],
            ["Model MAE (təmiz saatlar), kVt·saat", result["model"]["ensemble_mae"]],
            ["Hesablama vaxtı, s", result["runtime_s"]],
        ],
        columns=["Göstərici", "Dəyər"],
    )
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        table.to_excel(xw, sheet_name="Tapıntılar", index=False)
        detail.to_excel(xw, sheet_name="Təfərrüat və qənaət", index=False)
        summary.to_excel(xw, sheet_name="Xülasə", index=False)
        for ws in xw.book.worksheets:
            for c in ws[1]:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="1F4E79")
                c.alignment = Alignment(wrap_text=True, vertical="center")
            for i, col in enumerate(ws.columns, start=1):
                width = max(len(str(c.value or "")) for c in col)
                ws.column_dimensions[get_column_letter(i)].width = min(max(10, width * 0.9), 70)
                for c in col[1:]:
                    c.alignment = Alignment(wrap_text=True, vertical="top")
            ws.freeze_panes = "A2"
    return path


def to_csv(result: dict, path: str | Path) -> Path:
    path = Path(path)
    pd.DataFrame(result["table"]).to_csv(path, index=False, encoding="utf-8-sig")
    return path
