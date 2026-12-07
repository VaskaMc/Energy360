"""Bring-your-own-model arena: score user baselines (ONNX, HTTPS endpoint, CSV) against the built-in one on the
same clean hours, and re-run detection with any of them as the baseline.

User models predict the expected (normal) hourly consumption from the features in ``SCHEMA``.
ONNX models get a float32 matrix [n_hours, 7] with the numeric features in ``NUMERIC`` order:
    hour, dow, month, is_workday, regime_code, temperature, occupancy
where regime_code is 0 = İş saatı, 1 = Qeyri-iş saatı, 2 = Qeyri-iş günü. The first output, flattened, must
have n_hours values. Nothing uploaded is ever unpickled or executed outside onnxruntime.
"""

from __future__ import annotations

import csv
import hashlib
import io
import ipaddress
import json
import socket
import uuid
from typing import Literal
from urllib.parse import urlparse

import httpx
import numpy as np
import pandas as pd
from fastapi import APIRouter, Form, Response, UploadFile

from .forecast import OFF_DAY, OFF_HOUR, WORK_HOUR, finding_mask, frame, scores
# import backend.main first (uvicorn does); it includes this router after defining these names
from .main import BASE, MODEL, User, db, fail, now, permit

router = APIRouter()

REGIME_CODE = {WORK_HOUR: 0, OFF_HOUR: 1, OFF_DAY: 2}
NUMERIC = ["hour", "dow", "month", "is_workday", "regime_code", "temperature", "occupancy"]
SCHEMA = [
    dict(name="timestamp", type="string", description="Saatın başlanğıcı, ISO 8601, yerli vaxt (+04:00)"),
    dict(name="hour", type="int", description="Günün saatı 0–23"),
    dict(name="dow", type="int", description="Həftənin günü, 0 = bazar ertəsi … 6 = bazar"),
    dict(name="month", type="int", description="Ay 1–12"),
    dict(name="is_workday", type="int", description="1 = iş günü, 0 = qeyri-iş günü (bayram, həftəsonu)"),
    dict(name="regime", type="string", description="İş saatı | Qeyri-iş saatı | Qeyri-iş günü (ONNX-də regime_code 0/1/2)"),
    dict(name="temperature", type="float", description="Xarici hava temperaturu, °C"),
    dict(name="occupancy", type="float", description="Binadakı insan sayı"),
]
MAX_MODELS = 20
MAX_FILE = 16_000_000
MAX_RESPONSE = 5_000_000
BATCH = 1000
ENDPOINT_TIMEOUT = 10
# test hooks: check_predict.py swaps these to exercise the endpoint path without the network
ENDPOINT_TRANSPORT: httpx.BaseTransport | None = None
RESOLVE = socket.getaddrinfo

with db() as con:
    con.execute(
        "CREATE TABLE IF NOT EXISTS user_models(id TEXT PRIMARY KEY, aid TEXT, name TEXT, kind TEXT,"
        " created_at TEXT, source TEXT, scores TEXT, preds TEXT)"
    )


# ---------------------------------------------------------------- loading


def raw(id: str, u: dict) -> tuple[str, dict, dict]:
    with db() as c:
        r = c.execute("select bid,meta,result from analyses where id=?", (id,)).fetchone()
    if not r:
        fail(404, "analysis_missing")
    permit(u, r[0])
    return r[0], json.loads(r[1]), json.loads(r[2])


def root_of(id: str, u: dict):
    """Models belong to the analysis that was uploaded; a re-run analysis shares its source's leaderboard."""
    bid, meta, res = raw(id, u)
    src = meta.get("source_analysis_id")
    if src and src != id:
        return (src, *raw(src, u), meta)
    return (id, bid, meta, res, meta)


def features(res: dict) -> pd.DataFrame:
    f = frame(res)
    return pd.DataFrame(
        dict(
            timestamp=f["timestamp"],
            hour=f["h"].astype(int),
            dow=f["dow"].astype(int),
            month=f["month"].astype(int),
            is_workday=f["work"].astype(int),
            regime=f["regime"],
            regime_code=f["regime"].map(REGIME_CODE).fillna(1).astype(int),
            temperature=f["temp"].astype(float),
            occupancy=f["occ"].astype(float),
        )
    )


