"""Parameterized adaptation of scenario_v4, using the same detector pass as the API."""

import numpy as np
from scenario import LIGHTING_GROUP
from scenario_v2 import balance


def prepare(args, totals, times, meter, temp, people, regimes, excess, age, chronic):
    work = regimes == "İş saatı"
    off = regimes == "Qeyri-iş günü"
    cooling = totals["Mərkəzi çiller və VRF soyutma"]
    air = totals["AHU ventilyasiyası və VAV"]
    heat = totals["Mərkəzi isitmə: qazanxana və nasoslar"]
    mixed = totals["Fərdi elektrik qızdırıcıları və rozetkalar"]
    group = totals[LIGHTING_GROUP]
    server = totals["Server otağının dəqiq kondisionerləri"]
    if abs(sum([cooling, air, heat, mixed, group, server]) - meter.sum()) > 0.01:
        raise ValueError("Annual totals disagree")
    if min(meter) < 0:
        raise ValueError("Negative meter")
    # Server and IT share follow the meter when the load falls below their typical level.
    target = server + 0.25 * group
    cap = meter * 0.8
    low, high = 0.0, float(cap.max())
    if cap.sum() < target:
        raise ValueError("Annual protected budget infeasible")
    for _ in range(60):
        mid = (low + high) / 2
        if np.minimum(cap, mid).sum() < target:
            low = mid
        else:
            high = mid
    fixed = np.minimum(cap, high)
    available = meter - fixed
    rooms = args.rooms_per_floor * args.floors
    protected = np.minimum(1, (np.ceil(people / 2) + args.protected_rooms) / rooms)
    lit = np.where(work, 0.8, np.maximum(0.15, protected))
    power = args.area * 0.008
    lighting = power * (
        (1 - args.common_ratio) * lit + args.common_ratio * np.where(work, 0.8, 0.25)
    )
    scale = 0.55 * group / lighting.sum()
    activity = 0.05 + people / max(1, people.max()) + work * 0.4
    cold = np.maximum(18 - temp, 0)
    hot = np.maximum(temp - 22, 0)
    weights = np.column_stack(
        [
            activity * np.maximum(temp - 12, 0) * (1 + hot),
            activity,
            activity * (0.02 + cold),
            activity * cold,
            lighting * scale,
            activity,
            0.25 + activity,
        ]
    )
    budgets = np.array(
        [cooling, air, heat, 0.4 * mixed, 0.55 * group, 0.20 * group, 0.6 * mixed]
    )
    loads = balance(weights, budgets, available)
    avoidable = (
        power * (1 - args.common_ratio) * np.maximum(lit - protected, 0) / lighting
    )
    fractions = np.column_stack(
        [
            0.10 * (temp > 12),
            np.full(len(times), 0.15),
            0.10 * (temp < 18),
            0.20 * (temp < 18),
            (~work) * avoidable,
            np.zeros((len(times), 2)),
        ]
    )
    potential = (loads * fractions).sum(axis=1)
    episodic = np.minimum(potential, excess)
    chronic_room = (potential - episodic)[off].sum()
    assert np.all(episodic <= meter + 1e-7) and np.all(loads[temp < 12, 0] == 0)
    assert np.max(abs(loads.sum(axis=1) + fixed - meter)) < 1e-6
    hvac = loads[:, :4].sum(axis=1)
    light = np.where(~off & ~work, loads[:, 4] * avoidable, 0)
    ahu = np.where(
        (np.array([t.hour for t in times]) == 19) & ~off, loads[:, 1] * 0.15, 0
    )

    return [
        float(chronic),
        *[v.tolist() for v in (age, excess, off, hvac, light, ahu, potential)],
    ]


def simulate(cache, p, tariff):
    chronic = cache[0]
    age, excess, off, hvac, light, ahu, potential = map(np.asarray, cache[1:])
    action = np.minimum(
        np.where(age >= p.delay_hours, excess, 0) * p.capture_rate, hvac
    )
    ventilation = np.minimum(ahu, hvac - action)
    combined = light + action + ventilation
    extra = min(
        np.maximum(0, potential[off] - combined[off]).sum(),
        p.chronic_share * max(0, chronic - excess[off].sum()),
    )
    energy = float((1 - p.rebound) * (combined.sum() + extra))
    gross = energy * (tariff if p.tariff is None else p.tariff) * p.building_count
    fee = gross * p.esco_share if p.commercial_mode == "esco" else p.annual_license_azn
    cost = p.integration_cost_per_building_azn * p.building_count
    return dict(
        annual_kwh_per_building=energy,
        # where the savings come from (before rebound), for a step-by-step view; from Vasif's integrate/dec08-jury
        breakdown_kwh=dict(
            episodes=float(action.sum()),
            lighting=float(light.sum()),
            ventilation=float(ventilation.sum()),
            recurring=float(extra),
            rebound=-float((combined.sum() + extra) * p.rebound),
        ),
        gross_azn=gross,
        fee_azn=fee,
        integration_azn=cost,
        first_year_net_azn=gross - fee - cost,
        recurring_net_azn=gross - fee,
    )
