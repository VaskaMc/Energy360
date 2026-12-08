"""Build the standalone Energy360 app with PyInstaller and zip it (run on the target OS, inside .venv).

    python -m pip install -r requirements.txt pyinstaller pillow     # pillow: turns the PNG app icon into .ico/.icns
    (cd web && npm ci && npm run build)                               # web/out
    python desktop/build.py                                           # -> dist/Energy360-Windows-x64.zip | -macOS-arm64.zip

Steps: classic UI (frontend/build.py) staged without any local demo snapshot -> PyInstaller (desktop/energy360.spec)
-> a short Azerbaijani read-me next to the app -> zip. E360_VERSION sets the app version (default 1.0.0).
Then test it: python desktop/smoke.py --url http://127.0.0.1:8790 --quit --launch <app executable>
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD, DIST = ROOT / "build" / "desktop", ROOT / "dist"
STAGE = BUILD / "stage"
WIN, MAC = sys.platform == "win32", sys.platform == "darwin"

README_WIN = """Energy360 — Windows üçün hazır proqram (Python və Node.js lazım deyil)

1. ZIP faylını tam çıxarın: sağ klik → "Extract All…" (məsələn, Sənədlər qovluğuna).
   ZIP-in içindən birbaşa açmayın.
2. Energy360 qovluğunda Energy360.exe faylını iki dəfə klikləyin.
3. "Windows protected your PC" (SmartScreen) pəncərəsi çıxsa: "More info" → "Run anyway".
   Proqram rəqəmsal imza ilə imzalanmayıb; bu, hakaton versiyası üçün gözləniləndir.
4. Kiçik Energy360 pəncərəsi açılır; 10–30 saniyə sonra brauzerdə http://127.0.0.1:8765 açılır
   (port məşğuldursa, növbəti boş port). Excel faylını yükləyin və ya "Nümunə ilə sına" düyməsini basın.
5. Dayandırmaq üçün Energy360 pəncərəsində "Dayandır və çıx" basın və ya pəncərəni bağlayın.

Məlumatlar bu kompüterdə qalır: %LOCALAPPDATA%\\Energy360 (energy360.sqlite, jurnal: energy360.log).
İnternet lazım deyil; server yalnız bu kompüterdən (127.0.0.1) açılır.
Tələb: Windows 10/11, 64-bit.
"""

README_MAC = """Energy360 — macOS üçün hazır proqram (Python və Node.js lazım deyil)

1. ZIP faylını açın (iki dəfə klik). Energy360.app-ı istəsəniz Applications (Proqramlar) qovluğuna sürükləyin.
2. Energy360.app-ı açın. Proqram Apple tərəfindən imzalanmayıb, ona görə ilk dəfə macOS onu bloklayır:
   • macOS 15 və sonrakı: açmağa cəhd edin → "Done" → System Settings → Privacy & Security →
     aşağıda "Energy360 was blocked…" → "Open Anyway" → parol və ya Touch ID.
   • macOS 14: Energy360.app üzərində sağ klik (Control+klik) → Open → Open.
   • Və ya Terminalda bir dəfə:  xattr -dr com.apple.quarantine /Applications/Energy360.app
     (proqram başqa qovluqdadırsa, yolu ona uyğun dəyişin)
3. Kiçik Energy360 pəncərəsi açılır; 10–30 saniyə sonra brauzerdə http://127.0.0.1:8765 açılır
   (port məşğuldursa, növbəti boş port). Excel faylını yükləyin və ya "Nümunə ilə sına" düyməsini basın.
4. Dayandırmaq üçün "Dayandır və çıx" basın, pəncərəni bağlayın və ya Cmd+Q.

Məlumatlar bu Mac-da qalır: ~/Library/Application Support/Energy360 (energy360.sqlite, jurnal: energy360.log).
İnternet lazım deyil; server yalnız bu kompüterdən (127.0.0.1) açılır.
Tələb: Apple silicon (M1 və sonrakı), macOS 14 Sonoma və ya daha yeni.
"""


def step(text: str) -> None:
    print(f"\n== {text}", flush=True)


def size(path: Path) -> str:
    total = path.stat().st_size if path.is_file() else sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())
    return f"{total / 1e6:.0f} MB"


def main() -> int:
    t0 = time.time()
    if not (ROOT / "web/out/index.html").is_file():
        sys.exit("web/out is missing: cd web && npm ci && npm run build")
    step("classic UI (frontend/build.py), staged with an empty demo snapshot")
    subprocess.run([sys.executable, str(ROOT / "frontend/build.py")], cwd=ROOT, check=True)
    shutil.rmtree(STAGE, ignore_errors=True)
    shutil.copytree(ROOT / "frontend/dist", STAGE / "frontend/dist", ignore=shutil.ignore_patterns("demo_snapshot.js"))
    # a local demo snapshot can hold real telemetry: the release never ships one
    (STAGE / "frontend/dist/demo_snapshot.js").write_text(
        "window.ENERGY360_DEMO = null;  // desktop build: no offline demo snapshot\n", encoding="utf-8")

    step("PyInstaller")
    env = {**os.environ, "E360_STAGE": str(STAGE)}
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
                    "--distpath", str(DIST), "--workpath", str(BUILD / "work"), str(ROOT / "desktop/energy360.spec")],
                   cwd=ROOT, env=env, check=True)

    step("zip")
    machine = platform.machine().lower()
    if WIN:
        app = DIST / "Energy360"
        (app / "OXU-MENI.txt").write_text(README_WIN.replace("\n", "\r\n"), encoding="utf-8-sig")
        out = DIST / f"Energy360-Windows-{'x64' if machine in ('amd64', 'x86_64') else machine}.zip"
        out.unlink(missing_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for f in sorted(app.rglob("*")):
                if f.is_file():
                    z.write(f, Path("Energy360") / f.relative_to(app))
        print(f"app folder {size(app)}", flush=True)
    elif MAC:
        app = DIST / "Energy360.app"
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(app)], check=False)
        folder = DIST / "zip" / "Energy360"
        shutil.rmtree(folder.parent, ignore_errors=True)
        folder.mkdir(parents=True)
        subprocess.run(["ditto", str(app), str(folder / "Energy360.app")], check=True)  # keeps symlinks + signature
        (folder / "OXU-MENI.txt").write_text(README_MAC, encoding="utf-8")
        out = DIST / f"Energy360-macOS-{'arm64' if machine == 'arm64' else machine}.zip"
        out.unlink(missing_ok=True)
        subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(folder), str(out)], check=True)
        shutil.rmtree(folder.parent, ignore_errors=True)
        print(f"app bundle {size(app)}", flush=True)
    else:
        app = DIST / "Energy360"
        out = Path(shutil.make_archive(str(DIST / f"Energy360-Linux-{machine}"), "gztar", DIST, "Energy360"))
    print(f"{out} {size(out)} in {time.time() - t0:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
