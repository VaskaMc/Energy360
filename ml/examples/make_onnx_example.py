"""Train a tiny user model on the arena features and export it to ONNX, to demo the model upload.

Dev-only dependencies (not in requirements.txt):  pip install scikit-learn skl2onnx
Run from the repo root:  python -m ml.examples.make_onnx_example <hourly.xlsx> [out.onnx]

Input of the exported model: float32 [n_hours, 7] in the order the API documents (GET /api/models/schema):
    hour, dow, month, is_workday, regime_code (0 İş saatı, 1 Qeyri-iş saatı, 2 Qeyri-iş günü), temperature, occupancy
Output: expected kWh per hour. The target is the metered kWh with the top 5 % residual hours of a first fit
dropped (a crude way to keep obvious waste out of "expected"); it is a demo, not a tuned model.
"""

import sys
from pathlib import Path

import numpy as np
from skl2onnx import to_onnx
from sklearn.ensemble import GradientBoostingRegressor

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from e360 import ingest, run  # noqa: E402

CODE = {run.REGIME_WORK_HOUR: 0, run.REGIME_OFF_HOUR: 1, run.REGIME_OFF_DAY: 2}


def main(hourly, out):
    df, _ = run.regularize(ingest.load(hourly))
    regime = run.regimes(df)
    X = np.column_stack([
        df["h"], df["dow"], df["ts"].dt.month, df["work"].astype(int),
        [CODE[r] for r in regime], df["temp"], df["occ"],
    ]).astype(np.float32)
    y = df["kwh"].to_numpy(float)
    params = dict(n_estimators=120, max_depth=4, learning_rate=0.1, subsample=0.8, random_state=0)
    first = GradientBoostingRegressor(**params).fit(X, y)
    resid = y - first.predict(X)
    keep = resid < np.quantile(resid, 0.95)
    model = GradientBoostingRegressor(**params).fit(X[keep], y[keep])
    onx = to_onnx(model, X[:1], target_opset=17)
    Path(out).write_bytes(onx.SerializeToString())
    print(f"wrote {out} ({Path(out).stat().st_size / 1024:.0f} KB), trained on {keep.sum()} of {len(y)} hours")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else Path(__file__).with_name("gbr_example.onnx"))
