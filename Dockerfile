# syntax=docker/dockerfile:1
# Energy360: one image for the web app (FastAPI API + static Next.js UI) and the offline batch CLI.
#
#   docker build -t energy360 .
#   docker run -d -p 8000:8000 -v energy360-data:/data --name energy360 energy360       # http://localhost:8000
#   docker run --rm -v "$PWD/in:/in:ro" -v "$PWD/out:/out" energy360 python -m backend.batch /in --out /out
#   (on Linux add --user "$(id -u):$(id -g)" to the batch run so it can write to ./out)

# ---- 1. web UI: Next.js static export -> /web/out --------------------------------------------------------------
FROM node:22-slim AS web
WORKDIR /web
ENV NEXT_TELEMETRY_DISABLED=1
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
# next/font fetches League Spartan here and bundles it, so the running image needs no network
RUN npm run build

# ---- 2. runtime: Python API + engine, serves web/out at "/" ----------------------------------------------------
FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY requirements.txt ./
# test suites inside the wheels are dead weight at runtime (~100 MB)
RUN pip install -r requirements.txt \
 && find /usr/local/lib/python3.14/site-packages -depth -type d -name tests -exec rm -rf {} +

# the app: root modules (detector_v2, eval_rubric, exporter, scenario...), API, engine + its models, classic UI
COPY *.py ./
COPY e360/ e360/
COPY backend/ backend/
COPY frontend/ frontend/
# the PDF report draws the logo from here
COPY brand/logo/svg/ brand/logo/svg/
COPY --from=web /web/out web/out

# classic UI at /classic. It reads the live API; demo_snapshot.js is only its offline fallback, and build.py's
# own fallback needs findings_v2.csv, which is not in git, so an empty snapshot is written first and kept.
# Then bytecode for a quick start, and the same import check the deploy receiver runs before switching versions.
RUN mkdir -p frontend/dist \
 && echo "window.ENERGY360_DEMO = null;  // container build: no offline demo snapshot" > frontend/dist/demo_snapshot.js \
 && python frontend/build.py \
 && python -m compileall -q /app \
 && ENERGY_DB=/tmp/import-check.sqlite python -c "import backend.main, backend.batch" \
 && rm -f /tmp/import-check.sqlite \
 && useradd --uid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin energy360 \
 && mkdir -p /data && chown energy360 /data

ENV PYTHONDONTWRITEBYTECODE=1 \
    ENERGY_DB=/data/energy360.sqlite
USER energy360
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/me', timeout=4)"]
# one worker on purpose: upload progress is kept in-process (backend/main.py PROGRESS)
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
