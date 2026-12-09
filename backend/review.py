"""Review mode: people check the findings table before it is handed in.

A reviewer can edit a row's dates, part of day, kWh, cause and evidence (the engine's values stay, the edit is
stored beside them), add rows (from the candidate list or by hand), and dismiss candidates. Approve / reject uses
the existing engineer decision (POST .../decision). The final table is: engine rows not rejected, with edits
applied, plus added rows, largest first, at most 25 (export with final=true).

Candidates: short events the engine does not report (e360/short.py): 1–3 hour spikes and multi-day early-start /
evening-overrun runs. They are not added automatically: on held-out synthetic years most of them are false
(ml/README.md, "Short events"), so a person decides from the chart.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from typing import Literal

import numpy as np
import pandas as pd
from fastapi import APIRouter
from pydantic import Field

from .main import BASE, Analysis, Params, User, db, fail, now
from e360 import short

router = APIRouter()
PARTS = ("gecə", "səhər tezdən", "iş saatları", "axşam", "bütün gün", "qeyri-iş günü")
MAX_ROWS = 25
CAND_P = dict(z=7.0, min_rel=0.3, sh_unit=2.0, sh_run=8.0)  # more sensitive than benched: a person checks each one

with db() as _c:
    _c.executescript("""
    CREATE TABLE IF NOT EXISTS review_edits(aid TEXT, ep INTEGER, body TEXT, PRIMARY KEY(aid, ep));
    CREATE TABLE IF NOT EXISTS review_extra(aid TEXT, rid TEXT, body TEXT, PRIMARY KEY(aid, rid));
    CREATE TABLE IF NOT EXISTS review_dismissed(aid TEXT, cid TEXT, PRIMARY KEY(aid, cid));
    """)


def _can(u):
    if u["role"] not in ("engineer", "analyst"):
        fail(403, "forbidden", "Yalnız mühəndis və analitik cədvəli dəyişə bilər")


class RowFields(Params):
    start_date: date
    end_date: date
    part_of_day: Literal["gecə", "səhər tezdən", "iş saatları", "axşam", "bütün gün", "qeyri-iş günü"]
    excess_kwh: float = Field(gt=0, le=1e8)
    cause: str = Field(min_length=3, max_length=600)
    evidence: str = Field(min_length=3, max_length=600)
    source: str = Field(default="manual", max_length=80)


def _check_dates(r: RowFields, a: dict):
    if r.end_date < r.start_date:
        fail(422, "dates", "Son tarix başlanğıcdan əvvəl ola bilməz")
    first, last = a["series"][0]["timestamp"][:10], a["series"][-1]["timestamp"][:10]
    if str(r.start_date) < first or str(r.end_date) > last:
        fail(422, "dates", f"Tarixlər faylın dövründə olmalıdır ({first} – {last})")


# ---------------------------------------------------------------- candidates

_CAND: dict[str, list[dict]] = {}


def _frame(a: dict) -> pd.DataFrame:
    s = a["series"]
    ts = pd.to_datetime([h["timestamp"][:19] for h in s])
    return pd.DataFrame(dict(kwh=[h["actual"] for h in s], pred=[h["baseline"] for h in s], h=ts.hour, date=ts.normalize(),
                             work=[h["regime"] != "Qeyri-iş günü" for h in s], regime=[h["regime"] for h in s]))


def part_mask(df: pd.DataFrame, start: str, end: str, part: str) -> np.ndarray:
    d = df["date"].dt.strftime("%Y-%m-%d").to_numpy()
    h = df["h"].to_numpy()
    work = df["work"].to_numpy(bool)
    m = (d >= start) & (d <= end)
    if part == "qeyri-iş günü":
        return m & ~work
    if part == "bütün gün":
        return m
    if part == "gecə":
        return m & ((h >= 23) | (h <= 4))
    rng = {"səhər tezdən": (5, 8), "iş saatları": (8, 18), "axşam": (18, 23)}[part]
    return m & (h >= rng[0]) & (h < rng[1]) & (work if part == "iş saatları" else True)


def _sigma(df: pd.DataFrame) -> np.ndarray:
    """Robust spread of actual − expected per regime × hour (the analysis keeps the expectation, not its spread)."""
    r = df["kwh"] - df["pred"]
    g = r.groupby([df["regime"], df["h"]])
    mad = g.transform(lambda x: (x - x.median()).abs().median() * 1.4826)
    return np.maximum(mad.to_numpy(float), np.maximum(0.03 * df["pred"].to_numpy(float), 1.0))


def _texts(c: dict, df: pd.DataFrame) -> tuple[str, str]:
    num = lambda v: f"{round(v):,}".replace(",", " ")  # noqa: E731
    if c["kind"] == "short":
        h0, n = c["first_hour"], c["n_hours"]
        idx = c["hours"]
        act = df["kwh"].to_numpy()[idx].mean()
        ref = act - c["kwh"] / n
        pct = round((act - ref) / max(ref, 1e-9) * 100)
        cause = "Qısa müddətli yük sıçrayışı: avadanlıq qrafikdən kənar və ya əl ilə işə salınıb (soyutma, AHU, qızdırıcı)"
        ev = (f"{c['start']} {h0:02d}:00–{h0 + n - 1:02d}:59: orta {num(act)} vs yaxın günlərin eyni saatı {num(ref)} "
              f"kVt·saat/saat (+{pct} %, z={c['z']:.0f}); {n} saat, ətraf saatlar normaldır")
    else:
        hours = "05:00–07:59" if c["part"] == "səhər tezdən" else "18:00–22:59"
        per_day = c["kwh"] / max(c["n_days"], 1)
        cause = ("HVAC/işıqlandırma iş saatından əvvəl tez işə düşür: BMS qrafikinin başlama vaxtı" if c["part"] == "səhər tezdən"
                 else "HVAC/işıqlandırma iş saatından sonra sönmür: BMS qrafikinin dayanma vaxtı")
        ev = (f"{c['n_days']} iş günü, {hours}: gözləniləndən gündə orta +{num(per_day)} kVt·saat (birgə z={c['z']:.0f}); "
              f"eyni saatlar digər iş günlərində normaldır")
    return cause, ev


def candidates(a: dict) -> list[dict]:
    aid = a["analysis_id"]
    if aid in _CAND:
        return _CAND[aid]
    df = _frame(a)
    taken = np.zeros(len(df), bool)
    for e in a["episodes"]:
        taken |= part_mask(df, e["start_date"], e["end_date"], e["part_of_day"])
    pred = df["pred"].to_numpy(float)
    found = short.detect(df, taken, CAND_P) + short.detect_shoulder(df, pred, _sigma(df), taken, CAND_P)
    out = []
    for c in sorted(found, key=lambda c: -c["kwh"])[:12]:
        cause, ev = _texts(c, df)
        key = f"{c['kind']}|{c['start']}|{c['end']}|{c['part']}|{c.get('first_hour', c.get('n_days'))}"
        out.append(dict(cid=hashlib.sha1(key.encode()).hexdigest()[:10], kind="spike" if c["kind"] == "short" else "shoulder",
                        start_date=c["start"], end_date=c["end"], part_of_day=c["part"], excess_kwh=round(c["kwh"], 1),
                        z=round(c["z"], 1), hours=int(c.get("n_hours") or 0), days=int(c.get("n_days") or 1),
                        first_hour=c.get("first_hour"), cause=cause, evidence=ev))
    _CAND[aid] = out
    return out


# ---------------------------------------------------------------- final table


def state(a: dict) -> dict:
    aid = a["analysis_id"]
    with db() as c:
        edits = {ep: json.loads(b) for ep, b in c.execute("select ep, body from review_edits where aid=?", (aid,))}
        extra = [dict(rid=rid, **json.loads(b)) for rid, b in c.execute("select rid, body from review_extra where aid=? order by rowid", (aid,))]
        dismissed = {cid for (cid,) in c.execute("select cid from review_dismissed where aid=?", (aid,))}
    return dict(edits=edits, extra=extra, dismissed=dismissed)


FIELDS = ("start_date", "end_date", "part_of_day", "excess_kwh", "cause", "evidence")


def final_rows(a: dict, st: dict | None = None) -> list[dict]:
    st = st or state(a)
    rows = []
    for e in a["episodes"]:
        status = (e.get("decision") or {}).get("status")
        if status == "rejected":
            continue
        base = {k: e[k] for k in FIELDS}
        base.update({k: v for k, v in (st["edits"].get(e["ep_id"]) or {}).items() if k in FIELDS})
        rows.append(dict(base, origin="engine", ep_id=e["ep_id"], status=status, edited=e["ep_id"] in st["edits"]))
    for x in st["extra"]:
        rows.append(dict({k: x[k] for k in FIELDS}, origin="added", rid=x["rid"], source=x.get("source", "manual"), status=None, edited=False))
    rows.sort(key=lambda r: -float(r["excess_kwh"]))
    for i, r in enumerate(rows, 1):
        r["no"] = i
    return rows


def checks(rows: list[dict]) -> list[dict]:
    """The jury's rules, as plain messages: level error blocks the export, warn is for a person to judge."""
    out = []
    if len(rows) > MAX_ROWS:
        out.append(dict(level="error", text=f"Cədvəldə {len(rows)} sətir var, ən çox {MAX_ROWS} olmalıdır: ən kiçikləri rədd edin."))
    for r in rows:
        if r["part_of_day"] not in PARTS:
            out.append(dict(level="error", no=r["no"], text=f"Sətir {r['no']}: günün hissəsi icazəli variantlardan deyil."))
        if not str(r["evidence"]).strip():
            out.append(dict(level="error", no=r["no"], text=f"Sətir {r['no']}: sübut boşdur (jüri belə sətri saymır)."))
        if r["end_date"] < r["start_date"]:
            out.append(dict(level="error", no=r["no"], text=f"Sətir {r['no']}: son tarix başlanğıcdan əvvəldir."))
    for i, x in enumerate(rows):
        for y in rows[i + 1:]:
            if x["part_of_day"] == y["part_of_day"] and x["start_date"] <= y["end_date"] and y["start_date"] <= x["end_date"]:
                out.append(dict(level="warn", text=f"Sətir {x['no']} və {y['no']}: eyni günün hissəsi və kəsişən dövr. Jüri bunları bir tapıntı "
                                                    f"sayır və kVt·saatı toplayır: eyni problemdirsə birini rədd edin."))
    return out


