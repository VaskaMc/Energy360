@echo off
REM Energy360 Sentinel - Windows one-click start (first run installs dependencies)
cd /d %~dp0
if not exist .venv (
  py -3 -m venv .venv
  .venv\Scripts\pip install -r requirements.txt
)
if not exist web\dist (
  pushd web && call npm install && call npm run build && popd
)
start "" http://127.0.0.1:8360
.venv\Scripts\python -m uvicorn api.app:app --host 127.0.0.1 --port 8360
