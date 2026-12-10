import hashlib
import json
import os
import sqlite3
import tempfile
import time
import uuid
import zipfile
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, Form, Header, HTTPException, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .analysis import Invalid, analyze, d
from .simulation import simulate
from . import assistant
from .plain import plain
from .verification import Record, measure
from .seasonal import Settings, compute

app = FastAPI(docs_url=None, redoc_url=None)
if os.environ.get("ENERGY360_DEV_CORS"):  # local Next.js dev server on another port
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(CORSMiddleware, allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+", allow_methods=["*"], allow_headers=["*"])
ROOT = Path(__file__).resolve().parents[1]
DB = Path(
    os.getenv(
        "ENERGY_DB",
        Path(os.getenv("LOCALAPPDATA", Path.home())) / "Energy360" / "demo.sqlite",
    )
)
DB.parent.mkdir(parents=True, exist_ok=True)
MODEL = ("detector_v2" if os.environ.get("ENERGY360_DETECTOR") == "v2" else "e360(v2-oof,mv1,cause-hgb1,part-hgb1,xc2,rf6)") + "+scenario_v4.1"
BASE = "/api/analyses/{id}"
roles = ["engineer", "operator", "analyst", "executive"]
DEFAULT_NAMES = {"A binası", "Bina", "Yeni bina", "Nümunə bina"}  # names the app gave, which an uploaded workbook may replace


@contextmanager
def db():
    with closing(sqlite3.connect(DB, timeout=15)) as con, con:
        yield con


def now():
    return datetime.now(timezone(timedelta(hours=4))).isoformat()


def fail(status, code, message="", rows=None):
    raise HTTPException(
        status, dict(code=code, message=message or code, rows=rows or [])
    )


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse(
        {
            "detail": dict(
                code="invalid_request", message=str(exc.errors()[0]["msg"]), rows=[]
            )
        },
        422,
    )


class Params(BaseModel):
    model_config = ConfigDict(
        allow_inf_nan=False, extra="forbid", str_strip_whitespace=True
    )


Rate = Annotated[float, Field(ge=0, le=1)]
Money = Annotated[float, Field(ge=0, le=1e10)]


class Building(Params):
    name: str = Field(min_length=1, max_length=120)
    floors: int = Field(default=12, gt=0)
    rooms_per_floor: int = Field(default=55, gt=0)
    area: float = Field(default=27900, gt=0)  # v3 dataset (the brief says 18 600; the organisers' final file says 27 900)
    common_ratio: float = Field(default=0.2, ge=0, lt=1)
    tariff: Money = 0.125
    protected_rooms: int = Field(default=12, ge=0)


class Decision(Params):
    status: Literal["approved", "rejected", "needs_check"]
    reason: str = Field(min_length=1, max_length=500)
    note: str = Field(default="", max_length=2000)
    version: int = Field(ge=0)


class Options(Params):
    delay_hours: int = Field(default=3, ge=0, le=8784)
    capture_rate: Rate = 0.5
    chronic_share: Rate = 0.5
    rebound: Rate = 0.1
    tariff: Money | None = None
    commercial_mode: Literal["portfolio", "esco"] = "portfolio"
    building_count: int = Field(default=20, ge=1, le=100000)
    annual_license_azn: Money = 15000
    integration_cost_per_building_azn: Money = 500
    esco_share: Rate = 0.25


with db() as con:
    con.executescript("""
    CREATE TABLE IF NOT EXISTS buildings(id TEXT PRIMARY KEY, config TEXT);
    CREATE TABLE IF NOT EXISTS analyses(id TEXT PRIMARY KEY,bid TEXT,meta TEXT,result TEXT);
    CREATE TABLE IF NOT EXISTS decisions(aid TEXT,ep INTEGER,v INTEGER,body TEXT,PRIMARY KEY(aid,ep,v));
    CREATE TABLE IF NOT EXISTS interventions(aid TEXT,ep INTEGER,v INTEGER,body TEXT,PRIMARY KEY(aid,ep,v));
    """)
    con.execute(
        "INSERT OR IGNORE INTO buildings VALUES (?,?)",
        ("b_a", Building(name="Bina").model_dump_json()),
    )
    # the organisers' final file (v3) says 27 900 m²; the brief said 18 600 (the old default stored for b_a)
    con.execute("UPDATE buildings SET config=json_set(config,'$.area',27900) WHERE id='b_a' AND json_extract(config,'$.area')=18600")


def profile(
    x_user_id: str = Header("u_engineer"), x_user_role: str | None = Header(None)
):
    with db() as c:
        ids = [r[0] for r in c.execute("select id from buildings order by rowid")]
    profiles = [
        dict(user_id="u_" + r, role=r, building_ids=ids[:1] if r == "operator" else ids)
        for r in roles
    ]
    for u in profiles:
        if u["user_id"] == x_user_id and x_user_role in (None, u["role"]):
            return dict(**u, demo_profiles=profiles)
    fail(403, "forbidden")


User = Annotated[dict, Depends(profile)]


def permit(u, bid):
    if bid not in u["building_ids"]:
        fail(403, "building_forbidden")


@app.get("/api/me")
def me(u: User):
    return u


@app.get("/api/buildings")
def buildings(u: User):
    with db() as c:
        return dict(
            items=[
                dict(building_id=i, **json.loads(b))
                for i, b in c.execute("select * from buildings")
                if i in u["building_ids"]
            ]
        )


@app.post("/api/buildings")
def create(b: Building, u: User):
    if u["role"] not in ("engineer", "analyst"):
        fail(403, "forbidden")
    if b.protected_rooms > b.floors * b.rooms_per_floor:
        fail(422, "protected_rooms")
    bid = uuid.uuid4().hex
    with db() as c:
        c.execute("insert into buildings values (?,?)", (bid, b.model_dump_json()))
    return dict(building_id=bid, **b.model_dump())


@app.get("/api/analyses")
def listing(building_id: str, u: User, demo: bool = False):
    """Analyses of a building. The demo (run from the demo button) is per visitor: listed only with demo=1,
    which a browser sends after it ran the demo itself, so one visitor's demo never shows to another.
    The same file uploaded as one's own is a separate, ordinary analysis."""
    permit(u, building_id)
    with db() as c:
        items = [
            json.loads(r[0])
            for r in c.execute(
                "select meta from analyses where bid=? order by rowid desc",
                (building_id,),
            )
        ]
    items = [{**m, "sample": bool(m.get("sample"))} for m in items]
    return dict(items=[m for m in items if demo or not m["sample"]])


@app.delete("/api/analyses/{id}")
def remove(id: str, u: User):
    """Delete an analysis with its decisions and interventions (the demo data, or a wrong upload)."""
    if u["role"] not in ("engineer", "analyst"):
        fail(403, "forbidden")
    with db() as c:
        r = c.execute("select bid from analyses where id=?", (id,)).fetchone()
        if not r:
            fail(404, "analysis_missing")
        permit(u, r[0])
        for t in ("decisions", "interventions", "review_edits", "review_extra", "review_dismissed"):
            if c.execute("select 1 from sqlite_master where type='table' and name=?", (t,)).fetchone():
                c.execute(f"delete from {t} where aid=?", (id,))
        c.execute("delete from analyses where id=?", (id,))
    return dict(deleted=id)


def save(f, path):
    if f is None:
        return None
    data = f.file.read(16000001)
    if len(data) > 16000000:
        fail(413, "file_size")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


SAMPLES = ROOT / "backend" / "samples"
SAMPLE = dict(hourly=SAMPLES / "hourly-2025.xlsx", equipment=SAMPLES / "equipment-2025.xlsx")
PROGRESS: dict[str, dict] = {}  # progress_id → current stage; one uvicorn worker, so in-process state is enough


def _progress(pid: str | None):
    if not pid:
        return None
    t0 = time.time()
    PROGRESS[pid] = dict(stage="upload", done=0, total=1, elapsed=0.0)
    for k in [k for k, v in PROGRESS.items() if time.time() - v.get("t0", time.time()) > 600]:
        PROGRESS.pop(k, None)

    def step(stage, done, total):
        PROGRESS[pid] = dict(stage=stage, done=done, total=total, elapsed=round(time.time() - t0, 2), t0=t0)

    return step


@app.get("/api/progress/{pid}")
def progress(pid: str, u: User):
    # unknown id: the upload has not reached the server yet (or finished long ago); the client stops polling when its POST returns
    p = PROGRESS.get(pid) or dict(stage="upload", done=0, total=1, elapsed=0.0)
    return {k: v for k, v in p.items() if k != "t0"}


def _run(u, building_id: str, h: Path, e: Path | None, sha: str, eq_sha: str | None, pid: str | None, demo: bool = False):
    """Analyse a saved workbook for a building (cached by file hashes, building settings and model)."""
    permit(u, building_id)
    if u["role"] not in ("engineer", "analyst"):
        fail(403, "forbidden")
    b = next(i for i in buildings(u)["items"] if i["building_id"] == building_id)
    meta = dict(building_id=building_id, sha256=sha, equipment_sha256=eq_sha, model_version=MODEL)
    if demo:
        meta["sample"] = True  # its own cache entry: the demo never merges with an own upload of the same file
    # the name does not change the analysis, and the first upload may rename the building from the workbook
    params = {k: v for k, v in b.items() if k != "name"}
    key = hashlib.sha256(json.dumps([meta, params], sort_keys=True).encode()).hexdigest()
    with db() as c:
        existing = c.execute("select meta from analyses where id=?", (key,)).fetchone()
    if existing:
        if pid:
            PROGRESS[pid] = dict(stage="done", done=1, total=1, elapsed=0.0, t0=time.time())
        return dict(**json.loads(existing[0]), reused=True)
    step = _progress(pid)
    try:
        res = analyze(h, e, Building(**{k: b[k] for k in Building.model_fields}), step)
    except Invalid as exc:
        PROGRESS.pop(pid or "", None)  # the poller stops on 404; the POST carries the error
        fail(422, "invalid_workbook", str(exc), exc.rows)
    except (
        ValueError,
        KeyError,
        IndexError,
        TypeError,
        zipfile.BadZipFile,
        AssertionError,
        ArithmeticError,
        SyntaxError,
    ):
        PROGRESS.pop(pid or "", None)
        fail(
            422,
            "invalid_workbook",
            "Excel formatını, qrupları və enerji balansını yoxlayın",
        )
    if step:
        step("save", 0, 1)
    # A building still on its default name takes the name written in the workbook ("Obyektin adı").
    # A name someone typed is never overwritten.
    new_name = res.get("workbook_name")
    if new_name and not demo and b.get("name") in DEFAULT_NAMES and new_name != b["name"]:  # the demo renames nothing
        b = {**b, "name": new_name}
        with db() as c:
            row = c.execute("select config from buildings where id=?", (building_id,)).fetchone()
            cfg = {**json.loads(row[0]), "name": new_name}
            c.execute("update buildings set config=? where id=?", (json.dumps(cfg, ensure_ascii=False), building_id))
    meta.update(
        analysis_id=key,
        created_at=now(),
        **{k: res[k] for k in ("episode_count", "total_kwh", "excess_kwh")},
    )
    res["building"] = b
    with db() as c:
        inserted = c.execute(
            "insert or ignore into analyses values (?,?,?,?)",
            (
                key,
                building_id,
                json.dumps(meta),
                json.dumps(res, default=str, allow_nan=False, ensure_ascii=False),
            ),
        ).rowcount
        out = dict(
            **json.loads(c.execute("select meta from analyses where id=?", (key,)).fetchone()[0]),
            reused=not inserted,
        )
    if step:
        step("done", 1, 1)
    return out


@app.post("/api/analyses/upload")
def upload(
    u: User,
    hourly: UploadFile,
    building_id: str = Form(...),
    equipment: UploadFile | None = None,
    progress_id: str | None = Form(None),
):
    permit(u, building_id)
    with tempfile.TemporaryDirectory() as tmp:
        h, e = Path(tmp) / "h.xlsx", Path(tmp) / "e.xlsx"
        sha, eq_sha = save(hourly, h), save(equipment, e)
        return _run(u, building_id, h, e if equipment else None, sha, eq_sha, progress_id)


class SampleRun(BaseModel):
    building_id: str
    progress_id: str | None = None


@app.post("/api/analyses/sample")
def sample(p: SampleRun, u: User):
    """The organizers' 2025 file shipped with the app: try the product without a file of your own."""
    if not SAMPLE["hourly"].exists():
        fail(404, "no_sample", "Nümunə fayl bu quraşdırmada yoxdur")
    sha = hashlib.sha256(SAMPLE["hourly"].read_bytes()).hexdigest()
    eq = SAMPLE["equipment"] if SAMPLE["equipment"].exists() else None
    eq_sha = hashlib.sha256(eq.read_bytes()).hexdigest() if eq else None
    return _run(u, p.building_id, SAMPLE["hourly"], eq, sha, eq_sha, p.progress_id, demo=True)


def load(id: str, u: User):
    with db() as c:
        r = c.execute(
            "select bid,meta,result from analyses where id=?", (id,)
        ).fetchone()
        if not r:
            fail(404, "analysis_missing")
        permit(u, r[0])
        a = {**json.loads(r[1]), **json.loads(r[2])}
        for item in a["episodes"]:
            item.update(decision=None, decision_history=[])
        a["interventions"] = []
        for row in c.execute(
            "select body from interventions where aid=? order by rowid desc", (id,)
        ):
            a["interventions"].append(json.loads(row[0]))
        for ep, body in c.execute(
            "select ep,body from decisions where aid=? order by v", (id,)
        ):
            item = a["episodes"][ep - 1]
            item["decision"] = json.loads(body)
            item["decision_history"].append(item["decision"])
        return a


Analysis = Annotated[dict, Depends(load)]


@app.get(BASE + "/summary")
def summary(a: Analysis):
    # The hourly series is most of this response (8 760 rows): send it at display precision, so the first load
    # stays light on a phone network. The stored analysis keeps full precision for the engine and simulator.
    out = {k: v for k, v in a.items() if k not in ("cache", "episodes", "series")}
    out["series"] = [
        {**h, "actual": round(h["actual"], 2), "baseline": round(h["baseline"], 2), "temperature": round(h["temperature"], 1)}
        for h in a.get("series", [])
    ]
    return out


@app.get(BASE + "/episodes")
def episodes(a: Analysis):
    return dict(
        items=[
            {**{k: v for k, v in e.items() if k != "decision_history"}, "plain": plain(e)}
            for e in a["episodes"]
        ]
    )


def episode(a: Analysis, ep_id: int):
    if not 1 <= ep_id <= len(a["episodes"]):
        fail(404, "episode_missing")
    return a["episodes"][ep_id - 1]


@app.get(BASE + "/episodes/{ep_id}")
def detail(e: Annotated[dict, Depends(episode)]):
    start = time.monotonic()
    steps = {
        "schedule": "İş qrafikini yoxlayın.",
        "meter": "Alt sayğac göstəricilərini tutuşdurun.",
    }
    code, source = "schedule", "template"
    try:
        with httpx.Client(
            timeout=httpx.Timeout(4, connect=0.2), trust_env=False
        ) as client:
            result = client.post(
                "http://127.0.0.1:11434/api/generate",
                json=dict(
                    model=assistant.MODEL,
                    stream=False,
                    think=False,
                    prompt="Choose schedule or meter for the next check. " + e["cause"],
                    format={"type": "string", "enum": list(steps)},
                ),
            )
            choice = json.loads(result.json()["response"])
            if choice in steps:
                code, source = choice, "local_llm"
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        pass
    dmy = lambda iso: ".".join(reversed(str(iso)[:10].split("-")))  # noqa: E731 — 2025-06-23 → 23.06.2025
    kwh = f"{round(e['excess_kwh']):,}".replace(",", " ")
    text = f"{dmy(e['start_date'])} – {dmy(e['end_date'])}, {kwh} kVt·saat. Ehtimal: {e['cause']}. {e['evidence']}."
    # e360 findings carry a work order per cause class; the generic step stays as the last check
    actions = [a.strip().rstrip(".") + "." for a in e.get("action", "").split(";") if a.strip()]
    return dict(
        **e,
        plain=plain(e),
        explanation=dict(
            source=source,
            cause_code=e.get("cause_class", "estimated_excess"),
            step_codes=[code],
            steps_az=actions + [steps[code]],
            text_az=text,
            latency_ms=int((time.monotonic() - start) * 1000),
        ),
    )


@app.post(BASE + "/episodes/{ep_id}/decision")
def decide(id: str, ep_id: int, p: Decision, u: User, a: Analysis):
    episode(a, ep_id)
    if not (
        u["role"] == "engineer"
        or (u["role"] == "operator" and p.status == "needs_check")
    ):
        fail(403, "forbidden")
    with db() as c:
        c.execute("begin immediate")
        version = c.execute(
            "select coalesce(max(v),0) from decisions where aid=? and ep=?", (id, ep_id)
        ).fetchone()[0]
        if version != p.version:
            fail(409, "stale_version", "Bu sətrin qərarı başqası tərəfindən dəyişib: səhifəni yeniləyin (F5) və yenidən basın")
        body = dict(
            p.model_dump(),
            user_id=u["user_id"],
            timestamp=now(),
            version=version + 1,
            sha256=a["sha256"],
            model_version=MODEL,
        )
        c.execute(
            "insert into decisions values (?,?,?,?)",
            (id, ep_id, version + 1, json.dumps(body)),
        )
        return body


@app.post(BASE + "/episodes/{ep_id}/intervention")
def intervene(id: str, ep_id: int, p: Record, a: Analysis, u: User):
    if u["role"] != "engineer":
        fail(403, "forbidden")
    e = episode(a, ep_id)
    if p.notice.date() < date.fromisoformat(e["start_date"]):
        fail(422, "too_early", "Bildiriş tapıntıdan əvvəl ola bilməz")
    post = load(p.post_id, u) if p.post_id and p.post_id != id else a
    if post["building_id"] != a["building_id"]:
        fail(403, "building_forbidden")
    stats = measure(a, post, p)
    with db() as c:
        c.execute("begin immediate")
        last = c.execute(
            "select body from decisions where aid=? and ep=? order by v desc limit 1",
            (id, ep_id),
        ).fetchone()
        if not last or json.loads(last[0])["status"] != "approved":
            fail(409, "approval_required", "Əvvəl tapıntını təsdiqləyin")
        if p.decision_version != json.loads(last[0])["version"]:
            fail(409, "stale_decision", "Mühəndis qərarı dəyişib. Səhifəni yeniləyin")
        version = c.execute(
            "select coalesce(max(v),0) from interventions where aid=? and ep=?",
            (id, ep_id),
        ).fetchone()[0]
        if p.version != version:
            fail(409, "stale_version", "Qeyd yenilənib. Səhifəni yeniləyin")
        body = dict(
            p.model_dump(mode="json"),
            version=version + 1,
            ep_id=ep_id,
            decision_version=json.loads(last[0])["version"],
            user_id=u["user_id"],
            timestamp=now(),
            sha256=a["sha256"],
            post_sha256=post["sha256"],
            measurement=stats,
        )
        c.execute(
            "insert into interventions values (?,?,?,?)",
            (id, ep_id, version + 1, json.dumps(body)),
        )
    return body


@app.post(BASE + "/seasonal")
def seasonal(a: Analysis, p: Settings):
    try:
        return compute(a, p)
    except ValueError as exc:
        fail(422, "allocation", str(exc))


@app.post(BASE + "/simulate")
def run(p: Options, a: Analysis):
    if not a["cache"]:
        fail(422, "equipment_required")
    return simulate(a["cache"], p, a["building"]["tariff"])


class ChatContext(Params):
    intent: Literal["excess", "consumption", "largest", "action", "savings", "unknown"]
    topic: Literal["cooling", "heating", "ventilation", "lighting", "offday", "all"]
    month: int | None = Field(None, ge=1, le=12)


class Question(Params):
    question: str = Field(min_length=2, max_length=500)
    context: ChatContext | None = None


@app.post(BASE + "/ask")
def ask(p: Question, a: Analysis):
    scenario = (
        simulate(a["cache"], Options(building_count=1), a["building"]["tariff"])
        if a["cache"]
        else None
    )
    return assistant.answer(a, p.question, p.context, scenario)


@app.get(BASE + "/export")
def export(
    a: Analysis, format: Literal["csv", "xlsx"] = "xlsx", include_rejected: bool = False, approved_only: bool = False,
    final: bool = False,
):
    """The official table. approved_only: only findings an engineer approved (from Vasif's integrate/dec08-jury).
    final: the reviewed table (backend/review.py): engine rows not rejected, with people's edits, plus added rows."""
    rows = []
    if final:
        from .review import MAX_ROWS, final_rows

        fr = final_rows(a)
        if len(fr) > MAX_ROWS:
            fail(422, "too_many_rows", f"Cədvəldə {len(fr)} sətir var, ən çox {MAX_ROWS} olmalıdır")
        for r in fr:
            rows.append(d.er.TableRow(r["no"], date.fromisoformat(str(r["start_date"])), date.fromisoformat(str(r["end_date"])),
                                      r["part_of_day"], float(r["excess_kwh"]), r["cause"], r["evidence"]))
    for e in ([] if final else a["episodes"]):
        status = (e["decision"] or {}).get("status")
        if approved_only and status != "approved":
            continue
        if include_rejected or status != "rejected":
            rows.append(
                d.er.TableRow(
                    len(rows) + 1,
                    date.fromisoformat(e["start_date"]),
                    date.fromisoformat(e["end_date"]),
                    e["part_of_day"],
                    e["excess_kwh"],
                    e["cause"],
                    e["evidence"],
                )
            )
    if final and not rows:
        fail(422, "no_rows", "Cədvəldə sətir yoxdur")
    if approved_only and not rows:
        fail(422, "no_approved_rows", "Təsdiqlənmiş tapıntı yoxdur")
    try:
        if d.er.validate_table_rows(rows):
            fail(422, "invalid_rows", rows=d.er.validate_table_rows(rows))
        from exporter import export_rows

        data = export_rows(rows, format)
    except ValueError as exc:
        fail(422, "invalid_export", str(exc))
    mime = (
        "text/csv"
        if format == "csv"
        else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    return Response(
        data,
        media_type=mime,
        headers={"Content-Disposition": "attachment; filename=Energy360." + format},
    )


# Prediction features and the model arena; imported here because they use the helpers above.
from .forecast import router as forecast_router  # noqa: E402
from .arena import router as arena_router  # noqa: E402
from .portfolio import router as portfolio_router  # noqa: E402
from .report import router as report_router  # noqa: E402
from .telegram import router as telegram_router, start_polling  # noqa: E402
from .review import router as review_router  # noqa: E402
from .downloads import router as downloads_router  # noqa: E402

app.include_router(forecast_router)
app.include_router(arena_router)
app.include_router(portfolio_router)
app.include_router(report_router)
app.include_router(telegram_router)
app.include_router(review_router)
app.include_router(downloads_router)
app.router.on_startup.append(start_polling)  # Telegram bot: only when a token is configured


dist = ROOT / "frontend/dist"  # classic UI (vanilla JS), kept at /classic/
web = ROOT / "web/out"  # Next.js static export, the main UI at /


class Panel(StaticFiles):
    async def __call__(self, scope, receive, send):
        if not (Path(self.directory) / "index.html").is_file():
            response = JSONResponse(
                {"service": "Energy360", "api": "/openapi.json", "frontend": "pending"}
                if scope["path"] == "/"
                else {"detail": "Not Found"},
                status_code=200 if scope["path"] == "/" else 404,
            )
            return await response(scope, receive, send)
        return await super().__call__(scope, receive, send)


app.mount("/classic", Panel(directory=dist, html=True, check_dir=False))
app.mount("/", Panel(directory=web if (web / "index.html").is_file() else dist, html=True, check_dir=False))
