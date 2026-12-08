# PyInstaller spec: the standalone Energy360 app (one folder, no Python or Node needed on the user's computer).
# Run it through desktop/build.py, which builds web/out and the classic UI first and zips the result:
#   Windows -> dist/Energy360/Energy360.exe (+ _internal/)     macOS -> dist/Energy360.app
# Entry: desktop/launcher.py (free port from 8765, database in the user's data folder, small window, browser).
# Paths inside the bundle mirror the repo (sys._MEIPASS/web/out, .../e360/models, ...), so backend.main and the engine
# find their files with the same Path(__file__) arithmetic as in a checkout.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent  # noqa: F821 - SPECPATH is set by PyInstaller
STAGE = Path(os.environ.get("E360_STAGE", ROOT / "build" / "desktop" / "stage"))
MAC = sys.platform == "darwin"
VERSION = os.environ.get("E360_VERSION", "1.0.0")

for need in (ROOT / "web/out/index.html", STAGE / "frontend/dist/index.html"):
    if not need.is_file():
        raise SystemExit(f"missing {need}: run python desktop/build.py (it prepares both)")

datas = [
    (str(ROOT / "web/out"), "web/out"),  # Next.js static export, the main UI at /
    (str(STAGE / "frontend/dist"), "frontend/dist"),  # classic UI at /classic/, with an empty demo snapshot
    (str(ROOT / "e360/models"), "e360/models"),  # cause and part rankers (joblib, scikit-learn 1.9.1)
    (str(ROOT / "backend/samples"), "backend/samples"),  # the organisers' 2025 workbooks behind "try the sample"
    (str(ROOT / "backend/fonts"), "backend/fonts"),  # PDF report fonts
    (str(ROOT / "brand/logo/svg"), "brand/logo/svg"),  # PDF report logo
    (str(ROOT / "brand/logo/png/energy360-logo-small-dark-400w.png"), "brand/logo/png"),  # launcher window
    (str(ROOT / "brand/app-icon/energy360-app-icon-192.png"), "brand/app-icon"),
]
datas += collect_data_files("reportlab", excludes=["**/tests/**"])  # standard font metrics and rl_settings

hiddenimports = (
    ["backend.main", "backend.forecast", "backend.arena", "backend.portfolio", "backend.report"]
    + collect_submodules("uvicorn")  # loops/protocols/lifespan are picked by name at run time
    + ["anyio._backends._asyncio", "python_multipart", "multipart", "h11"]
    # unpickling e360/models/*.joblib resolves these classes by name (listed with a find_class spy on joblib.load)
    + collect_submodules("sklearn.ensemble._hist_gradient_boosting", filter=lambda m: ".tests" not in m)
    + ["sklearn.calibration", "sklearn.preprocessing._label", "sklearn._loss._loss", "sklearn._loss.link",
       "sklearn._loss.loss", "joblib.numpy_pickle", "numpy.random._pcg64", "numpy.random._pickle",
       "numpy.random.bit_generator", "sklearn.utils._typedefs", "sklearn.utils._heap", "sklearn.utils._sorting",
       "sklearn.utils._vector_sentinel"]
    + collect_submodules("reportlab.pdfbase", filter=lambda m: ".tests" not in m)
    + ["onnxruntime", "openpyxl.cell._writer"]
)

excludes = [
    # never imported by the app; some are pulled in only by optional code paths of the big libraries
    "matplotlib", "IPython", "jupyter", "notebook", "ipykernel", "pytest", "_pytest", "sympy", "mpmath", "PyQt5",
    "PyQt6", "PySide2", "PySide6", "wx", "gi", "pyarrow", "numba", "dask", "distributed", "tables", "sqlalchemy",
    "psycopg2", "pymysql", "fsspec", "s3fs", "gcsfs", "botocore", "boto3", "xlrd", "xlsxwriter", "odf", "pyxlsb",
    "lxml", "bs4", "html5lib", "jinja2", "pydoc_data", "lib2to3", "setuptools", "pip", "onnxruntime.transformers",
    "onnxruntime.quantization", "onnxruntime.tools", "onnxruntime.training", "onnx", "torch", "tensorflow",
    "cv2", "Cython", "pythran", "scipy._lib.array_api_compat.torch", "scipy._lib.array_api_compat.cupy",
    "sklearn.externals.array_api_compat.torch", "sklearn.externals.array_api_compat.cupy",
]

a = Analysis(  # noqa: F821
    [str(ROOT / "desktop/launcher.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,  # 1+ drops asserts/docstrings, and the engine uses asserts for input checks
)


def keep(name: str) -> bool:
    """Drop the libraries' own test suites (tens of MB) from the bundle."""
    n = name.replace("\\", "/")
    return not any(part in ("tests", "testing_data") for part in n.replace(".", "/").split("/")[:-1]) and \
        "/tests/" not in n and not n.endswith("/tests")


a.pure = [e for e in a.pure if keep(e[0])]
a.datas = [e for e in a.datas if keep(e[0])]
a.binaries = [e for e in a.binaries if keep(e[0])]

pyz = PYZ(a.pure)  # noqa: F821
icon = str(ROOT / "brand/app-icon/energy360-app-icon-rounded-1024.png")  # converted to .ico/.icns (needs Pillow)
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [("X utf8", None, "OPTION")],  # UTF-8 mode, like PYTHONUTF8=1 in the launchers
    exclude_binaries=True,
    name="Energy360",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX-packed DLLs trip antivirus scanners
    console=False,  # the launcher shows its own small window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon,
    version=None,
)
coll = COLLECT(  # noqa: F821
    exe, a.binaries, a.datas, strip=False, upx=False, name="Energy360",
)
if MAC:
    app = BUNDLE(  # noqa: F821
        coll,
        name="Energy360.app",
        icon=icon,
        bundle_identifier="az.energy360.desktop",
        version=VERSION,
        info_plist={
            "CFBundleName": "Energy360",
            "CFBundleDisplayName": "Energy360",
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "LSMinimumSystemVersion": "14.0",  # onnxruntime's arm64 wheel targets macOS 14
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.business",
            "NSHumanReadableCopyright": "Energy360",
        },
    )
