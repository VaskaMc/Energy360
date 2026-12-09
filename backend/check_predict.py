"""Run from Energy360 with python -m backend.check_predict hourly.xlsx equipment.xlsx.

Exercises the prediction routes (early warning, trajectory, forecast) and the model arena (schema, template,
ONNX / CSV / endpoint uploads, leaderboard, activation) on a fresh temporary database. Offline: the endpoint
model runs against an in-process mock transport, and the forecast falls back to climatology for past data.
"""

import csv
import io
import json
import os
import socket
import sys
import tempfile
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


def check():
    from .main import app  # first: main includes the forecast/arena routers
    from . import arena

    client = TestClient(app)
    files = {k: (k + ".xlsx", Path(f).read_bytes()) for k, f in zip(["hourly", "equipment"], sys.argv[1:])}
    r = client.post("/api/analyses/upload", data={"building_id": "b_a"}, files=files)
    assert r.status_code == 200, r.text
    aid = r.json()["analysis_id"]
    url = "/api/analyses/" + aid
    a = client.get(url + "/summary").json()
    eps = client.get(url + "/episodes").json()["items"]
    n = len(a["series"])

    # ---- early warning
    ew = client.get(url + "/early-warning").json()
    assert isinstance(ew["method"], str) and len(ew["items"]) == len(eps)
    assert 0 <= ew["false_alarms_per_year"] <= 5, ew["false_alarms_per_year"]
    for it in ew["items"]:
        assert {"ep_id", "start", "end", "alarm_at", "lead_days", "duration_days", "excess_kwh", "kwh_after_alarm",
                "avoidable_kwh", "avoidable_azn"} <= set(it)
        assert 0 <= it["avoidable_kwh"] <= it["kwh_after_alarm"] + 1e-6 <= it["excess_kwh"] * 1.001 + 1
        if it["alarm_at"]:
            assert 0 <= it["lead_days"] <= it["duration_days"]
    # Since 8 Dec 2026 the replay is causal (no data after the hour judged; k, h, warm-up fixed on synthetic train
    # years). It alerts fewer findings than the old replay, which used the out-of-fold baseline (trained on later
    # months) and a per-file threshold: on held-out synthetic years 53 % vs 83 % of planted anomalies
    # (ml/README.md, "Early-warning replay"); on dataset 1, 4 of 8 findings. The old "≥ 75 % alarmed" check encoded
    # the leak, so it is replaced by what the causal replay guarantees.
    assert ew["causal"] is True and ew["warmup_days"] > 0 and ew["validation"]["synthetic"]["years"] > 0
    alarmed = [i for i in ew["items"] if i["alarm_at"]]
    assert len(alarmed) >= 0.4 * len(eps), "the causal replay should still alarm a fair share of findings"
    assert all(i["status"] in ("warmup", "unseen_weather", "missed") for i in ew["items"] if not i["alarm_at"])
    from datetime import date, timedelta

    warm_end = date.fromisoformat(a["series"][0]["timestamp"][:10]) + timedelta(days=ew["warmup_days"])
    for it in alarmed:  # CUSUM alarms wait for the warm-up; the chronic check for its 21 days of evidence
        assert date.fromisoformat(it["alarm_at"][:10]) >= warm_end, it
    big = max(ew["items"], key=lambda i: i["excess_kwh"])
    assert big["alarm_at"] and big["avoidable_kwh"] > 0.5 * big["excess_kwh"]
    slow = client.get(url + "/early-warning?lag_hours=168").json()
    assert sum(i["avoidable_kwh"] for i in slow["items"]) < sum(i["avoidable_kwh"] for i in ew["items"])
    assert client.get(url + "/early-warning?lag_hours=-1").status_code == 422
    print("early-warning", {k: ew[k] for k in ("false_alarms_per_year", "total_avoidable_kwh")},
          [(i["ep_id"], i["lead_days"], i["avoidable_kwh"]) for i in ew["items"]], flush=True)

    # ---- trajectory
    tr = client.get(url + "/trajectory").json()
    for it in tr["items"]:
        assert it["slope_kwh_per_day"] > 0 and len(it["projection"]) == 30
        assert abs(sum(p["excess_kwh"] for p in it["projection"]) - it["next_30d_kwh"]) < 1
        assert it["days_to_threshold"] is None or it["days_to_threshold"] >= 0
    print("trajectory", [(i["ep_id"], i["cause_class"], i["slope_kwh_per_day"], i["next_30d_kwh"]) for i in tr["items"]])

    # ---- live feed (Canlı page): hourly, causal, alarms tied to findings
    lv = client.get(url + "/live").json()
    assert len(lv["actual"]) == len(lv["expected"]) == len(a["series"])
    assert all(0 <= ev["hour"] < len(lv["actual"]) for ev in lv["events"])
    assert lv["expected"][0] is None  # nothing to judge with on the first hour
    print("live", len(lv["events"]), "events", [(ev["hour"], ev["ep_id"], ev["kind"]) for ev in lv["events"]][:8])

    # ---- forecast
    fc = client.get(url + "/forecast?days=30").json()
    assert len(fc["daily"]) == 30 and fc["weather_source"] in ("open-meteo", "climatology")
    assert fc["from"] > a["series"][-1]["timestamp"][:10]
    daily_mean = a["total_kwh"] / (n / 24)
    for d in fc["daily"]:
        assert d["p10"] <= d["expected_kwh"] <= d["p90"] and d["if_unfixed_kwh"] >= d["expected_kwh"] - 1e-6
        assert 0.2 * daily_mean < d["expected_kwh"] < 3 * daily_mean
    t = fc["total"]
    assert abs(t["expected_kwh"] - sum(d["expected_kwh"] for d in fc["daily"])) < 5
    assert t["unfixed_extra_kwh"] >= 0
    bt = fc["backtest"]
    assert 0 < bt["mape_daily"] < 15 and 0 < bt["cv_rmse_hourly"] < 30 and abs(bt["nmbe"]) < 10, bt
    assert client.get(url + "/forecast?days=0").status_code == 422
    print("forecast", fc["from"], fc["to"], fc["weather_source"], t, bt, flush=True)

    # ---- arena: schema, template
    sc = client.get("/api/models/schema").json()
    assert [f["name"] for f in sc["features"]] == ["timestamp", "hour", "dow", "month", "is_workday", "regime",
                                                   "temperature", "occupancy"]
    tpl = list(csv.reader(io.StringIO(client.get(url + "/models/template.csv").text)))
    assert tpl[0][-1] == "expected_kwh" and len(tpl) == n + 1

    board = client.get(url + "/models").json()
    assert [m["model_id"] for m in board] == ["builtin"] and board[0]["active"]
    builtin = board[0]
    assert 0 < builtin["cv_rmse"] < 30 and abs(builtin["nmbe"]) < 10 and builtin["r2"] > 0.8

    # ONNX example (committed under ml/examples)
    onnx = (ROOT / "ml/examples/gbr_example.onnx").read_bytes()
    r = client.post(url + "/models", data={"kind": "onnx", "name": "GBR demo"}, files={"file": ("m.onnx", onnx)})
    assert r.status_code == 200, r.text
    m_onnx = r.json()
    assert m_onnx["n_hours"] == builtin["n_hours"] and m_onnx["cv_rmse"] < 30

    # CSV: the built-in baseline scaled by 1.05 must score worse (positive bias → negative NMBE)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["timestamp", "expected_kwh"])
    for s in a["series"]:
        w.writerow([s["timestamp"], round(s["baseline"] * 1.05, 3)])
    r = client.post(url + "/models", data={"kind": "csv", "name": "baseline +5%"},
                    files={"file": ("p.csv", buf.getvalue().encode())})
    assert r.status_code == 200, r.text
    m_csv = r.json()
    assert m_csv["cv_rmse"] > builtin["cv_rmse"] and m_csv["nmbe"] < builtin["nmbe"]

    # bad uploads
    short = "timestamp,expected_kwh\n" + "\n".join(f"{s['timestamp']},1" for s in a["series"][:100])
    assert client.post(url + "/models", data={"kind": "csv", "name": "short"},
                       files={"file": ("p.csv", short.encode())}).json()["detail"]["code"] == "csv_invalid"
    assert client.post(url + "/models", data={"kind": "onnx", "name": "junk"},
                       files={"file": ("m.onnx", b"not a model")}).json()["detail"]["code"] == "onnx_invalid"
    for bad in ["http://example.com/predict", "https://127.0.0.1/predict", "https://localhost/predict",
                "https://10.0.0.5/x", "https://[::1]/x", "https://169.254.169.254/latest"]:
        r = client.post(url + "/models", data={"kind": "endpoint", "name": "bad", "url": bad})
        assert r.status_code == 400 and r.json()["detail"]["code"] == "endpoint_url", (bad, r.text)
    assert client.post(url + "/models", data={"kind": "onnx", "name": "x"}, files={"file": ("m.onnx", onnx)},
                       headers={"X-User-Id": "u_operator"}).status_code == 403

    # endpoint model through a mock transport and a fake public DNS answer
    calls = []

    def handler(req: httpx.Request):
        rows = json.loads(req.content)["features"]
        calls.append(len(rows))
        return httpx.Response(200, json={"expected_kwh": [40 + 2 * r["occupancy"] for r in rows]})

    arena.ENDPOINT_TRANSPORT = httpx.MockTransport(handler)
    arena.RESOLVE = lambda host, port, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
    try:
        r = client.post(url + "/models", data={"kind": "endpoint", "name": "remote", "url": "https://models.example/p"})
        assert r.status_code == 200, r.text
        assert max(calls) <= 1000 and sum(calls) == n
    finally:
        arena.ENDPOINT_TRANSPORT, arena.RESOLVE = None, socket.getaddrinfo

    board = client.get(url + "/models").json()
    assert len(board) == 4 and [m["cv_rmse"] for m in board] == sorted(m["cv_rmse"] for m in board)
    print("leaderboard", [(m["name"], m["kind"], m["cv_rmse"], m["nmbe"], m["r2"]) for m in board], flush=True)

    # ---- activate the ONNX model → a new analysis that every existing route can read
    r = client.post(url + f"/models/{m_onnx['model_id']}/activate")
    assert r.status_code == 200, r.text
    nid = r.json()["analysis_id"]
    assert nid != aid and client.post(url + f"/models/{m_onnx['model_id']}/activate").json()["analysis_id"] == nid
    assert client.post(url + "/models/builtin/activate").json()["analysis_id"] == aid
    nurl = "/api/analyses/" + nid
    ns = client.get(nurl + "/summary").json()
    neps = client.get(nurl + "/episodes").json()["items"]
    assert neps and ns["episode_count"] == len(neps) and ns["source_model_id"] == m_onnx["model_id"]
    assert len(ns["series"]) == n and abs(ns["total_kwh"] - a["total_kwh"]) < 1
    assert client.get(nurl + "/episodes/1").status_code == 200
    assert client.post(nurl + "/simulate", json={}).status_code == 200
    assert any(x["analysis_id"] == nid for x in client.get("/api/analyses?building_id=b_a").json()["items"])
    for p in ("early-warning", "trajectory", "forecast"):
        assert client.get(nurl + "/" + p).status_code == 200
    nb = client.get(nurl + "/models").json()
    assert len(nb) == 4 and next(m for m in nb if m["model_id"] == m_onnx["model_id"])["active"]
    print("activated", nid[:12], ns["episode_count"], "episodes,", ns["excess_kwh"], "kWh (built-in:",
          a["episode_count"], "episodes,", a["excess_kwh"], "kWh)")
    print("PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["ENERGY_DB"] = str(Path(tmp) / "check.sqlite")
        check()
