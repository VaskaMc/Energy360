"""Portfolio: every building the user may see, its latest analysis in one row, ranked by where to send the engineer.

Reads only what is stored: the analysis meta and, through SQLite's JSON functions, a few fields of the stored result
(period, tariff, the episodes' kWh, cause and part of day), never the hourly series as Python objects. Decisions and
interventions decide what is still open: a finding the engineer rejected or whose fix is recorded as completed is
not money left on the table.
"""

from __future__ import annotations

import json

from fastapi import APIRouter

# import backend.main first (uvicorn does); it includes this router after defining these names
from .main import User, db

router = APIRouter()

DEFAULT_TARIFF = 0.125
YEAR_HOURS = 8760
PARTS = ["gecə", "səhər tezdən", "iş saatları", "axşam", "bütün gün", "qeyri-iş günü"]
ALLDAY = "bütün gün"
NONWORK = "qeyri-iş günü"

_HEAD = """
select json_extract(result, '$.series[0].timestamp'),
       json_extract(result, '$.series[' || (json_array_length(result, '$.series') - 1) || '].timestamp'),
       json_array_length(result, '$.series'),
       json_extract(result, '$.total_kwh'),
       json_extract(result, '$.excess_kwh'),
       json_extract(result, '$.building.tariff'),
       json_extract(result, '$.cache') is not null
from analyses where id = ?
"""
_EPISODES = """
select json_extract(e.value, '$.ep_id'), json_extract(e.value, '$.excess_kwh'), json_extract(e.value, '$.cause_class'),
       json_extract(e.value, '$.part_of_day'), json_extract(e.value, '$.start_date'), json_extract(e.value, '$.end_date'),
       json_extract(e.value, '$.kind')
from analyses a, json_each(a.result, '$.episodes') e where a.id = ?
"""


def _latest(c, ids: list[str], demo: bool = False) -> dict[str, dict]:
    """Newest analysis per building by created_at (as the app's store picks it), later insert on a tie.
    demo: include demo-button analyses (only for a visitor who ran the demo)."""
    out: dict[str, dict] = {}
    if not ids:
        return out
    q = f"select bid, meta from analyses where bid in ({','.join('?' * len(ids))}) order by rowid"
    for bid, meta in c.execute(q, ids):
        m = json.loads(meta)
        if m.get("sample") and not demo:
            continue
        if bid not in out or m.get("created_at", "") >= out[bid].get("created_at", ""):
            out[bid] = m
    return out


def _last(c, table: str, aid: str) -> dict[int, dict]:
    """Latest version per finding from decisions / interventions."""
    out: dict[int, dict] = {}
    for ep, body in c.execute(f"select ep, body from {table} where aid = ? order by v", (aid,)):
        out[int(ep)] = json.loads(body)
    return out


def _overlaps(a: dict, b: dict) -> bool:
    """Two table rows count some of the same hours: their dates meet and their parts of day share hours.
    A non-working-day run inside the chronic non-working-day row is already netted by the engine."""
    if a["start"] > b["end"] or b["start"] > a["end"]:
        return False
    if ALLDAY in (a["part"], b["part"]):
        return True
    return a["part"] == b["part"] and a["part"] != NONWORK


