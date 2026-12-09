import os
import re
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

from .crosscheck import crosscheck
from .simulation import prepare

try:  # the findings engine needs pandas; without it the app falls back to the V2 path
    import pandas as pd
    from e360 import ingest as e_ingest
    from e360 import run as e_run
except ImportError:  # pragma: no cover
    e_ingest = e_run = None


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


def analyze_v2(hourly, equipment, config):
    """Original strict reader + Detector V2 segmentation (reference; ENERGY360_DETECTOR=v2)."""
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


def read_equipment(equipment):
    totals = {}
    if not equipment:
        return totals
    for n, r in enumerate(read(equipment, 4, 1), 5):
        if not r[0] or r[0] in totals or not isinstance(r[1], (float, int)) or not np.isfinite(r[1]) or r[1] < 0:
            raise Invalid("Avadanlıq sətri yanlışdır", [n])
        totals[r[0]] = r[1]
    if "CƏMİ" in totals and abs(totals.pop("CƏMİ") - sum(totals.values())) > 0.01:
        raise Invalid("Avadanlıq cəmi yanlışdır", [n])
    if len(totals) != 6:
        raise Invalid("Altı avadanlıq qrupu gözlənilir", [])
    return totals


def _building_name(raw) -> str | None:
    """'A binası — inzibati bina (Bakı)' → 'A binası': the name before a dash or parenthesis, at most 60 characters."""
    if not raw or str(raw).strip().lower() in ("nan", "none"):
        return None
    name = re.split(r"\s+[—–-]\s+|\s*\(", str(raw).strip())[0].strip(" .,:;")
    return name[:60] or None