@router.get(BASE + "/review")
def review(a: Analysis):
    st = state(a)
    rows = final_rows(a, st)
    cands = [dict(c, dismissed=c["cid"] in st["dismissed"], added=any(x.get("source") == c["cid"] for x in st["extra"]))
             for c in candidates(a)]
    rejected = [dict({k: e[k] for k in FIELDS}, ep_id=e["ep_id"]) for e in a["episodes"]
                if (e.get("decision") or {}).get("status") == "rejected"]
    return dict(rows=rows, rejected=rejected, candidates=cands, checks=checks(rows),
                total_kwh=round(sum(float(r["excess_kwh"]) for r in rows), 1), max_rows=MAX_ROWS,
                original={e["ep_id"]: {k: e[k] for k in FIELDS} for e in a["episodes"]})


@router.put(BASE + "/review/rows/{ep_id}")
def edit_row(id: str, ep_id: int, p: RowFields, a: Analysis, u: User):
    _can(u)
    if not 1 <= ep_id <= len(a["episodes"]):
        fail(404, "episode_missing")
    _check_dates(p, a)
    body = p.model_dump(mode="json", exclude={"source"})
    body.update(user_id=u["user_id"], timestamp=now())
    with db() as c:
        c.execute("insert or replace into review_edits values (?,?,?)", (id, ep_id, json.dumps(body)))
    return body


