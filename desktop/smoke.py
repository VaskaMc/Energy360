"""HTTP smoke test of a running or freshly launched Energy360: home page, classic UI, the organisers' sample, PDF report.

    python desktop/smoke.py --url http://127.0.0.1:8000                                   # something already running
    python desktop/smoke.py --url http://127.0.0.1:8781 --launch ./energy360-linux.sh     # start it, test, stop it
    python desktop/smoke.py --url http://127.0.0.1:8790 --occupy --quit --launch dist/Energy360/Energy360.exe

  --launch CMD...  start this (with ENERGY360_PORT=<url port>, ENERGY360_NO_BROWSER=1, ENERGY360_NO_PAUSE=1) and
                   stop its whole process tree at the end; must be the last option
  --occupy         hold the port with a dummy listener first: the app must move to the next free port
  --second-run     after the checks, start the same command again: it must notice the running copy and exit 0
  --quit           stop it the way a user does (Windows: close its window; elsewhere SIGTERM) and require that it ends
  --wait S         seconds to wait for the first answer (first start installs packages: default 900)
  --screenshot F   Windows: PNG of the app window after the checks

Standard library only; exit code 0 when every check passed.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

WIN = sys.platform == "win32"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
USER = {"X-User-Id": "u_engineer"}


def http(method, url, body=None, headers=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    h = {**(headers or {}), **({"Content-Type": "application/json"} if data else {})}
    req = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with OPENER.open(req, timeout=timeout) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


def is_energy360(base):
    with socket.socket() as probe:  # Windows needs ~2 s to refuse a closed loopback port: skip those quickly
        probe.settimeout(0.5)
        if probe.connect_ex(("127.0.0.1", int(base.rsplit(":", 1)[1]))) != 0:
            return False
    try:
        s, _, b = http("GET", base + "/api/me", headers=USER, timeout=2)
        return s == 200 and "demo_profiles" in json.loads(b)
    except Exception:
        return False


class Failed(Exception):
    pass


def check(cond, what):
    if not cond:
        raise Failed(what)
    print(f"  ok  {what}", flush=True)


def smoke(base, episodes, excess):
    t0 = time.time()
    s, ctype, body = http("GET", base + "/")
    check(s == 200 and "text/html" in ctype and b"<html" in body.lower(), f"GET / -> {s} {ctype} ({len(body)} bytes)")
    html = body.decode("utf-8", "replace")
    i = html.find("/_next/static/")
    if i >= 0:
        asset = html[i: html.find('"', i)]
        s, _, b = http("GET", base + asset)
        check(s == 200 and len(b) > 100, f"GET {asset[:60]} -> {s} ({len(b)} bytes)")
    s, ctype, body = http("GET", base + "/classic/")
    check(s == 200 and "text/html" in ctype, f"GET /classic/ -> {s}")
    s, _, body = http("POST", base + "/api/analyses/sample", {"building_id": "b_a"}, USER, timeout=600)
    check(s == 200, f"POST /api/analyses/sample -> {s} {body[:300]!r}")
    a = json.loads(body)
    check(a.get("episode_count") == episodes, f"episode_count {a.get('episode_count')} == {episodes}")
    # the baseline is trained on the machine: CPU and thread count move the sum by up to ~0.5 % (Mac/server 90 402.36,
    # GitHub Windows 90 409.8, Linux 90 860.3); the rows themselves are the same, so 1 % is the bar
    got = float(a.get("excess_kwh", -1))
    check(abs(got - excess) <= max(0.01, 0.01 * excess), f"excess_kwh {got} within 1 % of {excess}")
    s, ctype, pdf = http("GET", f"{base}/api/analyses/{a['analysis_id']}/report.pdf", headers=USER, timeout=300)
    check(s == 200 and "pdf" in ctype and pdf[:5] == b"%PDF-" and len(pdf) > 20000,
          f"GET report.pdf -> {s} {ctype} ({len(pdf)} bytes)")
    print(f"  all checks passed in {time.time() - t0:.1f} s", flush=True)


# ---- process handling -------------------------------------------------------------------------------------------
def command(cmd):
    if WIN and cmd[0].lower().endswith((".bat", ".cmd")):  # what a double-click does: cmd /c "<file>"
        return ["cmd.exe", "/d", "/c", *cmd]
    return list(cmd)


def start(cmd, env, log):
    kw = dict(stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, env=env)
    if WIN:
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    print("$ " + subprocess.list2cmdline(command(cmd)), flush=True)
    return subprocess.Popen(command(cmd), **kw)


def kill_tree(p):
    if p.poll() is not None:
        return
    if WIN:
        subprocess.call(["taskkill", "/F", "/T", "/PID", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        p.wait(15)
    except subprocess.TimeoutExpired:
        pass


def group_alive(pgid):
    if WIN:
        return False
    try:
        os.killpg(pgid, 0)
        return True
    except OSError:
        return False


def windows_of(pid):
    """Visible top-level windows (handles) of pid and its child processes. Windows only."""
    import ctypes
    from ctypes import wintypes

    pids, out = {pid}, ""
    try:  # child processes via CIM (wmic is gone on new Windows)
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId)\" }"],
                             capture_output=True, text=True, timeout=60).stdout
    except Exception:
        pass
    pairs = [tuple(map(int, line.split())) for line in out.splitlines() if len(line.split()) == 2]
    for _ in range(4):
        pids |= {c for c, parent in pairs if parent in pids}
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value in pids and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found


def close_windows_of(pid):
    """Post WM_CLOSE to the app's windows, as clicking the window's X does. Returns how many."""
    import ctypes

    found = windows_of(pid)
    for hwnd in found:
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    return len(found)


def screenshot_of(pid, path):
    """PNG of the app's window (Windows only): what a user sees after the start."""
    import ctypes
    from ctypes import wintypes

    for hwnd in windows_of(pid):
        r = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        if w < 50 or h < 50:
            continue
        ps = (f"Add-Type -AssemblyName System.Drawing; $b = New-Object System.Drawing.Bitmap {w}, {h}; "
              f"$g = [System.Drawing.Graphics]::FromImage($b); $g.CopyFromScreen({r.left}, {r.top}, 0, 0, $b.Size); "
              f"$b.Save('{path}', [System.Drawing.Imaging.ImageFormat]::Png)")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=60)
        return Path(path).exists()
    return False


