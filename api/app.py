"""Energy360 Sentinel — local web server.

Runs fully on the operator's machine: the uploaded Excel never leaves it. Serves the
built React app from web/dist and a small JSON API.

    python -m uvicorn api.app:app --port 8360      (from the repository root)
"""
from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "engine"))

from fastapi import FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from sentinel import analyst, export, ingest, pipeline  # noqa: E402

DATA = ROOT / "data"
SAMPLE = DATA / "Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx"
SAMPLE_EQ = DATA / "Avadanliqlar_Uzre_Illik_Istehlak_2025_v2.xlsx"
OUT = ROOT / "out" / "runs"

app = FastAPI(title="Energy360 Sentinel", version="1.0")
RUNS: dict[str, dict] = {}


def _store(res: dict) -> dict:
    run_id = uuid.uuid4().hex[:8]
    df, expected = res.pop("_state")
    res = pipeline._jsonable(res)
    res["run_id"] = run_id
    RUNS[run_id] = {"result": res, "ctx": analyst.RunContext(res, df, expected)}
    d = OUT / run_id
    stem = Path(res["source"]).stem
    export.to_excel(res, d / f"{stem}_tapintilar.xlsx")
    export.to_csv(res, d / f"{stem}_tapintilar.csv")
    res["files"] = {"xlsx": f"/api/runs/{run_id}/export.xlsx", "csv": f"/api/runs/{run_id}/export.csv"}
    return res


def _run(path: Path, eq_path: Path | None, tariff: float, source: str) -> dict:
    try:
        ds = ingest.load(path)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    ds.source = source
    eq = ingest.load_equipment(eq_path) if eq_path else None
    return _store(pipeline.run_dataset(ds, eq, tariff, keep_state=True))


@app.get("/api/health")
def health():
    return {"ok": True, "llm": analyst.llm_available(), "model": analyst.MODEL, "runs": len(RUNS)}


@app.post("/api/analyze")
async def analyze(file: UploadFile = File(...), equipment: UploadFile | None = File(None),
                  tariff: float = Form(pipeline.DEFAULT_TARIFF)):
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / Path(file.filename or "data.xlsx").name
        p.write_bytes(await file.read())
        eq = None
        if equipment is not None and equipment.filename:
            eq = Path(td) / ("eq_" + Path(equipment.filename).name)
            eq.write_bytes(await equipment.read())
        elif SAMPLE_EQ.exists():
            eq = SAMPLE_EQ  # same building: the equipment split ships with the product
        return _run(p, eq, tariff, file.filename or p.name)


@app.post("/api/sample")
def sample(tariff: float = pipeline.DEFAULT_TARIFF):
    if not SAMPLE.exists():
        raise HTTPException(404, "Nümunə fayl yoxdur")
    return _run(SAMPLE, SAMPLE_EQ if SAMPLE_EQ.exists() else None, tariff, SAMPLE.name)


def _get(run_id: str) -> dict:
    if run_id not in RUNS:
        raise HTTPException(404, "Təhlil tapılmadı — faylı yenidən yükləyin")
    return RUNS[run_id]


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    return _get(run_id)["result"]


@app.get("/api/runs/{run_id}/export.{fmt}")
def get_export(run_id: str, fmt: str):
    res = _get(run_id)["result"]
    stem = Path(res["source"]).stem
    p = OUT / run_id / f"{stem}_tapintilar.{fmt}"
    if fmt not in ("xlsx", "csv") or not p.exists():
        raise HTTPException(404)
    return FileResponse(p, filename=p.name)


class AskBody(BaseModel):
    messages: list[dict]


@app.post("/api/runs/{run_id}/ask")
def ask(run_id: str, body: AskBody):
    msgs = [{"role": m["role"], "content": str(m["content"])} for m in body.messages if m.get("role") in ("user", "assistant")]
    if not msgs or msgs[-1]["role"] != "user":
        raise HTTPException(400, "Son mesaj istifadəçidən olmalıdır")
    return analyst.ask(_get(run_id)["ctx"], msgs)


@app.post("/api/runs/{run_id}/report")
def report(run_id: str):
    return analyst.report(_get(run_id)["ctx"])


DIST = ROOT / "web" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")
else:
    @app.get("/")
    def root():
        return JSONResponse({"message": "web/dist yoxdur — `cd web && npm run build`"})