def analyze(hourly, equipment, config, progress=None):
    """Tolerant reader → V2 leak-free OOF baseline → e360 findings, in the same episode schema.
    `progress(stage, done, total)` is called as each stage starts (stages: read, baseline, findings, savings)."""
    step = progress or (lambda *a: None)
    if e_run is None or os.environ.get("ENERGY360_DETECTOR", "e360") == "v2":
        return analyze_v2(hourly, equipment, config)
    step("read", 0, 1)
    with zipfile.ZipFile(hourly) as book:
        if sum(i.file_size for i in book.infolist()) > 64000000:
            raise Invalid("Excel faylı çox böyükdür", [])
    try:
        ds = e_ingest.load(hourly)
        df, issues = e_run.regularize(ds)
    except ValueError as exc:
        raise Invalid(str(exc), []) from exc
    totals = read_equipment(equipment)

    times = [t.to_pydatetime() for t in df["ts"]]
    y = df["kwh"].to_numpy(float)
    temp = df["temp"].to_numpy(float)
    occ = df["occ"].to_numpy(float)
    regime = e_run.regimes(df)
    hours = df["h"].to_numpy()
    off = regime == e_run.REGIME_OFF_DAY
    design = d.build_design_matrix(regime, hours, temp, occ)
    months = len({t.month for t in times})  # the baseline holds out one calendar month at a time
    step("baseline", 0, months)
    pred, sigma = d.run_oof_12m(times, y, regime, hours, np.arange(len(y)) // 24, design,
                                on_fold=lambda i, n: step("baseline", i, n))
    step("findings", 0, 1)
    eq = [dict(group=k, kwh=v, share=v / max(sum(totals.values()), 1)) for k, v in totals.items()] or None
    found = e_run.findings(df, pred, sigma, eq, ds.meta.get("staff"), occ_estimated=bool(ds.meta.get("occ_estimated")))
    checks = crosscheck(df, found[:25])

    series = [
        dict(timestamp=t.isoformat() + "+04:00", meter_observed=bool(df["meter_observed"].iat[i] == True), actual=float(y[i]), baseline=float(pred[i]),
             temperature=float(temp[i]), occupancy=float(occ[i]), regime=str(regime[i]))
        for i, t in enumerate(times)
    ]
    episodes = []
    age, excess = np.zeros_like(y), np.zeros_like(y)
    chronic_kwh = 0.0

    in_finding = np.zeros(len(y), bool)  # comparison hours never come from inside any finding
    for f in found[:25]:
        in_finding[np.asarray(f.hours, int)] = True

    def add(f, active, annual=False, check=None):
        ref = active[np.argmax((y - pred)[active])]
        mask = (hours == hours[ref]) & ((~off) if annual else (regime == regime[ref]))
        mask[active] = False
        mask[in_finding] = False
        peers = np.flatnonzero(mask)
        distance = abs(temp[peers] - temp[ref]) / 5 + abs(occ[peers] - occ[ref]) / 50
        nearest = peers[np.argsort(distance, kind="stable")[:30]]
        monthly = {}
        for idx in active:
            key = series[idx]["timestamp"][:7]
            monthly[key] = monthly.get(key, 0.0) + float(excess[idx])
        episodes.append(dict(
            row_no=len(episodes) + 1,
            ep_id=len(episodes) + 1,
            start_date=f.start.date(),
            end_date=f.end.date(),
            part_of_day=f.part,
            excess_kwh=round(f.kwh, 2),
            cause=f.cause,
            evidence=f.evidence,
            cause_class=f.cls,
            causes=f.causes,  # ranked [{"code", "label_az", "p"}]; p is None without the learned model
            equipment_hint=f.equipment,
            action=f.action,
            confidence=f.confidence,
            signal_z=round(float(f.z), 1),
            kind=f.kind,
            monthly_kwh=monthly,
            reference_hour=series[ref],
            peer_hours=[series[i] for i in nearest],
            peer_count=len(nearest),
            comparison_method="İş günlərinin eyni gecə saatı" if annual else "Eyni saat və rejim, yaxın temperatur və doluluq",
            crosscheck=check,
        ))

    for f, check in zip(found[:25], checks):
        idx = np.sort(f.hours)
        order = np.argsort(f.hours)
        # Savings input: only hours above expectation count (a below-expectation hour is not negative savings),
        # rescaled so the finding keeps its net kWh; where findings share hours the larger value is kept instead
        # of the later one overwriting it (from Vasif's integrate/dec08-jury).
        pos = np.maximum(0.0, np.asarray(f.excess_by_hour, float)[order])
        if pos.sum() > 0:
            pos *= max(f.kwh, 0.0) / pos.sum()
        age[idx] = np.where(pos > excess[idx], idx - idx[0], age[idx])
        excess[idx] = np.maximum(excess[idx], pos)
        if f.kind == "nonwork_uplift":
            chronic_kwh += f.kwh
        add(f, idx, annual=f.kind == "nonwork_uplift", check=check)

    step("savings", 0, 1)
    cache = None
    if totals:
        gap = abs(sum(totals.values()) - y.sum()) / max(y.sum(), 1)
        if 0.0001 < gap < 0.02:  # a few interpolated hours: keep the split, match the meter
            k = y.sum() / sum(totals.values())
            totals = {g: v * k for g, v in totals.items()}
            issues.append(f"Alt-sayğac cəmi sayğacdan {gap:.2%} fərqlənir; bölgü sayğaca uyğun miqyaslandı")
        try:
            cache = prepare(config, totals, times, y, temp, occ, regime, excess, age, chronic_kwh)
        except ValueError as exc:  # e.g. sub-meter totals no longer match after interpolated hours
            issues.append(f"Simulyator söndürüldü: {exc}")
    # Rows may share hours (e.g. a few all-day weeks inside the year-long non-working-day row). Each row keeps
    # its own kWh for the table; the building total counts every hour once (the larger row's excess there).
    tot, top, cnt = np.zeros_like(y), np.full_like(y, -np.inf), np.zeros(len(y), int)
    for f in found[:25]:
        hrs, ex = np.asarray(f.hours, int), np.asarray(f.excess_by_hour, float)
        np.add.at(tot, hrs, ex)
        np.maximum.at(top, hrs, ex)
        np.add.at(cnt, hrs, 1)
    overlap = float((tot[cnt > 1] - top[cnt > 1]).sum())
    rows_kwh = sum(e["excess_kwh"] for e in episodes)
    return dict(
        total_kwh=float(y.sum()),
        excess_kwh=round(rows_kwh - overlap, 2),
        rows_kwh=round(rows_kwh, 2),
        overlap_kwh=round(overlap, 2),
        episode_count=len(episodes),
        equipment=[dict(name=k, kwh=v) for k, v in totals.items()],
        series=series,
        episodes=episodes,
        cache=cache,
        issues=issues,
        workbook_name=_building_name(ds.meta.get("name")),
    )
