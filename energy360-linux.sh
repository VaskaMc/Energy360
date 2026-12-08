#!/usr/bin/env bash
# Energy360 for Linux: ./energy360-linux.sh (or double-click → "Run" in the file manager; it reopens in a terminal).
# First start: Python packages (2-5 min, internet) and, in a git clone with Node.js 20+, the web UI.
# Later starts take seconds. The browser opens by itself; Ctrl+C or closing the terminal stops Energy360.
# Needs Python 3.11-3.14 with venv (Debian/Ubuntu: sudo apt install python3-venv).
# Test/CI: ENERGY360_NO_BROWSER=1 ENERGY360_NO_PAUSE=1 ENERGY360_PORT=8781 ./energy360-linux.sh
cd "$(dirname "$(readlink -f "$0" 2>/dev/null || echo "$0")")" || exit 1
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8

# started from a file manager (no terminal): reopen in one so the messages are visible and closing it stops the server
if [ ! -t 1 ] && [ -z "$ENERGY360_IN_TERMINAL" ] && [ -z "$CI" ] && { [ -n "$DISPLAY" ] || [ -n "$WAYLAND_DISPLAY" ]; }; then
  export ENERGY360_IN_TERMINAL=1
  self="$PWD/$(basename "$0")"
  for term in x-terminal-emulator gnome-terminal konsole xfce4-terminal xterm; do
    command -v "$term" >/dev/null 2>&1 || continue
    case "$term" in
      gnome-terminal) exec gnome-terminal -- "$self" "$@" ;;
      xfce4-terminal) exec xfce4-terminal -x "$self" "$@" ;;
      *) exec "$term" -e "$self" "$@" ;;
    esac
  done
fi

pause() { [ -t 0 ] && [ -z "$ENERGY360_NO_PAUSE" ] && read -r -p "$1"; }
ok() { "$1" -c 'import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14))' >/dev/null 2>&1; }

if [ ! -f desktop/bootstrap.py ]; then
  echo "Energy360: desktop/bootstrap.py tapılmadı. Arxivi tam açın və bu faylı o qovluqdan işə salın."
  pause "Bağlamaq üçün Enter basın… "; exit 8
fi
PY=""
for c in python3.13 python3.12 python3.14 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && ok "$c"; then PY="$(command -v "$c")"; break; fi
done
if [ -z "$PY" ]; then
  cat <<'MSG'

  Energy360 üçün Python 3.11–3.14 lazımdır, amma tapılmadı.
    Ubuntu/Debian: sudo apt install python3 python3-venv
    Fedora:        sudo dnf install python3
  Sonra ./energy360-linux.sh faylını yenidən işə salın. Docker ilə: docker compose up -d --build (README).

  (English: Python 3.11-3.14 was not found; install it with your package manager, or use Docker.)

MSG
  pause "Bağlamaq üçün Enter basın… "; exit 9
fi
"$PY" desktop/bootstrap.py "$@"
code=$?
if [ "$code" -ne 0 ]; then echo; pause "Bağlamaq üçün Enter basın… "; fi
exit "$code"