def occupy(port):
    """A listener that is not Energy360: accepts and closes every connection."""
    s = socket.socket()
    if not WIN:  # earlier test connections may still be in TIME_WAIT
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    s.listen(16)

    def loop():
        while True:
            try:
                c, _ = s.accept()
                c.close()
            except OSError:
                return

    threading.Thread(target=loop, daemon=True).start()
    return s


def tail(path, n=60):
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except OSError:
        return ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://127.0.0.1:8781")
    ap.add_argument("--episodes", type=int, default=8)
    ap.add_argument("--excess", type=float, default=90402.36)
    ap.add_argument("--wait", type=float, default=900)
    ap.add_argument("--occupy", action="store_true")
    ap.add_argument("--second-run", action="store_true")
    ap.add_argument("--quit", action="store_true")
    ap.add_argument("--log", default="")
    ap.add_argument("--screenshot", default="", help="Windows: save a PNG of the app window after the checks")
    ap.add_argument("--launch", nargs=argparse.REMAINDER, default=[])
    a = ap.parse_args()
    base = a.url.rstrip("/")
    port = int(base.rsplit(":", 1)[1])
    proc, holder, ok = None, None, False
    log_path = Path(a.log or f"smoke-{port}.log").resolve()
    env = {**os.environ, "ENERGY360_PORT": str(port), "ENERGY360_NO_BROWSER": "1", "ENERGY360_NO_PAUSE": "1",
           "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    try:
        if a.occupy:
            holder = occupy(port)
            print(f"holding port {port} with a dummy listener", flush=True)
        candidates = [f"http://127.0.0.1:{p}" for p in (range(port + 1, port + 4) if a.occupy else [port])]
        if a.launch:
            other = [c for c in candidates if is_energy360(c)]  # someone else's copy: not the one under test
            if other and not a.occupy:
                raise Failed(f"{other[0]} already serves an Energy360 before the launch; pick another --url port")
            candidates = [c for c in candidates if c not in other]
            log = open(log_path, "wb")
            proc = start(a.launch, env, log)
        t0 = time.time()
        found = None
        app_log = Path(os.environ["ENERGY360_DATA_DIR"]) / "energy360.log" if os.environ.get("ENERGY360_DATA_DIR") else None
        while time.time() - t0 < a.wait and not found:
            found = next((c for c in candidates if is_energy360(c)), None)
            if not found:
                if proc and proc.poll() is not None:
                    raise Failed(f"the launched process ended with {proc.returncode} before answering")
                if app_log and any(m in tail(app_log, 400) for m in ("server failed", "window unavailable")):
                    raise Failed(f"the app reported a startup error:\n{tail(app_log, 40)}")  # the window stays open
                time.sleep(2)
        if not found:
            raise Failed(f"no answer within {a.wait:.0f} s")
        print(f"Energy360 answers at {found} after {time.time() - t0:.0f} s", flush=True)
        if a.occupy:
            check(found != base, f"busy port {port} skipped, moved to {found.rsplit(':', 1)[1]}")
        smoke(found, a.episodes, a.excess)
        if a.second_run and a.launch:
            t1 = time.time()
            r = subprocess.run(command(a.launch), env={**env, "ENERGY360_PORT": found.rsplit(":", 1)[1]},
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
            out = (r.stdout + r.stderr).decode("utf-8", "replace")
            print(out[-1500:], flush=True)
            check(r.returncode == 0 and is_energy360(found),
                  f"second start noticed the running copy and exited {r.returncode} in {time.time() - t1:.0f} s")
        if a.screenshot and proc and WIN:
            time.sleep(1)
            print(f"  screenshot {a.screenshot}: {screenshot_of(proc.pid, str(Path(a.screenshot).resolve()))}", flush=True)
        if a.quit and proc:
            t1 = time.time()
            if WIN:
                n = close_windows_of(proc.pid)
                check(n > 0, f"sent WM_CLOSE to {n} window(s)")
            else:
                os.killpg(proc.pid, signal.SIGTERM)
            try:
                code = proc.wait(30)
            except subprocess.TimeoutExpired:
                code = None
            while time.time() - t1 < 30 and (group_alive(proc.pid) or is_energy360(found)):
                time.sleep(0.5)  # a shell wrapper may end before the server it started
            check(code is not None and not group_alive(proc.pid) and not is_energy360(found),
                  f"stopped cleanly: exit {code}, processes gone and port closed after {time.time() - t1:.1f} s")
        ok = True
    except Failed as e:
        print(f"  FAIL {e}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"  FAIL {type(e).__name__}: {e}", flush=True)
    finally:
        if proc:
            kill_tree(proc)
            print(f"---- launched process output (tail of {log_path}) ----\n{tail(log_path)}\n----", flush=True)
        if holder:
            holder.close()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
