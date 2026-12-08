"""Energy360 on a laptop: one local server on 127.0.0.1, opened in the browser.

Two ways in:
  * the double-click launchers (Energy360-Windows.bat, Energy360-macOS.command, energy360-linux.sh) run
    desktop/bootstrap.py, which prepares .venv and then runs this file inside it. Messages go to that console
    window; closing it (or Ctrl+C) stops the server.
  * the standalone app (PyInstaller, desktop/energy360.spec) starts here and shows a small window with the address,
    "open in browser" and "stop" buttons; closing the window (or Cmd+Q / Quit in the Dock) stops the server.

The database is ENERGY_DB if set, else energy360.sqlite in the user's data folder: Windows %LOCALAPPDATA%\\Energy360,
macOS ~/Library/Application Support/Energy360, Linux ~/.local/share/Energy360 (ENERGY360_DATA_DIR moves the folder).
The log (energy360.log) is next to it. One uvicorn worker on purpose: upload progress is in-process (backend/main.py).

    python desktop/launcher.py [--port 8765] [--no-browser] [--headless] [--console | --gui]

  --port N      first port to try (ENERGY360_PORT; default 8765). If an Energy360 already answers there, it is opened
                in the browser and nothing new starts; if something else holds the port, the next free one is used.
  --no-browser  do not open the browser (ENERGY360_NO_BROWSER=1)
  --headless    no window, no browser, never reuse a running copy (CI, servers)
  ENERGY360_REQUIRE_GUI=1  fail instead of falling back to the console when the window cannot be shown (CI)
  ENERGY360_LANG=en        English messages
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import signal
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP = "Energy360"
FROZEN = bool(getattr(sys, "frozen", False))
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
WIN, MAC = sys.platform == "win32", sys.platform == "darwin"
EN = os.environ.get("ENERGY360_LANG", "").lower().startswith("en")
DEFAULT_PORT, PORT_TRIES = 8765, 30
# Xəzər palette (web/app/globals.css, dark theme)
BG, PANEL, LINE, INK, INK3, BUTA, MERCAN = "#08141a", "#0e1e26", "#24363d", "#e6f0f2", "#9aa6aa", "#7cc7d9", "#ff6f59"

MSG = {
    "starting": ("Energy360 başladılır…", "Starting Energy360…"),
    "loading": ("Analiz mühərriki yüklənir (adətən 5–30 saniyə)…", "Loading the analysis engine (usually 5–30 s)…"),
    "ready": ("Energy360 hazırdır: {url}", "Energy360 is ready: {url}"),
    "ready_short": ("Energy360 hazırdır", "Energy360 is ready"),
    "browser": ("Brauzer açılır. Açılmasa, bu ünvanı brauzerə yazın: {url}",
                "Opening the browser. If it does not open, type this address in your browser: {url}"),
    "stop_console": ("Dayandırmaq üçün bu pəncərəni bağlayın və ya Ctrl+C basın.", "To stop, close this window or press Ctrl+C."),
    "already": ("Energy360 artıq işləyir: {url}", "Energy360 is already running: {url}"),
    "already_open": ("Energy360 artıq işləyir: {url} (brauzerdə açılır).", "Energy360 is already running: {url} (opening it)."),
    "port_moved": ("{port} portu başqa proqram tərəfindən tutulub, {new} portu istifadə olunur.",
                   "Port {port} is used by another program, using port {new}."),
    "no_port": ("{a}–{b} portlarının hamısı məşğuldur. Başqa proqramları bağlayın və ya ENERGY360_PORT ilə başqa port seçin.",
                "Ports {a}–{b} are all in use. Close other programs or choose another port with ENERGY360_PORT."),
    "failed": ("Energy360 başlamadı: {err}", "Energy360 did not start: {err}"),
    "timeout": ("Server {s} saniyə ərzində cavab vermədi.", "The server did not answer within {s} seconds."),
    "log": ("Ətraflı jurnal: {path}", "Details in the log: {path}"),
    "data": ("Məlumatlar: {path}", "Data: {path}"),
    "stopping": ("Energy360 dayandırılır…", "Stopping Energy360…"),
    "stopped": ("Energy360 dayandı.", "Energy360 stopped."),
    "open": ("Brauzerdə aç", "Open in browser"),
    "quit": ("Dayandır və çıx", "Stop and quit"),
    "note": ("Bu pəncərəni bağlasanız Energy360 dayanır.", "Closing this window stops Energy360."),
    "no_web": ("Veb interfeys tapılmadı: {path}", "Web UI not found: {path}"),
}


def t(key: str, **kw) -> str:
    return MSG[key][EN].format(**kw)


def data_dir() -> Path:
    if os.environ.get("ENERGY360_DATA_DIR"):
        return Path(os.environ["ENERGY360_DATA_DIR"]).expanduser()
    home = Path.home()
    if WIN:
        base = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    elif MAC:
        base = home / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / APP


log = logging.getLogger("energy360.launcher")
LOG_FILE: Path | None = None


def setup_logging(folder: Path, console: bool) -> None:
    global LOG_FILE
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        LOG_FILE = folder / "energy360.log"
        fh = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=1, encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        LOG_FILE = None
    if console and sys.stderr:  # errors (tracebacks of failed requests) also on the console; the rest only in the file
        sh = logging.StreamHandler(sys.stderr)
        sh.setLevel(logging.WARNING)
        sh.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        root.addHandler(sh)
    sys.excepthook = lambda *exc: log.critical("uncaught", exc_info=exc)
    threading.excepthook = lambda a: log.critical("uncaught in %s", a.thread.name if a.thread else "?",
                                                  exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def say(text: str) -> None:
    log.info(text)
    if sys.stdout:
        try:
            print(text, flush=True)
        except (OSError, ValueError):
            pass


# ---- ports ------------------------------------------------------------------------------------------------------
_NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 127.0.0.1 must never go via a proxy


def get(url: str, timeout: float = 2.0, headers: dict | None = None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers or {})
    with _NOPROXY.open(req, timeout=timeout) as r:
        return r.status, r.read()


def listening(port: int) -> bool:
    """Something accepts connections on 127.0.0.1:port (also catches listeners on 0.0.0.0). A short timeout because
    Windows takes ~2 s to refuse a connection to a closed loopback port."""
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def is_energy360(port: int) -> bool:
    if not listening(port):
        return False
    try:
        status, body = get(f"http://127.0.0.1:{port}/api/me", 1.5, {"X-User-Id": "u_engineer"})
        return status == 200 and "demo_profiles" in json.loads(body.decode("utf-8"))
    except Exception:
        return False


def bind_free(start: int) -> tuple[socket.socket, int] | None:
    """The first port from `start` that nobody answers on and we can bind; the socket stays bound for uvicorn."""
    for port in range(start, min(start + PORT_TRIES, 65536)):
        if listening(port):  # e.g. a listener on 0.0.0.0, which a 127.0.0.1 bind may not notice
            continue
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if WIN:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", port))
            return s, port
        except OSError:
            s.close()
    return None


# ---- server -----------------------------------------------------------------------------------------------------
class Runner:
    """Imports the app, serves it on a pre-bound socket and reports progress to whoever shows it."""

    def __init__(self, sock: socket.socket, port: int, on_status=None):
        self.sock, self.port = sock, port
        self.url = f"http://127.0.0.1:{port}/"
        self.server = None
        self.error: str | None = None
        self._reported = False  # the failure was already shown
        self.ready = threading.Event()
        self.done = threading.Event()
        self.on_status = on_status or (lambda key, **kw: None)

    def run(self) -> None:
        """Blocks until the server stops (call from the main thread in console mode, from a thread in the window)."""
        try:
            self.on_status("loading")
            t0 = time.time()
            import uvicorn
            from backend.main import app  # reads ENERGY_DB and creates the tables

            log.info("app imported in %.1f s (root %s)", time.time() - t0, ROOT)
            if not (ROOT / "web" / "out" / "index.html").is_file():
                log.warning(t("no_web", path=ROOT / "web" / "out"))
            config = uvicorn.Config(app, host="127.0.0.1", port=self.port, workers=1, log_config=None,
                                    log_level="info", access_log=False, timeout_graceful_shutdown=3)
            self.server = uvicorn.Server(config)
            threading.Thread(target=self._watch, name="ready-check", daemon=True).start()
            self.server.run(sockets=[self.sock])
            if not self.ready.is_set() and not self.error and not self.server.should_exit:
                self.error = "server stopped during startup (port or app startup error)"
        except KeyboardInterrupt:  # Ctrl+C while the engine was still loading
            log.info("interrupted")
        except BaseException as exc:  # noqa: BLE001 - shown to the user, full traceback in the log
            log.exception("server failed")
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.done.set()
            if self.error and not self._reported:
                self.on_status("failed", err=self.error)

    def _watch(self, limit: float = 120) -> None:
        t0 = time.time()
        while time.time() - t0 < limit and not self.done.is_set():
            if self.server and self.server.started:
                try:
                    if get(self.url, 3)[0] == 200:
                        self.ready.set()
                        log.info("ready at %s after %.1f s", self.url, time.time() - t0)
                        self.on_status("ready", url=self.url)
                        return
                except Exception:
                    pass
            time.sleep(0.2)
        if not self.done.is_set():
            self.error, self._reported = t("timeout", s=int(limit)), True
            self.on_status("failed", err=self.error)

    def stop(self, wait: float = 8) -> None:
        if self.server:
            self.server.should_exit = True
        self.done.wait(wait)


def open_browser(url: str) -> None:
    try:
        if not webbrowser.open(url, new=2):
            log.warning("no browser to open %s", url)
    except Exception:
        log.exception("browser")


# ---- console mode (launchers, --headless) -----------------------------------------------------------------------
def run_console(runner: Runner, browser: bool) -> int:
    def status(key, **kw):
        if key == "loading":
            say(t("loading"))
        elif key == "ready":
            say("")
            say("  " + t("ready", url=kw["url"]))
            if browser:
                say("  " + t("browser", url=kw["url"]))
                open_browser(kw["url"])
            say("  " + t("stop_console"))
            say("")
        elif key == "failed":
            say(t("failed", err=kw["err"]))
            if LOG_FILE:
                say(t("log", path=LOG_FILE))
            if runner.server:  # e.g. the readiness timeout: do not keep a half-started server
                runner.server.should_exit = True

    def on_signal(signum, frame):
        # uvicorn takes over SIGINT/SIGTERM while it serves and re-raises the signal after a graceful stop; this
        # handler then sees should_exit already set and lets the process end with 0 instead of dying by the signal.
        if runner.server is None:
            raise KeyboardInterrupt
        runner.server.should_exit = True

    runner.on_status = status
    for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):  # SIGHUP: the terminal window was closed
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), on_signal)
    runner.run()
    if runner.error:
        return 1
    say(t("stopped"))
    return 0


# ---- window mode (standalone app) -------------------------------------------------------------------------------
class NoWindow(Exception):
    """Tk is missing or there is no display: the caller falls back to the console."""


def run_window(runner: Runner, browser: bool, folder: Path) -> int:
    try:
        import tkinter as tk
        from tkinter import font as tkfont

        if WIN:
            try:
                import ctypes

                ctypes.windll.shcore.SetProcessDpiAwareness(1)
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Energy360.Desktop")
            except Exception:
                pass
        root = tk.Tk()
    except Exception as exc:
        raise NoWindow(exc) from exc
    root.withdraw()
    root.title(APP)
    root.configure(bg=BG)
    root.resizable(False, False)
    base = tkfont.nametofont("TkDefaultFont").actual("family")
    f_big, f_mid, f_small = (base, 15), (base, 12), (base, 10)
    keep = []  # PhotoImages must stay referenced
    try:
        icon = tk.PhotoImage(file=str(ROOT / "brand/app-icon/energy360-app-icon-192.png"))
        root.iconphoto(True, icon)
        keep.append(icon)
    except Exception:
        pass
    pad = dict(padx=28)
    try:  # the "dark" cut: light letters for a dark background
        logo = tk.PhotoImage(file=str(ROOT / "brand/logo/png/energy360-logo-small-dark-400w.png"))
        keep.append(logo)
        tk.Label(root, image=logo, bg=BG, bd=0).pack(anchor="w", pady=(26, 20), **pad)
    except Exception:
        tk.Label(root, text="ENERGY360", fg=INK, bg=BG, font=(base, 24)).pack(anchor="w", pady=(26, 20), **pad)
    status = tk.Label(root, text=t("starting"), fg=INK, bg=BG, font=f_big, anchor="w", justify="left", wraplength=430)
    status.pack(anchor="w", fill="x", **pad)
    link = tk.Label(root, text=" ", fg=BUTA, bg=BG, font=f_mid + ("underline",), anchor="w", justify="left",
                    wraplength=430)
    link.pack(anchor="w", fill="x", pady=(6, 18), **pad)
    row = tk.Frame(root, bg=BG)
    row.pack(anchor="w", **pad)

    def button(text, command, primary=False):
        fg, bg, hover = (BG, BUTA, INK) if primary else (INK, PANEL, LINE)
        b = tk.Label(row, text=text, fg=fg, bg=bg, font=f_mid, padx=16, pady=8, cursor="hand2")
        b.bind("<Button-1>", lambda e: command())
        b.bind("<Enter>", lambda e: b.configure(bg=hover))
        b.bind("<Leave>", lambda e: b.configure(bg=bg))
        return b

    def open_now(*_):
        if runner.ready.is_set():
            open_browser(runner.url)

    quitting: list[float] = []  # time the stop was asked for

    def quit_app(*_):
        if not quitting:
            quitting.append(time.time())
            status.configure(text=t("stopping"), fg=INK)
            if runner.server:
                runner.server.should_exit = True

    b_open = button(t("open"), open_now, primary=True)
    b_quit = button(t("quit"), quit_app)
    b_quit.pack(side="left")
    tk.Label(root, text=t("note") + "\n" + t("data", path=folder), fg=INK3, bg=BG, font=f_small, justify="left",
             anchor="w", wraplength=440).pack(anchor="w", fill="x", pady=(22, 24), **pad)

    events: list[tuple[str, dict]] = []  # filled by the server threads, drained here on the Tk thread

    def poll():
        while events:
            key, kw = events.pop(0)
            if key == "loading" and not quitting:
                status.configure(text=t("loading"))
            elif key == "ready" and not quitting:
                status.configure(text=t("ready_short"), fg=INK)
                link.configure(text=kw["url"], cursor="hand2")
                link.bind("<Button-1>", open_now)
                b_open.pack(side="left", padx=(0, 10), before=b_quit)
                if browser:
                    open_browser(kw["url"])
            elif key == "failed" and not quitting:
                status.configure(text=t("failed", err=kw["err"]), fg=MERCAN)
                link.configure(text=t("log", path=LOG_FILE) if LOG_FILE else "", fg=INK3)
        if quitting and runner.server is not None:  # also covers a stop asked while the engine was still loading
            runner.server.should_exit = True
        if runner.done.is_set() and (quitting or not runner.error):
            root.destroy()  # stopped from the window, Cmd+Q / Dock, a signal, or on its own
            return
        if quitting and time.time() - quitting[0] > 10:
            log.warning("server did not stop within 10 s; leaving anyway")
            root.destroy()
            return
        root.after(150, poll)

    runner.on_status = lambda key, **kw: events.append((key, kw))
    root.protocol("WM_DELETE_WINDOW", quit_app)
    if MAC:
        root.createcommand("::tk::mac::Quit", quit_app)
        root.createcommand("::tk::mac::ReopenApplication", lambda *_: (root.deiconify(), root.lift()))
    for name in ("SIGTERM", "SIGINT"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: quit_app())
    root.update_idletasks()
    w, h = max(root.winfo_reqwidth(), 480), root.winfo_reqheight()
    root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    root.deiconify()
    root.lift()
    root.attributes("-topmost", True)
    root.after(600, lambda: root.attributes("-topmost", False))
    threading.Thread(target=runner.run, name="server", daemon=True).start()
    root.after(150, poll)
    root.mainloop()
    log.info("window closed")
    if quitting or not runner.error:
        say(t("stopped"))
        return 0
    return 1


# ---- entry ------------------------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="energy360", description="Energy360 local server + browser")
    p.add_argument("--port", type=int, default=int(os.environ.get("ENERGY360_PORT") or DEFAULT_PORT))
    p.add_argument("--no-browser", action="store_true", default=os.environ.get("ENERGY360_NO_BROWSER", "") not in ("", "0"))
    p.add_argument("--headless", action="store_true")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--console", dest="gui", action="store_false", default=None)
    mode.add_argument("--gui", dest="gui", action="store_true")
    args, _unknown = p.parse_known_args(argv)  # macOS may add -psn_... when started from Finder
    gui = (FROZEN if args.gui is None else args.gui) and not args.headless
    browser = not (args.no_browser or args.headless)

    for stream in (sys.stdout, sys.stderr):  # a redirected console on Windows is cp1252: keep ə, ş, ğ printable
        if stream and hasattr(stream, "reconfigure") and (stream.encoding or "").lower() not in ("utf-8", "utf8"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    folder = data_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        folder = Path.cwd()
    setup_logging(folder, console=not gui)
    os.environ.setdefault("ENERGY_DB", str(folder / "energy360.sqlite"))
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    log.info("start %s frozen=%s gui=%s root=%s db=%s python=%s utf8=%s", APP, FROZEN, gui, ROOT,
             os.environ["ENERGY_DB"], sys.version.split()[0], sys.flags.utf8_mode)

    if not args.headless and is_energy360(args.port):
        url = f"http://127.0.0.1:{args.port}/"
        say(t("already_open" if browser else "already", url=url))
        if browser:
            open_browser(url)
        return 0
    found = bind_free(args.port)
    if not found:
        say(t("no_port", a=args.port, b=args.port + PORT_TRIES - 1))
        return 2
    sock, port = found
    if port != args.port:
        say(t("port_moved", port=args.port, new=port))
    if not gui:
        say(t("starting"))
        say(t("data", path=folder))
    runner = Runner(sock, port)
    if gui:
        try:
            return run_window(runner, browser, folder)
        except NoWindow as exc:  # Tk missing or no display: carry on in the console unless a test requires the window
            log.warning("window unavailable: %s", exc)
            if os.environ.get("ENERGY360_REQUIRE_GUI"):
                say(f"window unavailable: {exc}")
                return 3
    return run_console(runner, browser)


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    sys.exit(main())