@router.delete(BASE + "/review/rows/{ep_id}")
def reset_row(id: str, ep_id: int, a: Analysis, u: User):
    _can(u)
    with db() as c:
        c.execute("delete from review_edits where aid=? and ep=?", (id, ep_id))
    return dict(ok=True)


@router.post(BASE + "/review/extra")
def add_row(id: str, p: RowFields, a: Analysis, u: User):
    _can(u)
    _check_dates(p, a)
    rid = hashlib.sha1(f"{id}{now()}{p.start_date}{p.part_of_day}".encode()).hexdigest()[:10]
    body = p.model_dump(mode="json")
    body.update(user_id=u["user_id"], timestamp=now())
    with db() as c:
        if p.source != "manual" and c.execute("select 1 from review_extra where aid=? and body like ?", (id, f'%"source": "{p.source}"%')).fetchone():
            fail(409, "already_added", "Bu namizəd artıq cədvəldədir")
        c.execute("insert into review_extra values (?,?,?)", (id, rid, json.dumps(body)))
    return dict(rid=rid, **body)


@router.put(BASE + "/review/extra/{rid}")
def edit_extra(id: str, rid: str, p: RowFields, a: Analysis, u: User):
    _can(u)
    _check_dates(p, a)
    with db() as c:
        old = c.execute("select body from review_extra where aid=? and rid=?", (id, rid)).fetchone()
        if not old:
            fail(404, "row_missing")
        body = p.model_dump(mode="json")
        body.update(source=json.loads(old[0]).get("source", "manual"), user_id=u["user_id"], timestamp=now())
        c.execute("update review_extra set body=? where aid=? and rid=?", (json.dumps(body), id, rid))
    return dict(rid=rid, **body)


@router.delete(BASE + "/review/extra/{rid}")
def remove_extra(id: str, rid: str, a: Analysis, u: User):
    _can(u)
    with db() as c:
        c.execute("delete from review_extra where aid=? and rid=?", (id, rid))
    return dict(ok=True)


@router.post(BASE + "/review/candidates/{cid}/dismiss")
def dismiss(id: str, cid: str, a: Analysis, u: User):
    _can(u)
    with db() as c:
        c.execute("insert or ignore into review_dismissed values (?,?)", (id, cid))
    return dict(ok=True)


@router.delete(BASE + "/review/candidates/{cid}/dismiss")
def undismiss(id: str, cid: str, a: Analysis, u: User):
    _can(u)
    with db() as c:
        c.execute("delete from review_dismissed where aid=? and cid=?", (id, cid))
    return dict(ok=True)


@router.delete(BASE + "/review")
def reset(id: str, a: Analysis, u: User):
    """Back to the engine's table: edits, added rows and dismissed candidates are removed (decisions stay)."""
    _can(u)
    with db() as c:
        for t in ("review_edits", "review_extra", "review_dismissed"):
            c.execute(f"delete from {t} where aid=?", (id,))
    return dict(ok=True)
