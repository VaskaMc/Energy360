"""The e360 path exactly as backend/analysis.py::analyze() runs it, minus Excel and the API:
regularize → V2 design matrix → run_oof_12m (12-fold monthly OOF trimmed Huber) → findings.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import detector_v2 as d2  # noqa: E402
from e360 import ingest  # noqa: E402
from e360 import run as e_run  # noqa: E402

DATA_DIR = Path(os.environ.get("E360_DATA_DIR", Path.home() / "dev/fullstack-projects/socar-energy-hackathon/data"))
HOURLY = DATA_DIR / "Dataset_2025_ENERGY_AI_HACKATHON_v2.xlsx"
EQUIPMENT = DATA_DIR / "Avadanliqlar_Uzre_Illik_Istehlak_2025_v2.xlsx"
MAX_ROWS = 25  # the official findings table


def baseline(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """V2 leak-free OOF expectation and sigma, as analyze() computes them."""
    regime = e_run.regimes(df)
    hours = df["h"].to_numpy()
    y = df["kwh"].to_numpy(float)
    X = d2.build_design_matrix(regime, hours, df["temp"].to_numpy(float), df["occ"].to_numpy(float))
    times = [t.to_pydatetime() for t in df["ts"]]
    return d2.run_oof_12m(times, y, regime, hours, np.arange(len(y)) // 24, X)


def to_dataset(raw: pd.DataFrame, staff: int | None = None) -> ingest.Dataset:
    cols = ["ts", "date", "h", "dow", "doy", "part", "work", "kwh", "temp", "occ"]
    return ingest.Dataset(df=raw[cols].copy(), meta={"staff": staff}, issues=[], source="synthetic")


def run(raw: pd.DataFrame, staff: int | None = None, params: dict | None = None, pred=None, sigma=None,
        use_model: bool = True):
    """Returns (df, pred, sigma, findings[:25]) — the rows analyze() would put in the table."""
    df, _ = e_run.regularize(to_dataset(raw, staff))
    if pred is None:
        pred, sigma = baseline(df)
    found = e_run.findings(df, pred, sigma, None, staff, params, use_model)
    return df, pred, sigma, found[:MAX_ROWS]
