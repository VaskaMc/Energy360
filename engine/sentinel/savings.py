"""Time-machine replay: how much of each finding Sentinel would have *prevented*.

For every finding we walk its days in order, as an operator would have lived them,
and find the first day the causal alarm would fire (cumulative z of the days seen so
far ≥ threshold). Waste before alarm + response lag is lost; waste after it is
prevented, times the share of the cause a fix actually removes (fixability).

saved = Σ_{days after alarm + lag} daily_excess × fixability
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .baseline import Baseline
from .detect import Finding

SCENARIOS = {
    # lag = days between alarm and fix; fix_mult scales the class fixability
    "low": {"lag": 5, "fix_mult": 0.7, "alarm_z": 4.0},
    "base": {"lag": 2, "fix_mult": 1.0, "alarm_z": 3.0},
    "high": {"lag": 1, "fix_mult": 1.05, "alarm_z": 3.0},
}


@dataclass
class SavingsRow:
    alarm_date: str | None
    days_to_alarm: int
    saved: dict  # scenario -> kWh


def _daily(df: pd.DataFrame, base: Baseline, f: Finding) -> pd.DataFrame:
    dates = df["date"].to_numpy()[f.hours]
    v = base.sigma[f.hours] ** 2
    t = pd.DataFrame({"date": dates, "r": f.excess_by_hour, "v": v}).groupby("date").sum().sort_index()
    return t


def replay(df: pd.DataFrame, base: Baseline, f: Finding) -> SavingsRow:
    d = _daily(df, base, f)
    r = d["r"].to_numpy()
    v = d["v"].to_numpy()
    cz = np.cumsum(r) / np.sqrt(np.cumsum(v))
    saved = {}
    alarm_idx = None
    for name, sc in SCENARIOS.items():
        hit = np.flatnonzero(cz >= sc["alarm_z"])
        k = int(hit[0]) if len(hit) else len(r)
        if name == "base":
            alarm_idx = k
        fix = min(0.95, f.fixability * sc["fix_mult"])
        # the lag is in calendar days; count only finding days after alarm_date + lag
        if k < len(r):
            cutoff = d.index[k] + pd.Timedelta(days=sc["lag"])
            prevented = r[d.index.to_numpy() > np.datetime64(cutoff)].clip(min=0).sum()
        else:
            prevented = 0.0
        if f.kind == "spike":
            prevented = 0.0  # a one-hour event is over before anyone can act
        saved[name] = float(prevented * fix)
    alarm_date = str(d.index[alarm_idx].date()) if alarm_idx is not None and alarm_idx < len(r) else None
    return SavingsRow(alarm_date, int(alarm_idx or 0), saved)


def summarize(findings: list[Finding], rows: list[SavingsRow], total_kwh: float, tariff: float) -> dict:
    tot = {k: sum(r.saved[k] for r in rows) for k in SCENARIOS}
    waste = sum(max(f.kwh, 0) for f in findings)
    return {
        "waste_kwh": round(waste, 1),
        "waste_pct": round(100 * waste / total_kwh, 2) if total_kwh else 0,
        "saved_kwh": {k: round(v, 1) for k, v in tot.items()},
        "saved_pct": {k: round(100 * v / total_kwh, 2) for k, v in tot.items()},
        "saved_azn": {k: round(v * tariff, 0) for k, v in tot.items()},
        "waste_azn": round(waste * tariff, 0),
        "tariff_azn_per_kwh": tariff,
        "assumptions": {
            "alarm": "kumulyativ z ≥ 3 (aşağı ssenaridə 4), yalnız həmin günə qədər məlum data ilə",
            "lag_days": {k: v["lag"] for k, v in SCENARIOS.items()},
            "fixability": "səbəb sinfinə görə: qrafik/təqvim xətası 0.9, çiller 0.85, fərdi qızdırıcı 0.5, birdəfəlik 0.3; aşağı ssenaridə ×0.7",
            "tariff": f"{tariff} AZN/kVt·saat (dəyişdirilə bilər)",
        },
    }
