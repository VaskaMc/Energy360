import os
import sys
import zipfile
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import detector_v2 as d
import numpy as np
from scenario import excel_rows

from .simulation import prepare


class Invalid(ValueError):
    def __init__(self, message, rows):
        super().__init__(message)
        self.rows = rows


def read(path, header, column):
    with zipfile.ZipFile(path) as book:
        if sum(i.file_size for i in book.infolist()) > 64000000:
            raise Invalid("Excel faylı çox böyükdür", [])
    rows = excel_rows(path, header)
    if not rows or len(rows[0]) <= column or "kVt·saat" not in str(rows[0][column]):
        raise Invalid("Enerji vahidi kVt·saat olmalıdır", [header])
    return rows[1:]


def analyze(hourly, equipment, config):
    data = read(hourly, 10, 2)
    times, bad = [], []
    for i, r in enumerate(data):
        try:
            t = datetime.fromisoformat(f"{r[0]}T{r[1]}")
            if not i:
                start = datetime(t.year, 1, 1)
            if (
                t != start + timedelta(hours=i)
                or r[4] not in ("İş saatı", "Qeyri-iş saatı", "Qeyri-iş günü")
                or not all(
                    isinstance(r[j], (int, float)) and np.isfinite(r[j])
                    for j in (2, 5, 6)
                )
                or min(r[2], r[6]) < 0
            ):
                raise ValueError
            times.append(t)
        except (ValueError, TypeError, IndexError, UnboundLocalError):
            bad.append(i + 11)
    if (
        bad
        or not times
        or times[-1] + timedelta(hours=1) != start.replace(year=start.year + 1)
    ):
        raise Invalid(
            "Tam il, ardıcıl saatlar və düzgün ölçülər tələb olunur",
            bad[:50] or [11 + len(data)],
        )
    totals = {}
    if equipment:
        for n, r in enumerate(read(equipment, 4, 1), 5):
            if (
                not r[0]
                or r[0] in totals
                or not isinstance(r[1], (float, int))
                or not np.isfinite(r[1])
                or r[1] < 0
            ):
                raise Invalid("Avadanlıq sətri yanlışdır", [n])
            totals[r[0]] = r[1]
        if "CƏMİ" in totals and abs(totals.pop("CƏMİ") - sum(totals.values())) > 0.01:
            raise Invalid("Avadanlıq cəmi yanlışdır", [n])
        if len(totals) != 6:
            raise Invalid("Altı avadanlıq qrupu gözlənilir", [])
    y, temp, occ = np.array([(r[2], r[5], r[6]) for r in data], float).T
    regime = np.array([r[4] for r in data])
    hours = np.array([t.hour for t in times])
    off = regime == "Qeyri-iş günü"
    design = d.build_design_matrix(regime, hours, temp, occ)
    pred, sigma = d.run_oof_12m(
        times, y, regime, hours, np.arange(len(y)) // 24, design
    )
    blocks, _, _ = d.detect_and_cluster(
        times,
        y - pred,
        sigma,
        is_offday=d.er.load_offday_calendar(hourly),
        max_rows=10000,
    )
    chronic = d.measure_chronic_offday(
        times, y, np.where(off, "Qeyri-iş günü", "İş günü"), temp, occ, hours
    )
    series = [
        dict(
            timestamp=t.isoformat() + "+04:00",
            actual=float(y[i]),
            baseline=float(pred[i]),
            temperature=float(temp[i]),
            occupancy=float(occ[i]),
            regime=str(regime[i]),
        )
        for i, t in enumerate(times)
    ]
    episodes = []
    age, excess = np.zeros_like(y), np.zeros_like(y)

    def add(row, active, annual=False):
        ref = active[np.argmax((y - pred)[active])]
        mask = (hours == hours[ref]) & ((~off) if annual else (regime == regime[ref]))
        mask[active] = False
        peers = np.flatnonzero(mask)
        distance = abs(temp[peers] - temp[ref]) / 5 + abs(occ[peers] - occ[ref]) / 50
        nearest = peers[np.argsort(distance, kind="stable")[:30]]
        item = asdict(row)
        if not annual:
            monthly = {}
            for idx in active:
                key = series[idx]["timestamp"][:7]
                monthly[key] = monthly.get(key, 0.0) + float(excess[idx])
            item["monthly_kwh"] = monthly
        item.update(
            row_no=len(episodes) + 1,
            ep_id=len(episodes) + 1,
            reference_hour=series[ref],
            peer_hours=[series[i] for i in nearest],
            peer_count=len(nearest),
            comparison_method="İş günlərinin eyni gecə saatı"
            if annual
            else "Eyni saat və rejim, yaxın temperatur və doluluq",
        )
        episodes.append(item)

    for c in sorted(blocks, key=lambda b: -b["sz"] * np.log1p(b["ekwh"]))[:24]:
        active = []
        for ep in c["sub_eps"]:
            i = int((ep.start - times[0]).total_seconds() / 3600)
            idx = np.arange(i, i + len(ep.weights))
            age[idx] = idx - c["s"]
            excess[idx] = ep.weights
            active.extend(idx)
        cause, proof = d.infer_cause_and_evidence(c, y, pred, temp, occ)
        add(
            d.er.TableRow(
                0, c["sd"], c["ed"], c["pod"], round(c["ekwh"], 2), cause, proof
            ),
            active,
        )
    if chronic["net_kwh"] > 0:
        add(chronic["row"], np.flatnonzero(off & (hours < 7)), True)
    cache = (
        prepare(
            config, totals, times, y, temp, occ, regime, excess, age, chronic["net_kwh"]
        )
        if equipment
        else None
    )
    return dict(
        total_kwh=float(y.sum()),
        excess_kwh=round(sum(e["excess_kwh"] for e in episodes), 2),
        episode_count=len(episodes),
        equipment=[dict(name=k, kwh=v) for k, v in totals.items()],
        series=series,
        episodes=episodes,
        cache=cache,
    )
