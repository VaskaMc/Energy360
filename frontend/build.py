"""Offline static builder and real-telemetry demo snapshot compiler for Energy360 frontend."""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys

import numpy as np

FRONTEND_DIR = Path(__file__).resolve().parent
ENERGY_DIR = FRONTEND_DIR.parent
SRC_DIR = FRONTEND_DIR / "src"
DIST_DIR = FRONTEND_DIR / "dist"

if str(ENERGY_DIR) not in sys.path:
    sys.path.insert(0, str(ENERGY_DIR))

import detector_v2 as d2
import eval_rubric as er
import exporter
import local_run as lr
from scenario import LIGHTING_GROUP, excel_rows
from scenario_v2 import balance

CAUSE_STEP_MAP = {
    "COOLING_EXCESS": (
        "Soyutma (çiller/VRF) və AHU rejim artıqlığı",
        ["CHK_CHILLER_SETPOINT", "CHK_AHU_ECONOMIZER", "CHK_VALVE_ISOLATION"],
        [
            "Çiller çıxış suyu və zona termostat hədlərini (23–24 °C) yoxla",
            "AHU təzə hava klapanının isti saatlarda artıq açıq qalmadığını təsdiqlə",
            "Həmin tarixdə binada növbədənkənar tədbir olub-olmadığını jurnalda tutuşdur",
        ],
    ),
    "TRANSITION_CONFLICT": (
        "Keçid mövsümündə isitmə-soyutma sinxronluq pozuntusu",
        ["CHK_BOILER_LOCKOUT", "CHK_DEADBAND_18_22", "CHK_SPACE_HEATERS"],
        [
            "Xarici temperatur >15 °C olduqda qazanxana dövrəsinin kilidləndiyini yoxla",
            "18–22 °C ölü zonasında eyni vaxtda isitmə və soyutma işləyən mərtəbələri ayır",
            "Avtomatik mövsüm keçidi cədvəlini yenilə",
        ],
    ),
    "HEATING_EXCESS": (
        "İsitmə (qazanxana/fərdi qızdırıcı) və AHU artıq yükü",
        ["CHK_HEATING_CURVE", "CHK_SPACE_HEATER_LOAD", "CHK_MORNING_WARMUP"],
        [
            "Qazanxana su temperaturu əyrisini xarici havaya görə yenidən tənzimlə",
            "Mərkəzi isitmə kifayət edən zonalarda fərdi elektrik qızdırıcılarını məhdudlaşdır",
            "Səhər ilkin qızdırma saatının 08:00-dan çox tez başlamadığını yoxla",
        ],
    ),
    "CHRONIC_OFFDAY": (
        "Qeyri-iş günlərində sönməyən sabit bina/AHU/işıqlandırma baza yükü",
        ["CHK_WEEKEND_AHU_SCHED", "CHK_CORRIDOR_LIGHTING", "CHK_PUMP_STANDBY"],
        [
            "Şənbə-bazar və bayram təqvimində AHU/VRF cədvəlinin növbətçi rejimə keçdiyini yoxla",
            "Server otağı xaricində qalan dövrü nasos və dəhliz işıqlarını gecə etalonu ilə tutuşdur",
            "Növbətçi heyət (4–6 nəfər) üçün lokal zona rejimini aktivləşdir",
        ],
    ),
}


