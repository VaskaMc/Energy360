#!/bin/bash
# Energy360 for macOS: double-click in Finder (it opens in Terminal).
# First start: Python packages (2-5 min, internet) and, in a git clone with Node.js 20+, the web UI.
# Later starts take seconds. The browser opens by itself; closing the Terminal window (or Ctrl+C) stops Energy360.
# Needs Python 3.11-3.14 (python.org or Homebrew). Steps: desktop/bootstrap.py; server: desktop/launcher.py.
# Test/CI: ENERGY360_NO_BROWSER=1 ENERGY360_NO_PAUSE=1 ENERGY360_PORT=8781 ./Energy360-macOS.command
cd "$(dirname "$0")" || exit 1
[ -t 1 ] && printf '\033]0;Energy360\007'
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

pause() { [ -t 0 ] && [ -z "$ENERGY360_NO_PAUSE" ] && read -r -p "$1"; }
ok() { "$1" -c 'import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))' >/dev/null 2>&1; }

if [ ! -f desktop/bootstrap.py ]; then
  echo "Energy360: desktop/bootstrap.py tapılmadı. ZIP-i tam açın və bu faylı o qovluqdan işə salın."
  pause "Bağlamaq üçün Enter basın… "; exit 8
fi
PY=""
for v in 3.13 3.12 3.14 3.11; do
  for c in "/Library/Frameworks/Python.framework/Versions/$v/bin/python$v" "/opt/homebrew/bin/python$v" \
           "/usr/local/bin/python$v" "$(command -v "python$v" 2>/dev/null)"; do
    if [ -n "$c" ] && [ -x "$c" ] && ok "$c"; then PY="$c"; break 2; fi
  done
done
# plain python3 last; /usr/bin/python3 without the developer tools only opens an install dialog, so skip it then
if [ -z "$PY" ] && command -v python3 >/dev/null 2>&1; then
  c="$(command -v python3)"
  if { [ "$c" != /usr/bin/python3 ] || xcode-select -p >/dev/null 2>&1; } && ok "$c"; then PY="$c"; fi
fi
if [ -z "$PY" ]; then
  cat <<'MSG'

  Energy360 üçün Python 3.11–3.14 lazımdır, amma bu Mac-da tapılmadı.

  1. Brauzerdə açılan səhifədən Python 3.13 yükləyin (macOS 64-bit universal2 installer):
     https://www.python.org/downloads/macos/
  2. Quraşdırın və Energy360-macOS.command faylını yenidən açın.

  Python quraşdırmaq istəmirsinizsə, hazır proqramı yükləyin (Apple silicon, macOS 14+):
     https://github.com/VaskaMc/Energy360/releases/latest  ->  Energy360-macOS-arm64.zip

  (English: Python 3.11-3.14 was not found. Install it from python.org, or download Energy360-macOS-arm64.zip.)

MSG
  [ -z "$ENERGY360_NO_PAUSE" ] && open "https://www.python.org/downloads/macos/" 2>/dev/null
  pause "Bağlamaq üçün Enter basın… "; exit 9
fi
"$PY" desktop/bootstrap.py "$@"
code=$?
if [ "$code" -ne 0 ]; then echo; pause "Bağlamaq üçün Enter basın… "; fi
exit "$code"
