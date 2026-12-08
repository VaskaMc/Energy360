"""First run of the double-click launchers: .venv, Python packages and the web UI, then desktop/launcher.py.

    Energy360-Windows.bat | Energy360-macOS.command | energy360-linux.sh  ->  <python 3.11-3.14> desktop/bootstrap.py

Standard library only (it runs on the computer's own Python). Each step is skipped when already done, so later starts
take seconds:
  1. .venv (python -m venv); recreated if its interpreter no longer runs or is not Python 3.11-3.14 64-bit
  2. pip install -r requirements.txt, only when requirements.txt changed (hash in .venv/energy360-requirements.sha256)
  3. web/out (Next.js static export): npm ci && npm run build when Node.js 20+ is installed and web/ changed since the
     launcher last built it; without Node a missing web/out stops with a pointer to the ready-made app
  4. frontend/dist (classic UI at /classic/) with frontend/build.py when missing
  5. desktop/launcher.py inside .venv: free port from 8765, server on 127.0.0.1, browser
Options after the script name go to desktop/launcher.py (--port, --no-browser, --headless).
ENERGY360_SKIP_WEB_BUILD=1 never runs npm (uses web/out as it is).
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIN = sys.platform == "win32"
VENV = ROOT / ".venv"
VPY = VENV / ("Scripts/python.exe" if WIN else "bin/python")
WEB, OUT = ROOT / "web", ROOT / "web" / "out"
RELEASES = "https://github.com/VaskaMc/Energy360/releases/latest"
EN = os.environ.get("ENERGY360_LANG", "").lower().startswith("en")


def say(az: str, en: str = "") -> None:
    print(en if EN and en else az, flush=True)


def fail(az: str, en: str = "") -> None:
    print("", flush=True)
    say("XƏTA: " + az, ("ERROR: " + en) if en else "")
    sys.exit(1)


def run(cmd: list, **kw) -> int:
    return subprocess.call([str(c) for c in cmd], **kw)


def sha(*parts: bytes) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p)
    return h.hexdigest()


def check_python() -> None:
    v = sys.version_info
    if not ((3, 11) <= v[:2] <= (3, 14)) or sys.maxsize <= 2**32:
        fail(f"Python 3.11–3.14 (64-bit) lazımdır, bu isə {v.major}.{v.minor} ({sys.executable}).",
             f"Python 3.11-3.14 (64-bit) is needed, this is {v.major}.{v.minor} ({sys.executable}).")


def venv_ok() -> bool:
    """The .venv interpreter still runs and is a supported 64-bit Python."""
    probe = "import sys; sys.exit(not (3, 11) <= sys.version_info[:2] <= (3, 14) or sys.maxsize <= 2**32)"
    try:
        return subprocess.run([str(VPY), "-c", probe], capture_output=True, timeout=120).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def ensure_venv() -> None:
    if VPY.exists() and venv_ok():
        return
    if VENV.exists():
        say("Mövcud .venv işləmir və ya Python versiyası uyğun deyil; yenidən yaradılır…",
            "The existing .venv does not run or has an unsupported Python; recreating it…")
        shutil.rmtree(VENV, ignore_errors=True)
    say(f"[1/3] Python mühiti yaradılır (.venv, Python {sys.version.split()[0]})…",
        f"[1/3] Creating the Python environment (.venv, Python {sys.version.split()[0]})…")
    if run([sys.executable, "-m", "venv", VENV]) or not VPY.exists():
        hint = ""
        if sys.platform.startswith("linux"):
            hint = f" Ubuntu/Debian: sudo apt install python3-venv (və ya python{sys.version_info[0]}.{sys.version_info[1]}-venv)."
        fail("Python mühiti (.venv) yaradılmadı. Qovluğun yazıla bilən yerdə olduğunu yoxlayın (məs. Sənədlər)." + hint,
             "Could not create the Python environment (.venv). Make sure the folder is writable (e.g. Documents)." + hint)


def ensure_packages() -> None:
    req = ROOT / "requirements.txt"
    stamp = VENV / "energy360-requirements.sha256"
    cfg = VENV / "pyvenv.cfg"  # names the Python the venv runs on
    want = sha(req.read_bytes(), cfg.read_bytes() if cfg.exists() else b"")
    if stamp.exists() and stamp.read_text().strip() == want:
        return
    say("[2/3] Python kitabxanaları yüklənir (ilk dəfə internet lazımdır, 2–5 dəqiqə)…",
        "[2/3] Installing Python packages (internet needed the first time, 2-5 minutes)…")
    if run([VPY, "-m", "pip", "install", "--disable-pip-version-check", "-r", req], cwd=ROOT):
        fail("Kitabxanalar yüklənmədi. İnternet bağlantısını yoxlayın (şirkət şəbəkəsində proksi üçün HTTPS_PROXY təyin "
             "edin) və launcher-i yenidən açın.",
             "Package installation failed. Check the internet connection (behind a company proxy set HTTPS_PROXY) "
             "and start the launcher again.")
    stamp.write_text(want + "\n")


def web_hash() -> str:
    """Hash of web/ sources (no node_modules, .next, out): a changed value after git pull means rebuild."""
    skip_dirs = {"node_modules", ".next", "out"}
    h = hashlib.sha256()
    for path in sorted(WEB.rglob("*")):
        rel = path.relative_to(WEB)
        if rel.parts[0] in skip_dirs or not path.is_file() or rel.name in ("next-env.d.ts", "tsconfig.tsbuildinfo"):
            continue
        h.update(rel.as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return h.hexdigest()


def node_major() -> int:
    node = shutil.which("node")
    if not node:
        return 0
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
        return int(out.lstrip("v").split(".")[0])
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def ensure_web() -> None:
    index, stamp = OUT / "index.html", OUT / ".energy360-source.sha256"
    have = index.is_file()
    if have and (not (WEB / "package.json").is_file() or not stamp.exists() or os.environ.get("ENERGY360_SKIP_WEB_BUILD")):
        return  # a release copy, or built by hand (README): used as it is
    current = web_hash() if (WEB / "package.json").is_file() else ""
    if have and stamp.read_text().strip() == current:
        return
    npm = shutil.which("npm")
    major = node_major()
    if not npm or major < 20 or os.environ.get("ENERGY360_SKIP_WEB_BUILD"):
        if have:
            say("Qeyd: veb interfeys mənbəyi dəyişib, amma Node.js 20+ yoxdur; köhnə qurulmuş versiya istifadə olunur.",
                "Note: the web UI sources changed but Node.js 20+ is missing; using the previously built UI.")
            return
        fail("Veb interfeys (web/out) bu qovluqda yoxdur və onu qurmaq üçün Node.js 20+ tapılmadı.\n"
             f"  Ən asan yol: hazır proqramı yükləyin (Python və Node lazım deyil): {RELEASES}\n"
             "    Windows: Energy360-Windows-x64.zip · macOS: Energy360-macOS-arm64.zip\n"
             "  Və ya Node.js 22 LTS quraşdırın (https://nodejs.org) və launcher-i yenidən açın.",
             "The web UI (web/out) is not in this folder and Node.js 20+ was not found to build it.\n"
             f"  Easiest: download the ready app (no Python or Node needed): {RELEASES}\n"
             "    Windows: Energy360-Windows-x64.zip · macOS: Energy360-macOS-arm64.zip\n"
             "  Or install Node.js 22 LTS (https://nodejs.org) and start the launcher again.")
    say("[3/3] Veb interfeys qurulur (Node.js, internet lazımdır, 1–3 dəqiqə)…",
        "[3/3] Building the web UI (Node.js, internet needed, 1-3 minutes)…")
    env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1"}
    lock = WEB / "package-lock.json"
    lock_stamp = WEB / "node_modules" / ".energy360-lock.sha256"
    lock_hash = sha(lock.read_bytes()) if lock.exists() else ""
    if not lock_stamp.exists() or lock_stamp.read_text().strip() != lock_hash:
        if run([npm, "ci", "--no-audit", "--no-fund"], cwd=WEB, env=env):
            fail("npm ci alınmadı (internet bağlantısını yoxlayın).", "npm ci failed (check the internet connection).")
        lock_stamp.write_text(lock_hash + "\n")
    if run([npm, "run", "build"], cwd=WEB, env=env) or not index.is_file():
        if have:
            say("Qeyd: yeni veb interfeys qurulmadı; əvvəlki versiya istifadə olunur.",
                "Note: the new web UI did not build; using the previous one.")
            return
        fail("Veb interfeys qurulmadı (npm run build). Yuxarıdakı xəta mətnini komandaya göndərin.",
             "The web UI did not build (npm run build). Send the error above to the team.")
    stamp.write_text(current + "\n")


def ensure_classic() -> None:
    if (ROOT / "frontend" / "dist" / "index.html").is_file() or not (ROOT / "frontend" / "build.py").is_file():
        return
    if run([VPY, ROOT / "frontend" / "build.py"], cwd=ROOT, stdout=subprocess.DEVNULL):
        say("Qeyd: köhnə interfeys (/classic/) qurulmadı; əsas interfeysə təsir etmir.",
            "Note: the classic UI (/classic/) was not built; the main UI is not affected.")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # keep ə, ş, ğ printable when the console is redirected
        if hasattr(stream, "reconfigure") and (stream.encoding or "").lower() not in ("utf-8", "utf8"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    os.chdir(ROOT)
    check_python()
    ensure_venv()
    ensure_packages()
    ensure_web()
    ensure_classic()
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    cmd = [str(VPY), str(ROOT / "desktop" / "launcher.py"), "--console", *sys.argv[1:]]
    if not WIN:
        os.execve(cmd[0], cmd, env)  # the launcher takes over this process: signals and the exit code go straight to it
    import signal

    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C reaches the launcher too; it stops the server and exits
    return subprocess.call(cmd, env=env)


if __name__ == "__main__":
    sys.exit(main())
