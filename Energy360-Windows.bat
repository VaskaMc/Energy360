@echo off
rem Energy360 for Windows: double-click this file.
rem First start: Python packages (2-5 min, internet) and, in a git clone with Node.js 20+, the web UI.
rem Later starts take seconds. The browser opens by itself; closing this window stops Energy360.
rem Needs 64-bit Python 3.11-3.14 (python.org). Steps: desktop\bootstrap.py; server: desktop\launcher.py.
rem Test/CI: set ENERGY360_NO_BROWSER=1, ENERGY360_NO_PAUSE=1, ENERGY360_PORT=8781.
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || goto :incomplete
if not exist "desktop\bootstrap.py" goto :incomplete
title Energy360
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "E360_PY="
rem the py launcher first (newest supported 64-bit Python), then python on PATH; stdin from nul so nothing can prompt
for %%V in (3.13 3.12 3.14 3.11) do if not defined E360_PY (
  py -%%V -c "import sys; sys.exit(sys.maxsize <= 2**32)" <nul >nul 2>&1 && set "E360_PY=py -%%V"
)
if not defined E360_PY (
  python -c "import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14) or sys.maxsize <= 2**32)" <nul >nul 2>&1 && set "E360_PY=python"
)
if not defined E360_PY goto :nopython
%E360_PY% desktop\bootstrap.py %*
set "E360_CODE=%errorlevel%"
if "%E360_CODE%"=="0" goto :end
echo.
if not defined ENERGY360_NO_PAUSE pause
popd
exit /b %E360_CODE%

:nopython
chcp 65001 >nul
type "desktop\windows\no-python.txt"
if not defined ENERGY360_NO_PAUSE (
  start "" "https://www.python.org/downloads/windows/"
  pause
)
popd
exit /b 9

:incomplete
echo Energy360: desktop\bootstrap.py not found next to this file.
echo Extract the whole ZIP first (right-click - Extract All), then double-click Energy360-Windows.bat there.
echo (Evvelce ZIP-i tam cixarin: sag klik - Extract All, sonra Energy360-Windows.bat faylini acin.)
if not defined ENERGY360_NO_PAUSE pause
exit /b 8

:end
popd
exit /b 0
