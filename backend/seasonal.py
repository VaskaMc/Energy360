"""Alternative engineering scenario. Hourly allocations are estimates, never submeter readings."""

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from scenario import LIGHTING_GROUP
from scenario_v2 import balance


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    cooling_pct: Literal[8, 10, 12] = 10
    heater_pct: int = Field(40, ge=25, le=55)
    rebound: float = Field(0.10, ge=0, le=0.5)
    bms: bool = False
    cooling_delay: int = Field(3, ge=1, le=72)
    air_delay: int = Field(2, ge=1, le=72)
    site_delay: int = Field(24, ge=1, le=168)
    reserve_kw: float = Field(5, ge=0, le=1e6)
    comfort: bool = False
    tariff: float | None = Field(None, ge=0, le=1000)


def capped(weights, capacity, target):
    # Solve sum(min(capacity, multiplier * weight)) = target.
    if not target:
        return np.zeros_like(capacity)
    mask = weights > 0
    if capacity[mask].sum() + 1e-6 < target:
        raise ValueError("Qorunan yük üçün kifayət qədər sərfiyyat yoxdur")
    lo, hi = 0.0, float(np.max(capacity[mask] / weights[mask]))
    for _ in range(55):
        mid = (lo + hi) / 2
        if np.minimum(capacity, weights * mid).sum() < target:
            lo = mid
        else:
            hi = mid
    return np.minimum(capacity, weights * hi)


def compute(a, p):
    if not a["cache"]:
        raise ValueError("Avadanlıq faylı tələb olunur")
    totals = {e["name"]: e["kwh"] for e in a["equipment"]}
    cooling = totals["Mərkəzi çiller və VRF soyutma"]
    air = totals["AHU ventilyasiyası və VAV"]
    heat = totals["Mərkəzi isitmə: qazanxana və nasoslar"]
    mixed = totals["Fərdi elektrik qızdırıcıları və rozetkalar"]
    group = totals[LIGHTING_GROUP]
    server = totals["Server otağının dəqiq kondisionerləri"]
    rows = a["series"]
    y, t, occ = np.array(
        [(r["actual"], r["temperature"], r["occupancy"]) for r in rows], float
    ).T
    work = np.array([r["regime"] == "İş saatı" for r in rows])
    months = np.array([int(r["timestamp"][5:7]) for r in rows])
    # Causal temperature smoothing, never read the following hour.
    smooth = np.convolve(
        np.pad(t, (3, 0), mode="edge"), [0.4, 0.3, 0.2, 0.1], mode="valid"
    )
    cold = np.maximum(18 - smooth, 0)
    activity = 0.05 + occ / max(1, occ.max()) + 0.4 * work
    fixed = capped(np.ones_like(y), y * 0.8, server + 0.25 * group)
    room = y - fixed
    winter = work & np.isin(months, [12, 1, 2]) & (t < 18)
    heater_total = min(p.heater_pct / 100 * mixed, 0.65 * room[winter].sum())
    heater = capped((0.1 + cold) * activity * winter, 0.65 * room, heater_total)
    remaining = room - heater
    b = a["building"]
    occupied = np.minimum(
        1,
        (np.ceil(occ / 2) + b["protected_rooms"])
        / (b["floors"] * b["rooms_per_floor"]),
    )
    lighting = np.where(work, 0.8, np.maximum(0.15, occupied))
    watts = (1 - b["common_ratio"]) * lighting + b["common_ratio"] * np.where(
        work, 0.8, 0.25
    )
    weights = np.column_stack(
        [
            activity * np.maximum(t - 12, 0) * (1 + np.maximum(smooth - 22, 0)),
            activity,
            activity * (0.02 + cold),
            watts,
            activity,
            0.25 + activity,
        ]
    )
    budgets = np.array(
        [cooling, air, heat, 0.55 * group, 0.20 * group, mixed - heater_total]
    )
    if (
        not np.isfinite(weights).all()
        or (budgets <= 0).any()
        or (weights.sum(axis=0) <= 0).any()
    ):
        raise ValueError("Mövsüm bölgüsü üçün məlumat kifayət etmir")
    loads = balance(weights, budgets, remaining)
    error = float(np.max(abs(loads.sum(axis=1) + fixed + heater - y)))
    if error > 1e-5 or not np.isfinite(loads).all():
        raise ValueError("Saatlıq yük balansı alınmadı")
    # Only efficiency measures within the comfort envelope may count in staffed hours.
    age, excess, off = map(np.asarray, a["cache"][1:4])
    allow = (~work & (occ <= 10)) | p.comfort
    cooling_delay = p.cooling_delay if p.bms else p.site_delay
    air_delay = p.air_delay if p.bms else p.site_delay
    fractions = np.column_stack(
        [
            p.cooling_pct / 100 * allow,
            0.08 * allow,
            0.10 * (t < 18) * allow,
            (~work)
            * (1 - b["common_ratio"])
            * np.maximum(lighting - occupied, 0)
            / watts,
            np.zeros(len(y)),
            0.10 * (~work & (occ <= 10)),
        ]
    )
    tech = loads * fractions
    # Off-day schedule adjustment is limited to residual chronic energy.
    delays = np.array(
        [
            cooling_delay,
            air_delay,
            p.site_delay,
            p.site_delay,
            p.site_delay,
            p.site_delay,
        ]
    )
    active = excess > 0
    off_remaining = max(0, a["cache"][0] - excess[off].sum())
    potential = tech.sum(axis=1)
    base = np.where(off & ~active, potential, 0)
    recurring = base * min(1, off_remaining / max(base.sum(), 1e-9))
    limit = np.where(active, excess, recurring)
    # No change to server/IT, occupied lighting, lifts or separately reserved safety loads.
    limit = np.minimum(limit, np.maximum(0, y - fixed - p.reserve_kw))

    def saving(hours):
        available = tech * (~active[:, None] | (age[:, None] >= hours))
        share = np.minimum(1, limit / np.maximum(available.sum(axis=1), 1e-9))
        return (available * share[:, None]).sum(axis=0)

    saved = saving(delays)
    gross = float(saved.sum())
    net = gross * (1 - p.rebound)
    tariff = b["tariff"] if p.tariff is None else p.tariff
    monthly = []
    for m in range(1, 13):
        selected = months == m
        h = float(heater[selected].sum())
        plugs = float(loads[selected, 5].sum())
        monthly.append(
            dict(month=m, heater=h, plugs=plugs, share=h / max(1e-9, h + plugs))
        )
    return dict(
        monthly=monthly,
        heater_share=float(heater.sum() / mixed),
        net_kwh=net,
        gross_kwh=gross,
        net_azn=net * tariff,
        rebound_kwh=gross - net,
        server_kwh=server,
        cooling_annual_ceiling=cooling * p.cooling_pct / 100,
        delay_loss=float(saving(np.zeros(6)).sum() - gross),
        savings=saved.tolist(),
        delays=delays.tolist(),
        balance_error=error,
        reserve_short_hours=int(np.sum(room < p.reserve_kw)),
    )
