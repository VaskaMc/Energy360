"""Multi-scale Energy360 anomaly detector v2 (leak-free 12m OOF + causal Nov-Dec + official 7-col CSV)."""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path
import sys
from typing import Callable, Sequence

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import eval_rubric as er
import local_run as lr

TEMP_KNOTS = (4.0, 8.0, 12.0, 16.0, 20.0, 24.0, 28.0)
SCAN_LENGTHS = (2, 3, 4, 5, 6, 7, 8, 10, 12, 14, 16, 24)

SYNTHETIC_SUITE_V2 = (
    ("2025-11-02T10:00", 1, 55.0),
    ("2025-11-08T08:00", 14, 8.0),
    ("2025-11-10T23:00", 6, 12.0),
    ("2025-11-26T18:00", 5, 18.0),
    ("2025-12-02T13:00", 1, 135.0),
    ("2025-12-04T05:00", 3, 14.0),
    ("2025-12-07T04:00", 16, 7.5),
    ("2025-12-11T09:00", 6, 42.0),
    ("2025-12-15T23:00", 5, 16.0),
    ("2025-12-24T19:00", 4, 20.0),
)


def build_design_matrix(
    regime: np.ndarray,
    hours: np.ndarray,
    temp: np.ndarray,
    occ: np.ndarray,
) -> np.ndarray:
    cols: list[np.ndarray] = []
    csum = np.cumsum(np.insert(temp, 0, 0.0))
    idx = np.arange(len(temp))
    lo = np.maximum(0, idx - 23)
    t_causal24 = (csum[idx + 1] - csum[lo]) / (idx - lo + 1)

    for reg in lr.REGIMES:
        rm = (regime == reg).astype(float)
        for h in range(24):
            if np.any((regime == reg) & (hours == h)):
                cols.append(((regime == reg) & (hours == h)).astype(float))
        cols.append(rm * (temp - 18.0) / 10.0)
        cols.append(rm * (t_causal24 - 18.0) / 10.0)
        for k in TEMP_KNOTS:
            cols.append(rm * np.maximum(0.0, temp - k) / 10.0)
        cols.append(rm * occ / 1000.0)
        if reg == "İş saatı":
            cols.append(rm * (occ / 1000.0) * np.maximum(0.0, temp - 22.0) / 10.0)
            cols.append(rm * (occ / 1000.0) * np.maximum(0.0, 14.0 - temp) / 10.0)
    return np.column_stack(cols)


