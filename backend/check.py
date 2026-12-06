"""Run from Energy360 with python -m backend.check hourly.xlsx equipment.xlsx."""

import csv
import io
import os
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook


def check():
    from .main import app

    client = TestClient(app)
    assert client.get("/api/me", headers={"X-User-Role": "operator"}).status_code == 403
    bid = client.post("/api/buildings", json={"name": "Test"}).json()["building_id"]
    assert (
        client.get(
            "/api/analyses?building_id=" + bid, headers={"X-User-Id": "u_operator"}
        ).status_code
        == 403
    )
    files = {
        k: (k + ".xlsx", Path(f).read_bytes())
        for k, f in zip(["hourly", "equipment"], sys.argv[1:])
    }

    def upload(files):
        r = client.post(
            "/api/analyses/upload", data={"building_id": "b_a"}, files=files
        )
        assert r.status_code == 200, r.text
        return r.json()

    a = upload(files)
    assert not a["reused"] and upload(files)["reused"]
    url = "/api/analyses/" + a["analysis_id"]
    summary = client.get(url + "/summary").json()
    assert len(summary["series"]) == 8760 and len(summary["equipment"]) == 6
    print(a, flush=True)
    for rate in (0.5, 0.85):
        result = client.post(url + "/simulate", json={"capture_rate": rate}).json()
        print(result, flush=True)
        if os.environ.get("ENERGY360_DETECTOR") == "v2":  # pinned to the V2 detector's episodes
            assert abs(result["gross_azn"] - (88671 if rate == 0.5 else 120595)) < 2
        else:
            # Scheduled lighting and AHU measures also apply outside detected episodes.
            schedule = client.post(url + "/simulate", json={"capture_rate":0, "chronic_share":0}).json()
            annual = result["annual_kwh_per_building"]
            assert result["gross_azn"] > 0 and 0 < annual < summary["total_kwh"]
            assert -0.01 <= annual - schedule["annual_kwh_per_building"] <= summary["excess_kwh"] + 0.5
    ep = url + "/episodes/1"
    body = {"version": 0, "status": "rejected", "reason": "test"}
    assert (
        client.post(
            ep + "/decision", json=body, headers={"X-User-Id": "u_operator"}
        ).status_code
        == 403
    )
    assert client.post(ep + "/decision", json=body).status_code == 200
    assert client.post(ep + "/decision", json=body).status_code == 409
    detail = client.get(ep).json()
    assert len(detail["decision_history"]) == 1 and 0 < detail["peer_count"] <= 30
    print(detail["explanation"], flush=True)
    rows = client.get(url + "/episodes").json()["items"]
    for include in [False, True]:
        path = url + f"/export?include_rejected={include}&format="
        raw = client.get(path + "csv")
        assert raw.content.startswith(b"\xef\xbb\xbf"), raw.text[:200]
        table = list(csv.reader(io.StringIO(raw.content.decode("utf-8-sig"))))
        excel = list(
            load_workbook(io.BytesIO(client.get(path + "xlsx").content)).active.values
        )
        # header + every episode, minus the one rejected above unless it is included
        assert len(excel) == len(table) == len(rows) + 1 - (not include)
        for i, (row, x, e) in enumerate(
            zip(table[1:], excel[1:], rows[int(not include) :]), 1
        ):
            assert (
                len(row) == 7
                and int(row[0]) == x[0] == i
                and float(row[4]) == x[4] == e["excess_kwh"]
                and row[6] == x[6] == e["evidence"]
            )
    files.pop("equipment")
    b = upload(files)
    assert (
        client.post("/api/analyses/" + b["analysis_id"] + "/simulate", json={}).json()[
            "detail"
        ]["code"]
        == "equipment_required"
    )
    print("PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["ENERGY_DB"] = str(Path(tmp) / "check.sqlite")
        check()