def clean_hours(res: dict) -> np.ndarray:
    return ~finding_mask(frame(res), res["episodes"])


def evaluate(res: dict, pred: np.ndarray) -> dict:
    y = np.array([s["actual"] for s in res["series"]], float)
    m = clean_hours(res)
    return scores(y[m], np.asarray(pred, float)[m])


def check_pred(pred, n: int) -> np.ndarray:
    try:
        p = np.asarray(pred, dtype=float).reshape(-1)
    except (TypeError, ValueError):
        fail(400, "model_output", "Model ədədi çıxış qaytarmalıdır")
    if len(p) != n:
        fail(400, "model_output", f"Model {n} saat üçün {n} dəyər qaytarmalıdır, {len(p)} qaytardı")
    if not np.isfinite(p).all():
        fail(400, "model_output", "Model çıxışında NaN və ya sonsuz dəyər var")
    if (p < -1e-6).any() or (p > 1e7).any():
        fail(400, "model_output", "Model çıxışı mənfi və ya qeyri-real böyükdür")
    return np.maximum(p, 0)


# ---------------------------------------------------------------- model kinds


def run_onnx(data: bytes, X: pd.DataFrame) -> np.ndarray:
    try:
        import onnxruntime as ort
    except ImportError:
        fail(400, "onnx_unavailable", "Bu serverdə onnxruntime quraşdırılmayıb; CSV və ya endpoint istifadə edin")
    try:
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        sess = ort.InferenceSession(data, so, providers=["CPUExecutionProvider"])
        inp = sess.get_inputs()[0]
        out = sess.run(None, {inp.name: X[NUMERIC].to_numpy(np.float32)})[0]
    except Exception as exc:  # onnxruntime raises its own exception types for bad graphs / shapes
        fail(400, "onnx_invalid", f"ONNX modeli işləmədi: {str(exc)[:300]}")
    return np.asarray(out, float).reshape(-1)