def fit_block_trimmed_huber(
    X: np.ndarray,
    y: np.ndarray,
    regime: np.ndarray,
    hours: np.ndarray,
    day_idx: np.ndarray,
    train_mask: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    active = train_mask.copy()
    reg_eye = 1e-2 * np.eye(X.shape[1])
    pred_all = np.ones_like(y)
    sigma_all = np.ones_like(y)

    for stage in range(3):
        Xw, yw = X[active], y[active]
        beta = np.linalg.solve(Xw.T @ Xw + reg_eye, Xw.T @ yw)
        for _ in range(30):
            err = yw - Xw @ beta
            scale = max(1.4826 * float(np.median(np.abs(err - np.median(err)))), 0.5)
            cut = 1.345 * scale
            w = np.where(np.abs(err) <= cut, 1.0, cut / np.abs(err))
            XtW = Xw.T * w
            beta_new = np.linalg.solve(XtW @ Xw + reg_eye, XtW @ yw)
            if np.max(np.abs(beta_new - beta)) < 1e-6:
                beta = beta_new
                break
            beta = beta_new

        pred_all = np.maximum(1.0, X @ beta)
        rel_err = (y - pred_all) / pred_all
        rel_smap: dict[tuple[str, int], float] = {}
        for reg in lr.REGIMES:
            for h in range(24):
                m = active & (regime == reg) & (hours == h)
                if m.sum() >= 12:
                    v = rel_err[m]
                    rel_smap[(reg, h)] = max(
                        1.4826 * float(np.median(np.abs(v - np.median(v)))), 0.02
                    )
            vr = rel_err[active & (regime == reg)]
            if vr.size > 0:
                rel_smap[(reg, -1)] = max(
                    1.4826 * float(np.median(np.abs(vr - np.median(vr)))), 0.02
                )
            else:
                rel_smap[(reg, -1)] = 0.05

        sigma_all = np.array(
            [
                max(1.0, pred_all[i] * rel_smap.get((regime[i], int(hours[i])), rel_smap[(regime[i], -1)]))
                for i in range(len(y))
            ]
        )
        if stage < 2:
            z = (y - pred_all) / sigma_all
            bad = z > 3.5
            for d in np.unique(day_idx[train_mask]):
                for reg in lr.REGIMES:
                    dm = train_mask & (day_idx == d) & (regime == reg)
                    if dm.sum() >= 4 and float(np.sum(z[dm])) / np.sqrt(dm.sum()) > 2.8:
                        bad |= dm
            active = train_mask & (~bad)
    return pred_all, sigma_all


def run_causal_nov_dec(
    times: Sequence[datetime],
    kwh: np.ndarray,
    regime: np.ndarray,
    hours: np.ndarray,
    day_idx: np.ndarray,
    X: np.ndarray,
    test_start: datetime = lr.TEST_START,
) -> tuple[int, np.ndarray, np.ndarray]:
    test_idx = next(i for i, t in enumerate(times) if t == test_start)
    train_mask = np.arange(len(times)) < test_idx
    pred_all, sig_all = fit_block_trimmed_huber(X, kwh, regime, hours, day_idx, train_mask)
    return test_idx, pred_all[test_idx:], sig_all[test_idx:]


def run_oof_12m(
    times: Sequence[datetime],
    kwh: np.ndarray,
    regime: np.ndarray,
    hours: np.ndarray,
    day_idx: np.ndarray,
    X: np.ndarray,
    on_fold=None,
) -> tuple[np.ndarray, np.ndarray]:
    months = np.array([t.month for t in times])
    oof_pred = np.zeros(len(kwh))
    oof_sig = np.zeros(len(kwh))
    folds = np.unique(months)
    for i, m_fold in enumerate(folds):
        train_mask = months != m_fold
        te_mask = months == m_fold
        pred_all, sig_all = fit_block_trimmed_huber(X, kwh, regime, hours, day_idx, train_mask)
        oof_pred[te_mask] = pred_all[te_mask]
        oof_sig[te_mask] = sig_all[te_mask]
        if on_fold:  # progress for the upload screen: folds done, folds in total
            on_fold(i + 1, len(folds))
    return oof_pred, oof_sig


def measure_chronic_offday(
    times: Sequence[datetime],
    kwh: np.ndarray,
    day_type: np.ndarray,
    temp: np.ndarray,
    occ: np.ndarray,
    hours: np.ndarray,
) -> dict:
    months = np.array([t.month for t in times])
    X_chr = np.column_stack(
        [
            np.ones(len(kwh)),
            (temp - 15.0) / 10.0,
            np.maximum(0.0, 10.0 - temp) / 10.0,
            np.maximum(0.0, temp - 22.0) / 10.0,
            occ / 10.0,
        ]
    )
    wd_night = (day_type == "İş günü") & (hours <= 6)
    off_all = day_type == "Qeyri-iş günü"
    oof_base = np.zeros(len(kwh))
    reg_eye = 1e-3 * np.eye(X_chr.shape[1])
    for m_fold in np.unique(months):
        tr = wd_night & (months != m_fold)
        te = months == m_fold
        beta = np.linalg.solve(X_chr[tr].T @ X_chr[tr] + reg_eye, X_chr[tr].T @ kwh[tr])
        oof_base[te] = np.maximum(1.0, X_chr[te] @ beta)

    diff_all = kwh[off_all] - oof_base[off_all]
    off_night = off_all & (hours <= 6)
    off_day = off_all & (hours >= 8) & (hours <= 19)
    night_diff = float(np.mean(kwh[off_night] - oof_base[off_night]))
    day_diff = float(np.mean(kwh[off_day] - oof_base[off_day]))
    net_kwh = float(np.sum(diff_all))
    pos_kwh = float(np.sum(np.maximum(0.0, diff_all)))
    mean_diff = float(np.mean(diff_all))
    evidence = (
        f"Xroniki baza fərqi: {int(off_all.sum())} qeyri-iş günü saatı (orta {kwh[off_all].mean():.1f} kVt·saat, "
        f"{occ[off_all].mean():.1f} nəfər) vs uyğun temperaturlu iş günü gecə bazası ({oof_base[off_all].mean():.1f} kVt·saat); "
        f"orta +{mean_diff:.2f} kVt·saat/saat (gecə 00-06: +{night_diff:.2f}, gündüz 08-19: +{day_diff:.2f})."
    )
    row = er.TableRow(
        row_no=0,
        start_date=times[0].date(),
        end_date=times[-1].date(),
        part_of_day="qeyri-iş günü",
        excess_kwh=round(net_kwh, 2),
        cause="Qeyri-iş günlərində sönməyən sabit bina/AHU/işıqlandırma baza yükü (hipotez)",
        evidence=evidence,
    )
    return {
        "hours": int(off_all.sum()),
        "net_kwh": net_kwh,
        "pos_kwh": pos_kwh,
        "mean_diff": mean_diff,
        "night_diff": night_diff,
        "day_diff": day_diff,
        "row": row,
    }


def detect_and_cluster(
    times_sub: Sequence[datetime],
    res: np.ndarray,
    sig: np.ndarray,
    is_offday: Callable[[date], bool] = er.default_is_offday,
    min_kwh: float = 0.0,
    max_rows: int = er.MAX_ROWS,
) -> tuple[list[dict], int, int]:
    z = res / sig
    n = len(res)
    off_flags = np.array([is_offday(t.date()) for t in times_sub])
    is_work_hr = np.array([(not off_flags[i]) and (8 <= times_sub[i].hour <= 17) for i in range(n)])
    pz = np.insert(np.cumsum(z), 0, 0.0)

    cands: list[tuple[float, int, int]] = []
    for i in range(n):
        if z[i] >= 4.3 and res[i] >= 25.0:
            cands.append((float(z[i]), i, i + 1))

    for L in SCAN_LENGTHS:
        if L > n:
            continue
        wz = (pz[L:] - pz[:-L]) / np.sqrt(L)
        for s in range(n - L + 1):
            e = s + L
            if (off_flags[s] != off_flags[e - 1] or np.any(is_work_hr[s:e] != is_work_hr[s])) and np.min(z[s:e]) < 3.2:
                continue
            thr = 3.25 if (L == 2 and not is_work_hr[s]) else 3.85
            if wz[s] < thr:
                continue
            peak_z = float(np.max(z[s:e]))
            edge_req = max(2.0, 0.45 * peak_z) if is_work_hr[s] else max(1.4, 0.25 * peak_z)
            if z[s] < edge_req or z[e - 1] < edge_req:
                continue
            min_in = 2.0 if (is_work_hr[s] and L <= 10) else (0.75 if L <= 8 else 0.25)
            if np.min(z[s:e]) < min_in:
                continue
            cands.append((float(wz[s]), s, e))

    cands.sort(key=lambda x: (-x[0], -(x[2] - x[1])))
    kept: list[dict] = []
    occupied = np.zeros(n, dtype=bool)
    for sz, s, e in cands:
        if np.any(occupied[s:e]):
            continue
        ekwh = float(np.sum(np.maximum(0.0, res[s:e])))
        if ekwh < min_kwh:
            continue
        occupied[s:e] = True
        ep = er.HourlyEpisode(
            times_sub[s],
            times_sub[e],
            ekwh,
            weights=tuple(float(v) for v in np.maximum(0.0, res[s:e])),
        )
        sd, ed, pod = er.episode_to_table_fields(ep, is_offday)
        kept.append(
            {
                "s": s,
                "e": e,
                "sd": sd,
                "ed": ed,
                "pod": pod,
                "ekwh": ekwh,
                "sz": sz,
                "sub_eps": [ep],
            }
        )
    kept.sort(key=lambda c: c["s"])

    clusters: list[dict] = []
    last_work_idx: int | None = None
    for item in kept:
        merged = False
        for prev in reversed(clusters):
            if prev["sd"] == item["sd"] and prev["ed"] == item["ed"] and prev["pod"] == item["pod"]:
                prev["e"] = max(prev["e"], item["e"])
                prev["ekwh"] += item["ekwh"]
                prev["sz"] = float(np.hypot(prev["sz"], item["sz"]))
                prev["sub_eps"].extend(item["sub_eps"])
                merged = True
                break
        if merged:
            continue

        if item["pod"] == "iş saatları" and last_work_idx is not None:
            prev = clusters[last_work_idx]
            d_cur = prev["ed"] + timedelta(days=1)
            wgaps = 0
            while d_cur < item["sd"]:
                if not is_offday(d_cur):
                    wgaps += 1
                d_cur += timedelta(days=1)
            prev_day_kwh = sum(ep.excess_kwh for ep in prev["sub_eps"] if ep.start.date() == prev["ed"])
            if item["sd"] > prev["ed"] and wgaps <= 1 and prev_day_kwh >= 450.0 and item["ekwh"] >= 450.0:
                prev["e"] = item["e"]
                prev["ed"] = item["ed"]
                prev["ekwh"] += item["ekwh"]
                prev["sz"] = float(np.hypot(prev["sz"], item["sz"]))
                prev["sub_eps"].extend(item["sub_eps"])
                continue

        if item["pod"] == "iş saatları":
            last_work_idx = len(clusters)
        clusters.append(item)

    ranked = sorted(clusters, key=lambda c: -(c["sz"] * np.log1p(c["ekwh"])))[:max_rows]
    ranked.sort(key=lambda c: c["s"])
    return ranked, len(clusters), len(kept)


def infer_cause_and_evidence(
    cluster: dict,
    kwh: np.ndarray,
    pred: np.ndarray,
    temp: np.ndarray,
    occ: np.ndarray,
) -> tuple[str, str]:
    sl = slice(cluster["s"], cluster["e"])
    t_mean = float(np.mean(temp[sl]))
    occ_mean = float(np.mean(occ[sl]))
    act_mask = []
    hrs_total = 0
    act_sum = 0.0
    base_sum = 0.0
    # Compute exact active-hour averages from sub-episodes when multi-day
    for ep in cluster["sub_eps"]:
        hrs_total += ep.hours
    # Average over contiguous span for single-day, or scale from excess for multi-day
    if len(cluster["sub_eps"]) == 1:
        act_mean = float(np.mean(kwh[sl]))
        base_mean = float(np.mean(pred[sl]))
    else:
        # Use cluster excess / total active hours + representative baseline mean
        base_mean = float(np.mean(pred[sl]))
        act_mean = base_mean + cluster["ekwh"] / max(1, hrs_total)

    pod = cluster["pod"]
    if pod == "iş saatları":
        if t_mean >= 23.0:
            cause = "Soyutma (çiller/VRF) və AHU rejim artıqlığı (hipotez)"
        elif t_mean >= 14.0:
            cause = "Keçid mövsümündə isitmə-soyutma sinxronluq pozuntusu (hipotez)"
        else:
            cause = "İsitmə (qazanxana/fərdi qızdırıcı) və AHU artıq yükü (hipotez)"
    else:
        cause = "Qeyri-iş vaxtı sönməyən AHU/işıqlandırma/növbətçi dövrə yükü (hipotez)"

    n_days = len({ep.start.date() for ep in cluster["sub_eps"]})
    evidence = (
        f"Fakt ~{act_mean:.1f} vs baza ~{base_mean:.1f} kVt·saat/saat; "
        f"{hrs_total} aktiv saat ({n_days} gün), T={t_mean:.1f}°C, {occ_mean:.0f} nəfər, Z={cluster['sz']:.2f}."
    )
    return cause, evidence


def evaluate_suite(
    suite: Sequence[tuple[str, int, float]],
    data: Sequence[lr.Reading],
    times: Sequence[datetime],
    kwh: np.ndarray,
    regime: np.ndarray,
    temp: np.ndarray,
    occ: np.ndarray,
    hours: np.ndarray,
    day_idx: np.ndarray,
    X: np.ndarray,
    is_offday: Callable[[date], bool],
) -> dict:
    test_idx, pred_te, sig_te = run_causal_nov_dec(times, kwh, regime, hours, day_idx, X)
    res_te = kwh[test_idx:] - pred_te
    times_te = times[test_idx:]

    inj = np.zeros(len(res_te))
    truths: list[er.HourlyEpisode] = []
    for idx_s, (ts, dur, extra) in enumerate(suite, 1):
        st = datetime.fromisoformat(ts)
        s = int((st - lr.TEST_START) / lr.ONE_HOUR)
        inj[s : s + dur] = extra
        truths.append(er.HourlyEpisode(st, st + dur * er.ONE_HOUR, dur * extra, f"s{idx_s}", "inj"))

    # Legacy V1 Huber on the same suite
    mat = lr.design(data)
    cal_idx = next(i for i, r in enumerate(data) if r.time == lr.CALIBRATION_START)
    pred_h1 = np.maximum(0.0, mat @ lr.huber_fit(mat[:cal_idx], kwh[:cal_idx]))
    res_h1 = kwh - pred_h1
    cal_r = res_h1[cal_idx:test_idx]
    cal_reg = regime[cal_idx:test_idx]
    q_h1 = {reg: max(0.0, float(np.quantile(cal_r[cal_reg == reg], lr.QUANTILE))) for reg in lr.REGIMES}
    thr_h1 = np.array([q_h1[r] for r in regime[test_idx:]])
    det_h1, _ = lr.detect(res_h1[test_idx:] + inj, thr_h1)
    eps_h1 = [
        er.HourlyEpisode(
            lr.TEST_START + ev.start * lr.ONE_HOUR,
            lr.TEST_START + ev.end * lr.ONE_HOUR,
            ev.energy,
            "huber_v1",
            "legacy",
        )
        for ev in det_h1
    ]
    sh_h1 = er.evaluate_hourly(eps_h1, truths, is_offday=is_offday)
    tb_h1 = er.evaluate_table(er.episodes_to_table_rows(eps_h1, is_offday), truths, is_offday=is_offday)

    # Detector V2 Causal
    nat_c, nat_nc, _ = detect_and_cluster(times_te, res_te, sig_te, is_offday=is_offday)
    inj_c, inj_nc, _ = detect_and_cluster(times_te, res_te + inj, sig_te, is_offday=is_offday)
    eps_v2 = [
        c["sub_eps"][0]
        if len(c["sub_eps"]) == 1
        else er.HourlyEpisode(c["sub_eps"][0].start, c["sub_eps"][0].end, c["ekwh"], "det_v2", "multi")
        for c in inj_c
    ]
    rows_v2 = [
        er.TableRow(i + 1, c["sd"], c["ed"], c["pod"], round(c["ekwh"], 2), "det_v2", f"Z={c['sz']:.2f}")
        for i, c in enumerate(inj_c)
    ]
    sh_v2 = er.evaluate_hourly(eps_v2, truths, is_offday=is_offday)
    tb_v2 = er.evaluate_table(rows_v2, truths, is_offday=is_offday)

    sensitivity = []
    for mk in (0.0, 25.0, 40.0):
        ic, _, _ = detect_and_cluster(times_te, res_te + inj, sig_te, is_offday=is_offday, min_kwh=mk)
        he = [
            c["sub_eps"][0]
            if len(c["sub_eps"]) == 1
            else er.HourlyEpisode(c["sub_eps"][0].start, c["sub_eps"][0].end, c["ekwh"], "det_v2", "multi")
            for c in ic
        ]
        s_mk = er.evaluate_hourly(he, truths, is_offday=is_offday)
        sensitivity.append((mk, len(ic), s_mk.valid_findings, s_mk.energy_bonus_findings, s_mk.unmatched_rows))

    return {
        "mae_nov_dec": float(np.mean(np.abs(res_te))),
        "h1_sh": sh_h1,
        "h1_tb": tb_h1,
        "v2_sh": sh_v2,
        "v2_tb": tb_v2,
        "nat_rows": len(nat_c),
        "nat_total_clusters": nat_nc,
        "inj_rows": len(inj_c),
        "inj_total_clusters": inj_nc,
        "sensitivity": sensitivity,
    }


def run_self_tests() -> None:
    rng = np.random.default_rng(42)
    start = datetime(2025, 1, 1)
    n_days = 60
    times = [start + k * er.ONE_HOUR for k in range(n_days * 24)]
    hours = np.array([t.hour for t in times])
    day_idx = np.arange(len(times)) // 24
    is_off = lambda d: d.weekday() >= 5
    regime = np.array(
        [
            "Qeyri-iş günü" if is_off(t.date()) else ("İş saatı" if 8 <= t.hour <= 17 else "Qeyri-iş saatı")
            for t in times
        ]
    )
    temp = 12.0 + 5.0 * np.sin(2 * np.pi * (hours - 9) / 24.0)
    occ = np.where(regime == "İş saatı", 1100.0, np.where(regime == "Qeyri-iş saatı", 20.0, 4.0))
    base = np.where(regime == "İş saatı", 300.0 + 3.0 * np.maximum(0, 18 - temp), 40.0)
    kwh = base + rng.normal(0.0, np.where(regime == "İş saatı", 8.0, 2.0))

    # Inject 3 synthetic events in last 14 days: 1h spike, 12h weak offday, and 5h midnight crossing
    test_start = start + timedelta(days=46)
    i_spike = int((datetime(2025, 2, 18, 12) - start).total_seconds() // 3600)
    i_weak = int((datetime(2025, 2, 22, 8) - start).total_seconds() // 3600)
    i_night = int((datetime(2025, 2, 25, 23) - start).total_seconds() // 3600)
    kwh[i_spike] += 90.0
    kwh[i_weak : i_weak + 12] += 10.0
    kwh[i_night : i_night + 5] += 25.0

    X = build_design_matrix(regime, hours, temp, occ)
    ti, pred_te, sig_te = run_causal_nov_dec(times, kwh, regime, hours, day_idx, X, test_start=test_start)
    res_te = kwh[ti:] - pred_te
    kept, _, _ = detect_and_cluster(times[ti:], res_te, sig_te, is_offday=is_off)
    truths = [
        er.HourlyEpisode(datetime(2025, 2, 18, 12), datetime(2025, 2, 18, 13), 90.0),
        er.HourlyEpisode(datetime(2025, 2, 22, 8), datetime(2025, 2, 22, 20), 120.0),
        er.HourlyEpisode(datetime(2025, 2, 25, 23), datetime(2025, 2, 26, 4), 125.0),
    ]
    eps = [c["sub_eps"][0] for c in kept]
    res = er.evaluate_hourly(eps, truths, is_offday=is_off)
    assert res.valid_findings == 3 and res.energy_bonus_findings == 3, res
    rows = er.episodes_to_table_rows(eps, is_offday=is_off)
    assert er.validate_table_rows(rows) == []

    # Regression test: rejected < min_kwh candidate must not block overlapping >= min_kwh window
    res_block = np.zeros(48)
    sig_block = np.full(48, 2.0)
    res_block[10:16] = [8.0, 8.0, 28.0, 8.0, 8.0, 8.0]
    t_block = [datetime(2025, 1, 6, 0) + k * er.ONE_HOUR for k in range(48)]
    kept_b, _, _ = detect_and_cluster(t_block, res_block, sig_block, is_offday=lambda d: True, min_kwh=40.0)
    assert len(kept_b) == 1 and kept_b[0]["ekwh"] >= 55.0, kept_b

    print("DETECTOR_V2 SELF-TEST OK")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="Run synthetic unit self-test")
    parser.add_argument("--workbook", type=Path, help="Original hourly Energy360 XLSX")
    args = parser.parse_args()

    if args.self_test:
        run_self_tests()
        if not args.workbook:
            return

    if not args.workbook:
        parser.error("Provide --workbook or --self-test")

    data = lr.read_workbook(args.workbook)
    is_offday = er.load_offday_calendar(args.workbook)
    times = [r.time for r in data]
    kwh = np.array([r.kwh for r in data])
    day_type = np.array(["Qeyri-iş günü" if r.regime == "Qeyri-iş günü" else "İş günü" for r in data])
    regime = np.array([r.regime for r in data])
    temp = np.array([r.temperature for r in data])
    occ = np.array([float(r.occupancy) for r in data])
    hours = np.array([t.hour for t in times])
    day_idx = np.arange(len(times)) // 24

    X = build_design_matrix(regime, hours, temp, occ)
    v1_eval = evaluate_suite(er.BENCHMARK_SCENARIOS_V1, data, times, kwh, regime, temp, occ, hours, day_idx, X, is_offday)
    v2_eval = evaluate_suite(SYNTHETIC_SUITE_V2, data, times, kwh, regime, temp, occ, hours, day_idx, X, is_offday)

    oof_pred, oof_sig = run_oof_12m(times, kwh, regime, hours, day_idx, X)
    oof_res = kwh - oof_pred
    oof_clusters, oof_total_clusters, oof_raw_runs = detect_and_cluster(
        times, oof_res, oof_sig, is_offday=is_offday, max_rows=er.MAX_ROWS - 1
    )
    chronic = measure_chronic_offday(times, kwh, day_type, temp, occ, hours)

    table_rows: list[er.TableRow] = []
    for idx, c in enumerate(oof_clusters, 1):
        cause, evidence = infer_cause_and_evidence(c, kwh, oof_pred, temp, occ)
        table_rows.append(
            er.TableRow(
                row_no=idx,
                start_date=c["sd"],
                end_date=c["ed"],
                part_of_day=c["pod"],
                excess_kwh=round(c["ekwh"], 2),
                cause=cause,
                evidence=evidence,
            )
        )
    c_row = chronic["row"]
    table_rows.append(
        er.TableRow(
            row_no=len(table_rows) + 1,
            start_date=c_row.start_date,
            end_date=c_row.end_date,
            part_of_day=c_row.part_of_day,
            excess_kwh=c_row.excess_kwh,
            cause=c_row.cause,
            evidence=c_row.evidence,
        )
    )
    val_errors = er.validate_table_rows(table_rows)
    if val_errors:
        raise ValueError(f"Invalid findings_v2.csv rows: {val_errors}")
    er.write_official_csv(HERE / "findings_v2.csv", table_rows)

    ep_total_kwh = sum(c["ekwh"] for c in oof_clusters)
    all_oof_clusters = detect_and_cluster(times, oof_res, oof_sig, is_offday=is_offday, max_rows=999)[0]
    all_ep_kwh = float(sum(c["ekwh"] for c in all_oof_clusters))
    ep_vec_all = np.zeros(len(times))
    for c in all_oof_clusters:
        for ep in c["sub_eps"]:
            i0 = int((ep.start - times[0]).total_seconds() // 3600)
            ep_vec_all[i0 : i0 + len(ep.weights)] = ep.weights
    offday_overlap_all = float(ep_vec_all[day_type == "Qeyri-iş günü"].sum())
    dedup_all_plus_chronic = all_ep_kwh + chronic["net_kwh"] - offday_overlap_all

    def fmt_eval(ev: dict, label: str) -> list[str]:
        h1s, h1t = ev["h1_sh"], ev["h1_tb"]
        v2s, v2t = ev["v2_sh"], ev["v2_tb"]
        syn_in_25 = len(ev["v2_sh"].details) - sum(1 for d in ev["v2_sh"].details if d["status"] == "missed")
        return [
            f"| Model | `strict_hourly` (keçərli / ±30% bonus) | `official_table` (keçərli / ±30% bonus) | 25 sətirdə sintetik / təbii |",
            f"|---|---:|---:|---:|",
            f"| Huber V1 ({label}) | {h1s.valid_findings}/10 ({h1s.energy_bonus_findings}/10) | {h1t.valid_findings}/10 ({h1t.energy_bonus_findings}/10) | {10 - sum(1 for d in h1s.details if d['status']=='missed')} / {h1s.unmatched_rows} (cəmi {h1s.evaluated_rows}) |",
            f"| Detector V2 Causal ({label}) | {v2s.valid_findings}/10 ({v2s.energy_bonus_findings}/10) | {v2t.valid_findings}/10 ({v2t.energy_bonus_findings}/10) | {syn_in_25} / {v2s.unmatched_rows} (cəmi {v2s.evaluated_rows}) |",
        ]

    lines = [
        "# Energy360 — Detector V2 (12 aylıq sızmasız OOF + canlı xronoloji müqayisə)",
        "",
        "Mənbə: A binası (Bakı) 2025 saatlıq sayğac dataseti "
        f"({len(data):,} saat). "
        f"Canlı xronoloji (`Jan–Oct` təlim → `Nov–Dec` test) MAE: **{v1_eval['mae_nov_dec']:.2f} kVt·saat**. "
        f"12 aylıq aylıq-blok OOF MAE: **{np.mean(np.abs(oof_res)):.2f} kVt·saat** (median |qalıq|: **{np.median(np.abs(oof_res)):.2f} kVt·saat**).",
        "",
        "## 1. Benchmark V1 (10 ilkin ssenari · Nov–Dec canlı xronoloji)",
        "",
        *fmt_eval(v1_eval, "V1"),
        "",
        f"Təbii (`native`) qaçışda Detector V2: {v1_eval['nat_rows']}/{v1_eval['nat_total_clusters']} klaster. "
        "İnyeksiyalı qaçışda `min_kwh` həssaslığı (`strict_hourly`): "
        + ", ".join(f"`{mk:g} kWh → {v}/10 (bonus {b}/10, {r} sətir)`" for mk, r, v, b, _ in v1_eval["sensitivity"])
        + ".",
        "",
        "## 2. Benchmark V2 (10 yeni çoxmiqyaslı ssenari: 1h pik, 14–16h zəif yük, gecəyarısı)",
        "",
        *fmt_eval(v2_eval, "V2"),
        "",
        "## 3. Tam 2025-ci il 12 aylıq OOF + xroniki qeyri-iş günü ixracı (`findings_v2.csv`)",
        "",
        f"- 12 aylıq OOF epizodik scan: {oof_raw_runs} xam pəncərə → **{oof_total_clusters} birləşdirilmiş klaster** "
        f"(cəmi {all_ep_kwh:,.1f} kVt·saat; `findings_v2.csv`-ə daxil edilən top-24 epizod: **{ep_total_kwh:,.1f} kVt·saat**).",
        f"- Xroniki `Qeyri-iş günü` kanalı ({chronic['hours']} saat, uyğun temperaturlu iş günü `00:00–06:59` bazasına qarşı): "
        f"xalis **+{chronic['net_kwh']:,.1f} kVt·saat** (orta **+{chronic['mean_diff']:.2f} kVt·saat/saat**; "
        f"gecə `00–06`: +{chronic['night_diff']:.2f}, gündüz `08–19`: +{chronic['day_diff']:.2f}).",
        f"- Top-24 epizod + 1 xroniki sətir = **25 sətir** (`validate_table_rows`: **0 xəta**), "
        f"cəmi əhatə olunan illik artıq sərfiyyat: **{ep_total_kwh + chronic['net_kwh']:,.1f} kVt·saat** "
        f"(bütün {oof_total_clusters} klaster + xroniki cəmi, {offday_overlap_all:,.1f} kVt·saat qeyri-iş günü kəsişməsi çıxılmaqla: **{dedup_all_plus_chronic:,.1f} kVt·saat**).",
        "",
        "| № | Başlanğıc | Son | Günün hissəsi | Artıq istehlak (kVt·saat) | Ehtimal olunan səbəb |",
        "|---:|---|---|---|---:|---|",
    ]
    for r in table_rows:
        lines.append(
            f"| {r.row_no} | {r.start_date.isoformat()} | {r.end_date.isoformat()} | {r.part_of_day} | {r.excess_kwh:.2f} | {r.cause} |"
        )
    (HERE / "detector_v2_results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"V1: valid={v1_eval['v2_sh'].valid_findings}/10 bonus={v1_eval['v2_sh'].energy_bonus_findings}/10")
    print(f"V2: valid={v2_eval['v2_sh'].valid_findings}/10 bonus={v2_eval['v2_sh'].energy_bonus_findings}/10")
    print(f"OOF 25 rows written to findings_v2.csv (total {ep_total_kwh + chronic['net_kwh']:.1f} kWh)")


if __name__ == "__main__":
    main()