def _summary(c, bid: str, name: str, cfg: dict, meta: dict) -> dict:
    aid = meta["analysis_id"]
    start, end, hours, total, excess, tariff, has_cache = c.execute(_HEAD, (aid,)).fetchone()
    tariff = float(tariff or cfg.get("tariff") or DEFAULT_TARIFF)
    hours = int(hours or 0)
    total = float(total if total is not None else meta.get("total_kwh", 0))
    excess = float(excess if excess is not None else meta.get("excess_kwh", 0))
    # money per year: the analysed period scaled to 8 760 h when the file is not one year long
    scale = YEAR_HOURS / hours if hours else 1.0
    annualised = abs(hours - YEAR_HOURS) > 48
    decisions = _last(c, "decisions", aid)
    works = _last(c, "interventions", aid)

    eps = []
    for ep, kwh, cls, part, s, e, kind in c.execute(_EPISODES, (aid,)):
        ep = int(ep)
        status = (decisions.get(ep) or {}).get("status", "pending")
        fixed = bool((works.get(ep) or {}).get("completion"))
        eps.append(dict(ep_id=ep, kwh=float(kwh or 0), cls=cls or "", part=part or "", start=s or "", end=e or "",
                        kind=kind or "", status=status, fixed=fixed))
    live = [x for x in eps if x["status"] != "rejected"]
    open_ = [x for x in live if not x["fixed"]]
    counts = {k: sum(x["status"] == k for x in eps) for k in ("pending", "approved", "needs_check", "rejected")}
    counts["fixed"] = sum(x["fixed"] for x in live)

    by_cls: dict[str, float] = {}
    for x in open_ or live:
        by_cls[x["cls"]] = by_cls.get(x["cls"], 0.0) + x["kwh"]
    top_cls = max(by_cls.items(), key=lambda kv: kv[1]) if by_cls else None
    base = sum(by_cls.values())
    parts = {p: 0.0 for p in PARTS}
    for x in live:
        parts[x["part"]] = parts.get(x["part"], 0.0) + x["kwh"]
    first = max(open_, key=lambda x: x["kwh"]) if open_ else None
    overlapping: set[int] = set()
    for i, a in enumerate(live):
        for j in range(i + 1, len(live)):
            if _overlaps(a, live[j]):
                overlapping |= {i, j}
    open_kwh = sum(x["kwh"] for x in open_)
    return dict(
        building_id=bid, name=name, status="analysed", analysis_id=aid, created_at=meta.get("created_at"),
        model_version=meta.get("model_version"), period=dict(start=(start or "")[:10], end=(end or "")[:10]),
        hours=hours, total_kwh=round(total, 1), findings=len(eps), excess_kwh=round(excess, 1),
        excess_pct=round(excess / total * 100, 2) if total else None, tariff=tariff,
        azn=round(excess * tariff, 2), azn_year=round(excess * tariff * scale, 2), annualised=annualised,
        open=dict(findings=len(open_), kwh=round(open_kwh, 1), azn_year=round(open_kwh * tariff * scale, 2)),
        decisions=counts,
        top_cause=dict(code=top_cls[0], kwh=round(top_cls[1], 1), share=round(top_cls[1] / base, 3) if base else None) if top_cls else None,
        first_finding=dict(ep_id=first["ep_id"], cause_class=first["cls"], part_of_day=first["part"], start_date=first["start"],
                           end_date=first["end"], excess_kwh=round(first["kwh"], 1),
                           azn_year=round(first["kwh"] * tariff * scale, 2)) if first else None,
        parts={p: round(v, 1) for p, v in parts.items()},
        overlapping_rows=len(overlapping), simulator=bool(has_cache),
    )


@router.get("/api/portfolio")
def portfolio(u: User, demo: bool = False):
    ids = list(u["building_ids"])
    with db() as c:
        configs = {i: json.loads(b) for i, b in c.execute("select id, config from buildings")}
        latest = _latest(c, ids, demo)
        items = []
        for bid in ids:
            cfg = configs.get(bid, {})
            name = cfg.get("name", bid)
            if bid in latest:
                items.append(_summary(c, bid, name, cfg, latest[bid]))
            else:
                items.append(dict(building_id=bid, name=name, status="no_analysis",
                                  tariff=float(cfg.get("tariff") or DEFAULT_TARIFF)))
    done = sorted((x for x in items if x["status"] == "analysed"), key=lambda x: (-x["open"]["azn_year"], -x["excess_kwh"]))
    for i, x in enumerate(done, 1):
        x["rank"] = i
    rest = [x for x in items if x["status"] != "analysed"]
    total_kwh = sum(x["total_kwh"] for x in done)
    excess = sum(x["excess_kwh"] for x in done)
    return dict(
        items=done + rest,
        totals=dict(
            buildings=len(items), analysed=len(done), without_analysis=len(rest),
            hours=sum(x["hours"] for x in done), total_kwh=round(total_kwh, 1),
            findings=sum(x["findings"] for x in done), excess_kwh=round(excess, 1),
            excess_pct=round(excess / total_kwh * 100, 2) if total_kwh else None,
            azn_year=round(sum(x["azn_year"] for x in done), 2),
            open_findings=sum(x["open"]["findings"] for x in done),
            open_kwh=round(sum(x["open"]["kwh"] for x in done), 1),
            open_azn_year=round(sum(x["open"]["azn_year"] for x in done), 2),
        ),
        rank_by="open.azn_year: findings not rejected and not fixed, AZN per year at each building's tariff",
    )
