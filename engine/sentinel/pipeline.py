"""One call from file to result: ingest → shadow building → detect → classify → replay."""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import baseline as bl
from . import classify as cl
from . import detect as dt
from . import ingest
from . import savings as sv

MAX_ROWS = 25
DEFAULT_TARIFF = 0.125  # AZN/kWh — confirm with organisers


def run(path: str | Path, equipment_path: str | Path | None = None, tariff: float = DEFAULT_TARIFF) -> dict:
    ds = ingest.load(path)
    equipment = ingest.load_equipment(equipment_path) if equipment_path else None
    return run_dataset(ds, equipment, tariff)


def run_dataset(ds: ingest.Dataset, equipment: list[dict] | None = None, tariff: float = DEFAULT_TARIFF,
                light: bool = False, keep_state: bool = False) -> dict:
    t0 = time.time()
    df = ds.df
    base = bl.fit(df)
    findings = dt.detect_all(df, base, ds.meta.get("staff"))

    total = float(np.nansum(df["kwh"]))
    floor = max(50.0, 2e-4 * total)
    findings = [f for f in findings if f.kwh >= floor]
    findings.sort(key=lambda f: -f.kwh)
    for f in findings:
        cl.classify(df, base, f, equipment)
    rows = [sv.replay(df, base, f) for f in findings]
    summary = sv.summarize(findings, rows, total, tariff)

    if light:  # bench mode: only what the scorer needs
        return {"table": [{"start": f"{f.start:%Y-%m-%d}", "end": f"{f.end:%Y-%m-%d}", "part": f.part,
                           "kwh": f.kwh, "kind": f.kind} for f in findings[:MAX_ROWS]], "summary": summary}
    out_findings = []
    for i, (f, s) in enumerate(zip(findings, rows), start=1):
        out_findings.append(_finding_json(df, base, f, s, i))

    res = {
        "source": ds.source,
        "meta": ds.meta,
        "issues": ds.issues,
        "model": {
            "balance_heating_c": base.th,
            "balance_cooling_c": base.tc,
            **{k: round(v, 3) for k, v in base.cv_mae.items()},
        },
        "summary": summary,
        "findings": out_findings,
        "table": [_official_row(x) for x in out_findings[:MAX_ROWS]],
        "daily": _daily(df, base),
        "heatmap": _heatmap(df, base),
        "equipment": equipment or [],
        "runtime_s": round(time.time() - t0, 2),
    }
    if keep_state:
        res["_state"] = (df, base.expected)
    return res


def _official_row(x: dict) -> dict:
    return {
        "№": x["no"],
        "Başlanğıc tarixi": x["start"],
        "Son tarix": x["end"],
        "Günün hissəsi": x["part"],
        "Artıq istehlak, kVt·saat": round(x["kwh"]),
        "Ehtimal olunan səbəb": x["cause"],
        "Sübut (qısa)": x["evidence"],
    }


def _finding_json(df: pd.DataFrame, base: bl.Baseline, f: dt.Finding, s: sv.SavingsRow, no: int) -> dict:
    y = df["kwh"].to_numpy(float)
    dates = df["date"].to_numpy()
    # evidence series: same day-part, ±10 days around the finding, daily totals actual vs expected
    lo, hi = f.start - pd.Timedelta(days=10), f.end + pd.Timedelta(days=10)
    if f.kind in ("nonwork_uplift",) or f.part == dt.NONWORK:
        sel = ~df["work"].to_numpy()
    elif f.kind == "allday":
        sel = np.ones(len(df), bool)
    else:
        sel = df["work"].to_numpy() & (df["part"].to_numpy() == f.part)
    in_f = np.zeros(len(df), bool)
    in_f[f.hours] = True
    exp_f = base.expected.copy()
    exp_f[f.hours] = y[f.hours] - f.excess_by_hour  # cross-regime findings use their own reference
    win = sel & (df["date"] >= lo).to_numpy() & (df["date"] <= hi).to_numpy()
    if f.kind == "nonwork_uplift":
        win = in_f
    ser = (
        pd.DataFrame({"date": dates[win], "actual": y[win], "expected": exp_f[win], "flag": in_f[win]})
        .groupby("date")
        .agg(actual=("actual", "sum"), expected=("expected", "sum"), flag=("flag", "max"))
        .reset_index()
    )
    ser["date"] = ser["date"].dt.strftime("%Y-%m-%d")
    # peak day hourly profile (24 h) — what the operator sees when they click the card
    by_day = pd.Series(f.excess_by_hour).groupby(dates[f.hours]).sum()
    peak = by_day.idxmax()
    pm = (df["date"] == peak).to_numpy()
    profile = [
        {"h": int(h), "actual": round(float(a), 1), "expected": round(float(e), 1), "flag": bool(fl)}
        for h, a, e, fl in zip(df["h"][pm], y[pm], exp_f[pm], in_f[pm])
    ]
    return {
        "id": f"F{no}",
        "no": no,
        "kind": f.kind,
        "cls": f.cls,
        "start": f"{f.start:%Y-%m-%d}",
        "end": f"{f.end:%Y-%m-%d}",
        "part": f.part,
        "kwh": round(f.kwh, 1),
        "hours": int(len(f.hours)),
        "z": round(f.z, 1),
        "confidence": f.confidence,
        "cause": f.cause,
        "equipment": f.equipment,
        "action": f.action,
        "evidence": f.evidence,
        "fixability": f.fixability,
        "detail": _jsonable(f.detail),
        "alarm_date": s.alarm_date,
        "days_to_alarm": s.days_to_alarm,
        "saved_kwh": {k: round(v, 1) for k, v in s.saved.items()},
        "series": ser.round(1).to_dict("records"),
        "peak_day": f"{peak:%Y-%m-%d}",
        "profile": profile,
    }


def _jsonable(d):
    if isinstance(d, dict):
        return {str(k): _jsonable(v) for k, v in d.items()}
    if isinstance(d, (list, tuple)):
        return [_jsonable(v) for v in d]
    if isinstance(d, (bool, np.bool_)):
        return bool(d)
    if isinstance(d, (np.floating, float)):
        return None if np.isnan(d) else round(float(d), 3)
    if isinstance(d, np.integer):
        return int(d)
    if isinstance(d, (pd.Timestamp,)):
        return f"{d:%Y-%m-%d}"
    return d


def _daily(df: pd.DataFrame, base: bl.Baseline) -> list[dict]:
    t = pd.DataFrame(
        {"date": df["date"], "kwh": df["kwh"], "exp": base.expected, "temp": df["temp"], "work": df["work"]}
    ).groupby("date").agg(kwh=("kwh", "sum"), expected=("exp", "sum"), temp=("temp", "mean"), work=("work", "first"))
    t = t.reset_index()
    t["date"] = t["date"].dt.strftime("%Y-%m-%d")
    return t.round(1).to_dict("records")


def _heatmap(df: pd.DataFrame, base: bl.Baseline) -> dict:
    z = (df["kwh"].to_numpy(float) - base.expected) / base.sigma
    m = pd.DataFrame({"date": df["date"], "h": df["h"], "z": np.clip(np.nan_to_num(z), -8, 8)}).pivot(
        index="date", columns="h", values="z"
    )
    return {"dates": [f"{d:%Y-%m-%d}" for d in m.index], "z": np.round(m.to_numpy(), 1).tolist()}