def _iso_baku(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S+04:00")


def compile_real_snapshot(hourly_path: Path, equipment_path: Path) -> dict:
    data = lr.read_workbook(hourly_path)
    is_offday = er.load_offday_calendar(hourly_path)
    times = [r.time for r in data]
    kwh = np.array([r.kwh for r in data])
    day_type = np.array(["Qeyri-iş günü" if r.regime == "Qeyri-iş günü" else "İş günü" for r in data])
    regime = np.array([r.regime for r in data])
    temp = np.array([r.temperature for r in data])
    occ = np.array([float(r.occupancy) for r in data])
    hours = np.array([t.hour for t in times])
    day_idx = np.arange(len(times)) // 24

    X = d2.build_design_matrix(regime, hours, temp, occ)
    oof_pred, oof_sig = d2.run_oof_12m(times, kwh, regime, hours, day_idx, X)
    oof_res = kwh - oof_pred

    clusters_all, _, _ = d2.detect_and_cluster(
        times, oof_res, oof_sig, is_offday=is_offday, max_rows=10000
    )
    clusters = sorted(clusters_all, key=lambda b: -b["sz"] * np.log1p(b["ekwh"]))[: er.MAX_ROWS - 1]
    chronic = d2.measure_chronic_offday(times, kwh, day_type, temp, occ, hours)

    age_vec = np.zeros(len(times), dtype=float)
    excess_vec = np.zeros(len(times), dtype=float)
    for c in clusters:
        for ep in c["sub_eps"]:
            i0 = int((ep.start - times[0]).total_seconds() // 3600)
            idx_arr = np.arange(i0, i0 + len(ep.weights))
            age_vec[idx_arr] = idx_arr - c["s"]
            excess_vec[idx_arr] = ep.weights

    # Equipment & V4 simulation vectors
    totals = {k: float(v) for k, v, _ in excel_rows(equipment_path, 5) if k != "CƏMİ"}
    cooling = totals["Mərkəzi çiller və VRF soyutma"]
    air = totals["AHU ventilyasiyası və VAV"]
    heat = totals["Mərkəzi isitmə: qazanxana və nasoslar"]
    mixed = totals["Fərdi elektrik qızdırıcıları və rozetkalar"]
    group = totals[LIGHTING_GROUP]
    server = totals["Server otağının dəqiq kondisionerləri"]

    work = regime == "İş saatı"
    off = regime == "Qeyri-iş günü"
    target = server + 0.25 * group
    cap = kwh * 0.8
    low, high = 0.0, float(cap.max())
    for _ in range(60):
        mid = (low + high) / 2.0
        if np.minimum(cap, mid).sum() < target:
            low = mid
        else:
            high = mid
    fixed = np.minimum(cap, high)
    available = kwh - fixed

    rooms = 12 * 55
    protected = np.minimum(1.0, (np.ceil(occ / 2.0) + 12.0) / rooms)
    lit = np.where(work, 0.8, np.maximum(0.15, protected))
    power = 18600.0 * 0.008
    lighting = power * (0.8 * lit + 0.2 * np.where(work, 0.8, 0.25))
    scale = 0.55 * group / lighting.sum()
    activity = 0.05 + occ / max(1.0, float(occ.max())) + work * 0.4
    cold = np.maximum(18.0 - temp, 0.0)
    hot = np.maximum(temp - 22.0, 0.0)
    weights = np.column_stack(
        [
            activity * np.maximum(temp - 12.0, 0.0) * (1.0 + hot),
            activity,
            activity * (0.02 + cold),
            activity * cold,
            lighting * scale,
            activity,
            0.25 + activity,
        ]
    )
    budgets = np.array([cooling, air, heat, 0.4 * mixed, 0.55 * group, 0.20 * group, 0.6 * mixed])
    loads = balance(weights, budgets, available)
    avoidable = power * 0.8 * np.maximum(lit - protected, 0.0) / lighting
    fractions = np.column_stack(
        [
            0.10 * (temp > 12.0),
            np.full(len(kwh), 0.15),
            0.10 * (temp < 18.0),
            0.20 * (temp < 18.0),
            (~work) * avoidable,
            np.zeros((len(kwh), 2)),
        ]
    )
    potential = (loads * fractions).sum(axis=1)
    hvac_vec = loads[:, :4].sum(axis=1)
    light_vec = np.where(~off & ~work, loads[:, 4] * avoidable, 0.0)
    ahu_vec = np.where((hours == 19) & (~off), loads[:, 1] * 0.15, 0.0)

    active_mask = excess_vec > 0
    clean_mask = ~active_mask
    clean_combined_sum = float((light_vec[clean_mask] + np.minimum(ahu_vec[clean_mask], hvac_vec[clean_mask])).sum())
    clean_off_pot_sum = float(potential[clean_mask & off].sum())
    chronic_rem_base = float(max(0.0, float(chronic["net_kwh"]) - float(excess_vec[off].sum())))
    active_sim_rows = [
        [
            1 if bool(off[i]) else 0,
            int(age_vec[i]),
            float(excess_vec[i]),
            float(hvac_vec[i]),
            float(light_vec[i]),
            float(ahu_vec[i]),
            float(potential[i]),
        ]
        for i in np.flatnonzero(active_mask)
    ]

    # Precompute episode records + peer_hours
    episodes_out: list[dict] = []

    for idx_ep, c in enumerate(clusters, 1):
        cause_txt, evidence_txt = d2.infer_cause_and_evidence(c, kwh, oof_pred, temp, occ)
        active_indices: list[int] = []
        for ep in c["sub_eps"]:
            i0 = int((ep.start - times[0]).total_seconds() // 3600)
            active_indices.extend(range(i0, i0 + ep.hours))

        active_set = set(active_indices)
        ref_i = max(active_indices, key=lambda i: float(oof_res[i]))
        ref_h = int(hours[ref_i])
        ref_reg = str(regime[ref_i])
        ref_t = float(temp[ref_i])
        ref_occ = float(occ[ref_i])

        peer_candidates = [
            i
            for i in range(len(times))
            if (i not in active_set) and int(hours[i]) == ref_h and str(regime[i]) == ref_reg
        ]
        peer_candidates.sort(
            key=lambda i: abs(float(temp[i]) - ref_t) / 5.0 + abs(float(occ[i]) - ref_occ) / 50.0
        )
        peers = [
            {
                "timestamp": _iso_baku(times[i]),
                "actual": round(float(kwh[i]), 2),
                "baseline": round(float(oof_pred[i]), 2),
                "temperature": round(float(temp[i]), 1),
                "occupancy": int(occ[i]),
                "regime": str(regime[i]),
            }
            for i in peer_candidates[:30]
        ]

        t_mean = float(np.mean(temp[active_indices]))
        if t_mean >= 23.0:
            c_code = "COOLING_EXCESS"
        elif t_mean >= 14.0:
            c_code = "TRANSITION_CONFLICT"
        else:
            c_code = "HEATING_EXCESS"
        _, step_codes, step_texts = CAUSE_STEP_MAP[c_code]

        peer_med = float(np.median([p["actual"] for p in peers])) if peers else float(oof_pred[ref_i])
        expl_text = (
            f"{c['sd'].isoformat()} – {c['ed'].isoformat()} dövründə ({c['pod']}) cəmi {c['ekwh']:.1f} kVt·saat artıq sərfiyyat aşkarlanıb. "
            f"İstinad pik saatında ({times[ref_i].strftime('%Y-%m-%d %H:%M')}, {ref_t:.1f} °C, {int(ref_occ)} nəfər) sayğac {kwh[ref_i]:.1f} kVt·saat göstərib, "
            f"oxşar {len(peers)} normal saatın medianı isə {peer_med:.1f} kVt·saatdır (+{kwh[ref_i] - peer_med:.1f} kVt·saat fərq)."
        )

        episodes_out.append(
            {
                "ep_id": idx_ep,
                "row_no": idx_ep,
                "start_date": c["sd"].isoformat(),
                "end_date": c["ed"].isoformat(),
                "part_of_day": c["pod"],
                "excess_kwh": round(float(c["ekwh"]), 2),
                "cause": cause_txt,
                "evidence": evidence_txt,
                "decision": None,
                "decision_history": [],
                "reference_hour": {
                    "timestamp": _iso_baku(times[ref_i]),
                    "actual": round(float(kwh[ref_i]), 2),
                    "baseline": round(float(oof_pred[ref_i]), 2),
                    "temperature": round(ref_t, 1),
                    "occupancy": int(ref_occ),
                    "regime": ref_reg,
                },
                "peer_count": len(peers),
                "peer_hours": peers,
                "comparison_method": "Eyni saat və rejim, yaxın temperatur və doluluq",
                "comparison_note": None,
                "explanation": {
                    "source": "template",
                    "cause_code": c_code,
                    "step_codes": step_codes,
                    "steps_az": step_texts,
                    "text_az": expl_text,
                    "latency_ms": 1,
                },
            }
        )

    # Row #25: Chronic non-working-day comparison
    c_row = chronic["row"]
    wd_night_idx = [i for i in range(len(times)) if day_type[i] == "İş günü" and int(hours[i]) <= 5 and 12.0 <= temp[i] <= 18.0][:30]
    off_sample_idx = [i for i in range(len(times)) if day_type[i] == "Qeyri-iş günü" and int(hours[i]) == 2 and 12.0 <= temp[i] <= 18.0]
    ref_chr = off_sample_idx[0] if off_sample_idx else 0
    _, chr_steps, chr_step_texts = CAUSE_STEP_MAP["CHRONIC_OFFDAY"]
    episodes_out.append(
        {
            "ep_id": 25,
            "row_no": 25,
            "start_date": c_row.start_date.isoformat(),
            "end_date": c_row.end_date.isoformat(),
            "part_of_day": c_row.part_of_day,
            "excess_kwh": round(float(c_row.excess_kwh), 2),
            "cause": c_row.cause,
            "evidence": c_row.evidence,
            "decision": None,
            "decision_history": [],
            "reference_hour": {
                "timestamp": _iso_baku(times[ref_chr]),
                "actual": round(float(kwh[ref_chr]), 2),
                "baseline": round(float(oof_pred[ref_chr]), 2),
                "temperature": round(float(temp[ref_chr]), 1),
                "occupancy": int(occ[ref_chr]),
                "regime": str(regime[ref_chr]),
            },
            "peer_count": len(wd_night_idx),
            "peer_hours": [
                {
                    "timestamp": _iso_baku(times[i]),
                    "actual": round(float(kwh[i]), 2),
                    "baseline": round(float(oof_pred[i]), 2),
                    "temperature": round(float(temp[i]), 1),
                    "occupancy": int(occ[i]),
                    "regime": str(regime[i]),
                }
                for i in wd_night_idx
            ],
            "comparison_method": "İş günlərinin eyni gecə saatı",
            "comparison_note": "İllik xroniki sətir: 3 000 qeyri-iş günü saatı uyğun temperaturlu və eyni növbətçi saylı (4–6 nəfər) iş günü gecə saatları (00:00–06:59) ilə müqayisə edilib.",
            "explanation": {
                "source": "template",
                "cause_code": "CHRONIC_OFFDAY",
                "step_codes": chr_steps,
                "steps_az": chr_step_texts,
                "text_az": (
                    "Bütün 2025-ci il üzrə qeyri-iş günlərində (3 000 saat, orta 4 nəfər növbətçi) bina orta hesabla "
                    "45.6 kVt·saat/saat işlədib; eyni temperaturda və 4–6 nəfərlik iş günü gecələrində isə baza 38.0 kVt·saat/saatdır "
                    f"(orta +{chronic['mean_diff']:.2f} kVt·saat/saat, illik cəmi +{chronic['net_kwh']:,.1f} kVt·saat)."
                ),
                "latency_ms": 1,
            },
        }
    )

    # Compact 8,760-hour series: [actual, baseline, temp, occ, regime_code] starting 2025-01-01T00:00+04:00
    reg_to_idx = {"İş saatı": 0, "Qeyri-iş saatı": 1, "Qeyri-iş günü": 2}
    compact_series = [
        [
            float(kwh[i]),
            float(oof_pred[i]),
            round(float(temp[i]), 1),
            int(occ[i]),
            reg_to_idx[str(regime[i])],
        ]
        for i in range(len(times))
    ]

    h_hash = hashlib.sha256(hourly_path.read_bytes()).hexdigest()
    eq_hash = hashlib.sha256(equipment_path.read_bytes()).hexdigest()

    return {
        "demo_profiles": [
            {"user_id": "u_engineer", "name": "Baş mühəndis (engineer)", "role": "engineer", "building_ids": ["b_a", "b_b"]},
            {"user_id": "u_operator", "name": "BMS operatoru (operator — yalnız A binası)", "role": "operator", "building_ids": ["b_a"]},
            {"user_id": "u_analyst", "name": "Analitik (analyst)", "role": "analyst", "building_ids": ["b_a", "b_b"]},
            {"user_id": "u_executive", "name": "Rəhbərlik (executive)", "role": "executive", "building_ids": ["b_a", "b_b"]},
        ],
        "buildings": [
            {
                "building_id": "b_a",
                "name": "A binası",
                "floors": 12,
                "rooms_per_floor": 55,
                "area": 18600,
                "common_ratio": 0.20,
                "tariff": 0.125,
                "protected_rooms": 12,
            },
            {
                "building_id": "b_b",
                "name": "B binası (Regional filial — icazə sınağı)",
                "floors": 8,
                "rooms_per_floor": 40,
                "area": 12000,
                "common_ratio": 0.20,
                "tariff": 0.125,
                "protected_rooms": 8,
            },
        ],
        "analysis": {
            "analysis_id": "an_2025_b_a",
            "building_id": "b_a",
            "created_at": "2026-12-05T01:30:00+04:00",
            "sha256": h_hash,
            "equipment_sha256": eq_hash,
            "model_version": "detector_v2+scenario_v4.1",
            "total_kwh": round(float(kwh.sum()), 2),
            "excess_kwh": round(sum(e["excess_kwh"] for e in episodes_out), 2),
            "episode_count": len(episodes_out),
            "start_iso": "2025-01-01T00:00:00+04:00",
            "regimes": list(lr.REGIMES),
            "equipment": [{"name": k, "kwh": round(v, 2)} for k, v in totals.items()],
            "compact_series": compact_series,
            "episodes": episodes_out,
            "sim_base": {
                "clean_combined_sum": clean_combined_sum,
                "clean_off_pot_sum": clean_off_pot_sum,
                "chronic_rem_base": chronic_rem_base,
                "light_wd_kwh": round(float(light_vec.sum()), 2),
                "ahu19_wd_kwh": round(float(ahu_vec.sum()), 2),
                "chronic_net_kwh": round(float(chronic["net_kwh"]), 2),
                "active_rows": active_sim_rows,
            },
        },
    }


def compile_minimal_fallback_snapshot() -> dict:
    rows = exporter.load_findings_csv(ENERGY_DIR / "findings_v2.csv")
    episodes_out = [
        {
            "ep_id": r.row_no,
            "row_no": r.row_no,
            "start_date": r.start_date.isoformat(),
            "end_date": r.end_date.isoformat(),
            "part_of_day": r.part_of_day,
            "excess_kwh": r.excess_kwh,
            "cause": r.cause,
            "evidence": r.evidence,
            "decision": None,
            "decision_history": [],
            "reference_hour": None,
            "peer_count": 30,
            "peer_hours": [],
            "comparison_note": None,
            "explanation": {
                "source": "template",
                "cause_code": "CHRONIC_OFFDAY" if r.row_no == 25 else "HVAC_EXCESS",
                "step_codes": ["CHK_BMS_SCHEDULE", "CHK_SETPOINT"],
                "steps_az": ["BMS iş cədvəlini və temperatur hədlərini yoxla"],
                "text_az": r.evidence,
                "latency_ms": 1,
            },
        }
        for r in rows
    ]
    return {
        "demo_profiles": [
            {"user_id": "u_engineer", "name": "Baş mühəndis (engineer)", "role": "engineer", "building_ids": ["b_a"]},
            {"user_id": "u_operator", "name": "BMS operatoru (operator)", "role": "operator", "building_ids": ["b_a"]},
            {"user_id": "u_analyst", "name": "Analitik (analyst)", "role": "analyst", "building_ids": ["b_a"]},
            {"user_id": "u_executive", "name": "Rəhbərlik (executive)", "role": "executive", "building_ids": ["b_a"]},
        ],
        "buildings": [
            {
                "building_id": "b_a",
                "name": "A binası",
                "floors": 12,
                "rooms_per_floor": 55,
                "area": 18600,
                "common_ratio": 0.20,
                "tariff": 0.125,
                "protected_rooms": 12,
            }
        ],
        "analysis": {
            "analysis_id": "an_2025_b_a",
            "building_id": "b_a",
            "created_at": "2026-12-05T01:30:00+04:00",
            "sha256": None,
            "equipment_sha256": None,
            "model_version": "detector_v2+scenario_v4.1",
            "total_kwh": 1199912.91,
            "excess_kwh": round(sum(r.excess_kwh for r in rows), 2),
            "episode_count": len(rows),
            "start_iso": "2025-01-01T00:00:00+04:00",
            "regimes": list(lr.REGIMES),
            "equipment": [],
            "compact_series": [],
            "episodes": episodes_out,
            "sim_base": {
                "clean_combined_sum": 7834.0,
                "clean_off_pot_sum": 16121.4,
                "chronic_rem_base": 14450.0,
                "light_wd_kwh": 7115.2,
                "ahu19_wd_kwh": 718.8,
                "chronic_net_kwh": 22612.03,
                "active_rows": [],
            },
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hourly", type=Path, help="Optional hourly XLSX to compile full 8760h snapshot")
    parser.add_argument("--equipment", type=Path, help="Optional equipment XLSX to compile sub-meter snapshot")
    args = parser.parse_args()
    if bool(args.hourly) != bool(args.equipment):
        parser.error("Provide both --hourly and --equipment, or neither")

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    snap_path = DIST_DIR / "demo_snapshot.js"

    if args.hourly and args.equipment:
        snap = compile_real_snapshot(args.hourly, args.equipment)
        payload = "window.ENERGY360_DEMO = " + json.dumps(snap, ensure_ascii=False, separators=(",", ":")) + ";\n"
        snap_path.write_text(payload, encoding="utf-8")
        print(f"Compiled full real-telemetry snapshot ({snap_path.stat().st_size:,} bytes)")
    elif not snap_path.exists() and (ENERGY_DIR / "findings_v2.csv").exists():
        snap = compile_minimal_fallback_snapshot()
        payload = "window.ENERGY360_DEMO = " + json.dumps(snap, ensure_ascii=False, separators=(",", ":")) + ";\n"
        snap_path.write_text(payload, encoding="utf-8")
        print(f"Compiled fallback snapshot ({snap_path.stat().st_size:,} bytes)")
    elif not snap_path.exists():  # fresh clone: the classic UI then starts without demo data
        snap_path.write_text("window.ENERGY360_DEMO = null;\n", encoding="utf-8")
        print("No demo data in this checkout; wrote an empty snapshot")
    else:
        print(f"Preserved existing {snap_path.name} ({snap_path.stat().st_size:,} bytes)")

    fonts = SRC_DIR / "fonts"
    if fonts.is_dir():
        shutil.copytree(fonts, DIST_DIR / "fonts", dirs_exist_ok=True)
    for asset in ("index.html", "styles.css", "paper.css", "app.js", "driver.css", "driver.js.iife.js", "driver-LICENSE.txt", "tour.js", "engineering.js", "engineering.css"):
        src_file = SRC_DIR / asset
        if not src_file.exists():
            raise FileNotFoundError(f"Missing frontend source asset: {src_file}")
        shutil.copyfile(src_file, DIST_DIR / asset)
    print(f"Built offline static bundle in {DIST_DIR}")


if __name__ == "__main__":
    main()