def safe_url(url: str) -> str:
    p = urlparse(url)
    if p.scheme != "https" or not p.hostname:
        fail(400, "endpoint_url", "Yalnız https:// ünvanları qəbul olunur")
    try:
        infos = RESOLVE(p.hostname, p.port or 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        fail(400, "endpoint_url", "Host tapılmadı")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            fail(400, "endpoint_url", "Daxili, loopback və ya xüsusi IP ünvanlarına sorğu qadağandır")
    return url


def run_endpoint(url: str, X: pd.DataFrame) -> np.ndarray:
    safe_url(url)
    cols = [s["name"] for s in SCHEMA]
    rows = X[cols].to_dict("records")
    out: list[float] = []
    try:
        with httpx.Client(timeout=ENDPOINT_TIMEOUT, follow_redirects=False, trust_env=False,
                          transport=ENDPOINT_TRANSPORT) as c:
            for i in range(0, len(rows), BATCH):
                batch = rows[i : i + BATCH]
                with c.stream("POST", url, json={"features": batch}) as r:
                    if r.status_code != 200:
                        fail(400, "endpoint_status", f"Endpoint {r.status_code} qaytardı")
                    body = b""
                    for chunk in r.iter_bytes():
                        body += chunk
                        if len(body) > MAX_RESPONSE:
                            fail(400, "endpoint_size", "Endpoint cavabı 5 MB-dan böyükdür")
                vals = json.loads(body)["expected_kwh"]
                if not isinstance(vals, list) or len(vals) != len(batch):
                    fail(400, "model_output", "Hər paket üçün expected_kwh siyahısı eyni uzunluqda olmalıdır")
                out.extend(vals)
    except httpx.HTTPError as exc:
        fail(400, "endpoint_error", f"Endpoint əlçatan deyil: {type(exc).__name__}")
    except (ValueError, KeyError, TypeError):
        fail(400, "model_output", 'Cavab {"expected_kwh": [...]} formatında JSON olmalıdır')
    return np.asarray(out, float)


def read_csv(data: bytes, X: pd.DataFrame) -> np.ndarray:
    try:
        text = data.decode("utf-8-sig")
        df = pd.read_csv(io.StringIO(text), usecols=["timestamp", "expected_kwh"])
        got = pd.to_datetime(df["timestamp"].astype(str).str[:19], errors="raise")
        want = pd.to_datetime(X["timestamp"].str[:19])
        df["expected_kwh"] = pd.to_numeric(df["expected_kwh"], errors="coerce")
    except (UnicodeDecodeError, ValueError, KeyError, pd.errors.ParserError):
        fail(400, "csv_invalid", "CSV-də timestamp və expected_kwh sütunları olmalıdır")
    s = pd.Series(df["expected_kwh"].to_numpy(), index=got)
    if s.index.duplicated().any():
        fail(400, "csv_invalid", "Təkrarlanan timestamp var")
    aligned = s.reindex(want)
    if aligned.isna().any():
        missing = want[aligned.isna().to_numpy()]
        fail(400, "csv_invalid", f"{len(missing)} saat üçün expected_kwh yoxdur (ilk: {missing.iloc[0]})")
    return aligned.to_numpy(float)


# ---------------------------------------------------------------- re-run detection with a model baseline


def detect_with(res: dict, pred: np.ndarray, config) -> dict:
    """Same steps and result shape as analysis.analyze() after its baseline, with `pred` as the baseline and
    sigma = robust spread of this model's residuals per (regime, hour) on clean hours."""
    from e360 import run as e_run

    from .simulation import prepare

    f = frame(res)
    df = pd.DataFrame(
        dict(ts=f["ts"], kwh=f["actual"].astype(float), temp=f["temp"].astype(float), occ=f["occ"].astype(float),
             work=f["work"].astype(bool), meter_observed=f.get("meter_observed", True))
    )
    df["h"] = df["ts"].dt.hour
    df["dow"] = df["ts"].dt.dayofweek
    df["doy"] = df["ts"].dt.dayofyear
    df["date"] = df["ts"].dt.normalize()
    df["part"] = f["part"]
    y = df["kwh"].to_numpy(float)
    temp, occ = df["temp"].to_numpy(float), df["occ"].to_numpy(float)
    regime = e_run.regimes(df)
    hours = df["h"].to_numpy()
    off = regime == e_run.REGIME_OFF_DAY
    clean = clean_hours(res)
    resid = y - pred
    sigma = np.zeros(len(y))
    for _, idx in pd.DataFrame({"r": regime, "h": hours}).groupby(["r", "h"]).indices.items():
        c = idx[clean[idx]] if clean[idx].sum() >= 10 else idx
        x = resid[c]
        sigma[idx] = 1.4826 * np.median(np.abs(x - np.median(x)))
    totals = {e["name"]: e["kwh"] for e in res.get("equipment") or []}
    eq = [dict(group=k, kwh=v, share=v / max(sum(totals.values()), 1)) for k, v in totals.items()] or None
    found = e_run.findings(df, pred, sigma, eq, None)

    series = [
        dict(timestamp=s["timestamp"], meter_observed=bool(s.get("meter_observed", True)), actual=float(y[i]),
             baseline=float(pred[i]), temperature=float(temp[i]), occupancy=float(occ[i]), regime=str(regime[i]))
        for i, s in enumerate(res["series"])
    ]
    episodes = []
    age, excess = np.zeros_like(y), np.zeros_like(y)
    chronic_kwh = 0.0

    def add(fd, active, annual=False):
        ref = active[np.argmax((y - pred)[active])]
        mask = (hours == hours[ref]) & ((~off) if annual else (regime == regime[ref]))
        mask[active] = False
        peers = np.flatnonzero(mask)
        distance = abs(temp[peers] - temp[ref]) / 5 + abs(occ[peers] - occ[ref]) / 50
        nearest = peers[np.argsort(distance, kind="stable")[:30]]
        monthly = {}
        for idx in active:
            key = series[idx]["timestamp"][:7]
            monthly[key] = monthly.get(key, 0.0) + float(excess[idx])
        episodes.append(dict(
            row_no=len(episodes) + 1, ep_id=len(episodes) + 1,
            start_date=fd.start.date().isoformat(), end_date=fd.end.date().isoformat(),
            part_of_day=fd.part, excess_kwh=round(fd.kwh, 2), cause=fd.cause, evidence=fd.evidence,
            cause_class=fd.cls, equipment_hint=fd.equipment, action=fd.action, confidence=fd.confidence,
            signal_z=round(float(fd.z), 1), kind=fd.kind, monthly_kwh=monthly, reference_hour=series[ref],
            peer_hours=[series[i] for i in nearest], peer_count=len(nearest),
            comparison_method="İş günlərinin eyni gecə saatı" if annual else "Eyni saat və rejim, yaxın temperatur və doluluq",
        ))

    for fd in found[:25]:
        idx = np.sort(fd.hours)
        order = np.argsort(fd.hours)
        excess[idx] = np.asarray(fd.excess_by_hour)[order]
        age[idx] = idx - idx[0]
        if fd.kind == "nonwork_uplift":
            chronic_kwh += fd.kwh
        add(fd, idx, annual=fd.kind == "nonwork_uplift")

    issues = list(res.get("issues") or [])
    cache = None
    if totals:
        try:
            times = [t.to_pydatetime() for t in df["ts"]]
            cache = prepare(config, totals, times, y, temp, occ, regime, excess, age, chronic_kwh)
        except (ValueError, KeyError) as exc:
            issues.append(f"Simulyator söndürüldü: {exc}")
    return dict(
        total_kwh=float(y.sum()),
        excess_kwh=round(sum(e["excess_kwh"] for e in episodes), 2),
        episode_count=len(episodes),
        equipment=res.get("equipment") or [],
        series=series,
        episodes=episodes,
        cache=cache,
        issues=issues,
    )


# ---------------------------------------------------------------- routes


def editor(u):
    if u["role"] not in ("engineer", "analyst"):
        fail(403, "forbidden")


@router.get("/api/models/schema")
def schema():
    return dict(
        features=SCHEMA,
        output=dict(name="expected_kwh", type="float", description="Həmin saat üçün normal (israfsız) gözlənilən istehlak, kVt·saat"),
        onnx=dict(
            input="float32 [n_hours, 7]",
            columns=NUMERIC,
            regime_code={v: k for k, v in REGIME_CODE.items()},
            output="birinci çıxış, n_hours dəyər (forma [n] və ya [n,1])",
        ),
        endpoint=dict(
            request='POST https://… JSON {"features": [{timestamp, hour, dow, month, is_workday, regime, temperature, occupancy}, …]} (≤ 1000 sətir/paket)',
            response='{"expected_kwh": [ … eyni uzunluq … ]}',
            limits=f"yalnız https, ictimai IP, {ENDPOINT_TIMEOUT} s/paket, cavab ≤ 5 MB",
        ),
        csv=dict(columns=["timestamp", "expected_kwh"], note="hər təhlil saatı üçün bir sətir; şablon: GET /api/analyses/{id}/models/template.csv"),
        scoring=(
            "ASHRAE Guideline 14: CV(RMSE) və NMBE (%), MAE, R²; tapıntılardan kənar təmiz saatlarda faktiki sayğaca qarşı. "
            "Daxili baza xətti aydan kənar (out-of-fold) hesablanır; yüklənən model faktiki il üzərində öyrədilibsə, bal "
            "nümunədaxili olur və israfı da öyrənə bilər: daha aşağı CV(RMSE) həmişə daha yaxşı aşkarlama demək deyil."
        ),
    )


@router.get(BASE + "/models/template.csv")
def template(id: str, u: User):
    _, _, _, res, _ = root_of(id, u)
    X = features(res)
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = [s["name"] for s in SCHEMA]
    w.writerow(cols + ["expected_kwh"])
    for row in X[cols].itertuples(index=False):
        w.writerow(list(row) + [""])
    return Response(buf.getvalue().encode("utf-8"), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=energy360_template.csv"})


@router.get(BASE + "/models")
def leaderboard(id: str, u: User):
    root, _, root_meta, res, meta = root_of(id, u)
    active = meta.get("source_model_id") or "builtin"
    base = np.array([s["baseline"] for s in res["series"]], float)
    items = [dict(model_id="builtin", name="Energy360 baza xətti (V2 OOF)", kind="builtin", **evaluate(res, base),
                  active=active == "builtin", created_at=root_meta.get("created_at"))]
    with db() as c:
        for mid, name, kind, created, sc in c.execute(
            "select id,name,kind,created_at,scores from user_models where aid=? order by rowid", (root,)
        ):
            items.append(dict(model_id=mid, name=name, kind=kind, **json.loads(sc), active=active == mid,
                              created_at=created))
    items.sort(key=lambda m: m["cv_rmse"])
    return items


@router.post(BASE + "/models")
def add_model(
    id: str,
    u: User,
    kind: Literal["onnx", "endpoint", "csv"] = Form(...),
    name: str = Form(..., min_length=1, max_length=80),
    file: UploadFile | None = None,
    url: str | None = Form(None, max_length=2000),
):
    editor(u)
    root, _, _, res, _ = root_of(id, u)
    with db() as c:
        if c.execute("select count(*) from user_models where aid=?", (root,)).fetchone()[0] >= MAX_MODELS:
            fail(400, "too_many_models", f"Bir təhlil üçün ən çox {MAX_MODELS} model")
    X = features(res)
    if kind == "endpoint":
        if not url:
            fail(400, "url_required", "Endpoint üçün url lazımdır")
        pred, source = run_endpoint(url, X), url
    else:
        if file is None:
            fail(400, "file_required", "Fayl lazımdır")
        data = file.file.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            fail(413, "file_size")
        source = f"{file.filename} sha256={hashlib.sha256(data).hexdigest()[:16]}"
        pred = run_onnx(data, X) if kind == "onnx" else read_csv(data, X)
    pred = check_pred(pred, len(X))
    sc = evaluate(res, pred)
    mid = "m_" + uuid.uuid4().hex[:12]
    created = now()
    with db() as c:
        c.execute(
            "insert into user_models values (?,?,?,?,?,?,?,?)",
            (mid, root, name.strip(), kind, created, source, json.dumps(sc),
             json.dumps([round(float(v), 4) for v in pred])),
        )
    return dict(model_id=mid, name=name.strip(), kind=kind, **sc, active=False, created_at=created)


@router.post(BASE + "/models/{model_id}/activate")
def activate(id: str, model_id: str, u: User):
    editor(u)
    root, bid, meta, res, _ = root_of(id, u)
    if model_id == "builtin":
        return dict(analysis_id=root)
    with db() as c:
        r = c.execute("select name,preds from user_models where id=? and aid=?", (model_id, root)).fetchone()
    if not r:
        fail(404, "model_missing")
    name, preds = r[0], np.array(json.loads(r[1]), float)
    key = hashlib.sha256(f"{root}|{model_id}|{MODEL}".encode()).hexdigest()
    with db() as c:
        if c.execute("select 1 from analyses where id=?", (key,)).fetchone():
            return dict(analysis_id=key, reused=True)
    from .main import Building

    b = res["building"]
    out = detect_with(res, preds, Building(**{k: b[k] for k in Building.model_fields if k in b}))
    out["building"] = b
    new_meta = dict(
        building_id=bid, sha256=meta["sha256"], equipment_sha256=meta.get("equipment_sha256"),
        model_version=f"{MODEL}+user:{model_id}", analysis_id=key, created_at=now(),
        episode_count=out["episode_count"], total_kwh=out["total_kwh"], excess_kwh=out["excess_kwh"],
        source_analysis_id=root, source_model_id=model_id, source_model_name=name,
    )
    with db() as c:
        c.execute(
            "insert or ignore into analyses values (?,?,?,?)",
            (key, bid, json.dumps(new_meta), json.dumps(out, default=str, allow_nan=False, ensure_ascii=False)),
        )
    return dict(analysis_id=key, reused=False)
