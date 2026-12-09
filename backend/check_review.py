"""Run from Energy360 with python -m backend.check_review hourly.xlsx equipment.xlsx (offline, temporary database).

The review mode: edit a row, reject a row, add a candidate and a manual row, dismiss a candidate, check the jury
rules, and export the final table (official columns, reviewed values, largest first).
"""

import io
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("ENERGY_DB", str(Path(tempfile.mkdtemp()) / "review.sqlite"))
os.environ["ENERGY360_NO_TELEGRAM"] = "1"

import openpyxl  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from .main import app  # noqa: E402


def check():
    c = TestClient(app)
    files = {k: (k + ".xlsx", Path(f).read_bytes()) for k, f in zip(["hourly", "equipment"], sys.argv[1:3])}
    r = c.post("/api/analyses/upload", data={"building_id": "b_a"}, files=files)
    assert r.status_code == 200, r.text
    aid = r.json()["analysis_id"]
    B = f"/api/analyses/{aid}"

    rv = c.get(B + "/review").json()
    n0 = len(rv["rows"])
    assert n0 >= 1 and rv["rows"][0]["no"] == 1 and not [x for x in rv["checks"] if x["level"] == "error"], rv["checks"]
    assert all(r["origin"] == "engine" for r in rv["rows"])
    print(f"engine rows {n0}, candidates {len(rv['candidates'])}")

    # edit row 1: new dates, part and kWh; the final table and the export follow the edit
    ep = rv["rows"][0]["ep_id"]
    orig = rv["original"][str(ep)]
    edit = dict(start_date=orig["start_date"], end_date=orig["end_date"], part_of_day="axşam", excess_kwh=1234.5,
                cause="Yoxlama: səbəb dəyişdirildi", evidence="Yoxlama: sübut dəyişdirildi")
    assert c.put(B + f"/review/rows/{ep}", json=edit).status_code == 200
    bad = dict(edit, end_date="2024-01-01")
    assert c.put(B + f"/review/rows/{ep}", json=bad).status_code == 422
    assert c.put(B + f"/review/rows/{ep}", json=dict(edit, part_of_day="günorta")).status_code == 422
    row = next(r for r in c.get(B + "/review").json()["rows"] if r.get("ep_id") == ep)
    assert row["edited"] and row["part_of_day"] == "axşam" and row["excess_kwh"] == 1234.5

    # an operator may not edit
    assert c.put(B + f"/review/rows/{ep}", json=edit, headers={"x-user-id": "u_operator"}).status_code == 403

    # reject the last engine row: it leaves the final table
    last = rv["rows"][-1]["ep_id"]
    r = c.post(B + f"/episodes/{last}/decision", json=dict(status="rejected", reason="Planlı tədbir idi", version=0))
    assert r.status_code == 200, r.text
    rv = c.get(B + "/review").json()
    assert all(r.get("ep_id") != last for r in rv["rows"]) and rv["rejected"][0]["ep_id"] == last

    # add a manual row; it is sorted by kWh with the others
    man = dict(start_date="2025-03-03", end_date="2025-03-07", part_of_day="gecə", excess_kwh=999999.0,
               cause="Gecə ventilyasiya işləyir", evidence="Gecə orta 80 vs gözlənilən 40 kVt·saat/saat", source="manual")
    r = c.post(B + "/review/extra", json=man)
    assert r.status_code == 200, r.text
    rid = r.json()["rid"]
    rv = c.get(B + "/review").json()
    assert rv["rows"][0].get("rid") == rid and rv["rows"][0]["no"] == 1

    # a candidate (if any) can be added once, and dismissed
    if rv["candidates"]:
        cand = rv["candidates"][0]
        body = {k: cand[k] for k in ("start_date", "end_date", "part_of_day", "excess_kwh", "cause", "evidence")}
        body["source"] = cand["cid"]
        assert c.post(B + "/review/extra", json=body).status_code == 200
        assert c.post(B + "/review/extra", json=body).status_code == 409
        assert next(x for x in c.get(B + "/review").json()["candidates"] if x["cid"] == cand["cid"])["added"]
    # dismissing works for any id (the list is computed per analysis)
    assert c.post(B + "/review/candidates/abc123/dismiss").status_code == 200

    # overlapping rows with the same part: a warning, not an error
    dup = dict(man, excess_kwh=10.0)
    c.post(B + "/review/extra", json=dup)
    rv = c.get(B + "/review").json()
    assert any(x["level"] == "warn" for x in rv["checks"])

    # final export: official columns, reviewed values, numbered from 1
    x = c.get(B + "/export?format=xlsx&final=true")
    assert x.status_code == 200, x.text
    ws = openpyxl.load_workbook(io.BytesIO(x.content)).worksheets[0]
    vals = list(ws.iter_rows(values_only=True))
    assert vals[0] == ("№", "Başlanğıc tarixi", "Son tarix", "Günün hissəsi", "Artıq istehlak, kVt·saat", "Ehtimal olunan səbəb", "Sübut (qısa)"), vals[0]
    assert vals[1][0] == 1 and vals[1][3] == "gecə" and vals[1][4] == 999999.0
    assert any(v[3] == "axşam" and v[4] == 1234.5 for v in vals[1:])
    assert len(vals) - 1 == len(rv["rows"])
    csv = c.get(B + "/export?format=csv&final=true")
    assert csv.status_code == 200 and "Gecə ventilyasiya işləyir" in csv.text

    # more than 25 rows blocks the final export
    for i in range(30):
        c.post(B + "/review/extra", json=dict(man, start_date=f"2025-04-{i % 28 + 1:02d}", end_date=f"2025-04-{i % 28 + 1:02d}", part_of_day="iş saatları"))
    rv = c.get(B + "/review").json()
    assert any(x["level"] == "error" for x in rv["checks"])
    assert c.get(B + "/export?format=xlsx&final=true").status_code == 422

    # reset: back to the engine's table (decisions stay)
    assert c.delete(B + "/review").status_code == 200
    rv = c.get(B + "/review").json()
    assert len(rv["rows"]) == n0 - 1 and all(not r["edited"] and r["origin"] == "engine" for r in rv["rows"])
    print("check_review PASS")


if __name__ == "__main__":
    check()
