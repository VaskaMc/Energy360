"""Run from Energy360 with python -m backend.check_telegram (offline, temporary database, fake Telegram).

Link a chat, send an alert with its work order, press "Yerində təsdiqləndi" and check that the engineer
decision is recorded exactly as the web page would record it; an operator's chat may only ask for a check.
"""

import os
import sys
import tempfile
from pathlib import Path

os.environ["ENERGY_DB"] = str(Path(tempfile.mkdtemp()) / "tg.sqlite")
os.environ["TELEGRAM_BOT_TOKEN"] = "123:fake"
os.environ["ENERGY360_NO_TELEGRAM"] = "1"  # no polling thread: updates are handed to handle() below

from fastapi.testclient import TestClient  # noqa: E402

from .main import app  # noqa: E402
from . import telegram  # noqa: E402

sent: list[tuple[str, dict]] = []


class Fake:
    def __init__(self, result):
        self._r = result

    def json(self):
        return {"ok": True, "result": self._r}


def fake_post(url, json=None, data=None, files=None, timeout=None):
    method = url.rsplit("/", 1)[1]
    body = dict(json or data or {})
    if files:
        body["_file"] = list(files.values())[0][0]
    sent.append((method, body))
    if method == "getMe":
        return Fake({"username": "energy360_test_bot"})
    if method == "sendMessage":
        return Fake({"message_id": len(sent), "chat": {"id": body["chat_id"]}, "text": body["text"]})
    return Fake(True)


telegram.httpx.post = fake_post


def last(method):
    return next(b for m, b in reversed(sent) if m == method)


def check():
    c = TestClient(app)
    assert c.get("/api/telegram").json() == {"enabled": True, "bot": "energy360_test_bot", "linked": False}
    r = c.post("/api/analyses/sample", json={"building_id": "b_a"})
    assert r.status_code == 200, r.text
    aid = r.json()["analysis_id"]
    eps = c.get(f"/api/analyses/{aid}/episodes").json()["items"]
    ep = next(e for e in eps if e["cause_class"] != "nonwork_uplift")["ep_id"]

    # not linked yet
    assert c.post(f"/api/analyses/{aid}/episodes/{ep}/telegram", json={}).status_code == 409

    # link: a one-time code in a t.me link, used once
    url = c.post("/api/telegram/link").json()["url"]
    code = url.split("start=")[1]
    assert url.startswith("https://t.me/energy360_test_bot?start=")
    telegram.handle({"message": {"text": f"/start {code}", "chat": {"id": 42}, "from": {"first_name": "Rauf"}}})
    assert "Qoşuldu" in last("sendMessage")["text"]
    telegram.handle({"message": {"text": f"/start {code}", "chat": {"id": 43}, "from": {}}})
    assert "köhnəlib" in last("sendMessage")["text"]
    assert c.get("/api/telegram").json()["linked"] is True

    # send the alert: plain text, the money, three buttons, then the work order PDF
    r = c.post(f"/api/analyses/{aid}/episodes/{ep}/telegram",
               json={"when": "25 iyn 2025, 11:00 · problemin 4-cü günü", "lost_azn": 361.4, "week_azn": 828})
    assert r.status_code == 200 and r.json() == {"sent": 1}, r.text
    msg = next(b for m, b in sent if m == "sendMessage" and b.get("reply_markup"))
    assert msg["chat_id"] == 42 and "≈ 360 AZN" in msg["text"] and "≈ 830 AZN" in msg["text"] and "Nə etməli" in msg["text"], msg["text"]
    assert last("sendDocument")["_file"].endswith(".pdf")
    data = msg["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    assert len(data.encode()) <= 64

    # press "Yerində təsdiqləndi": the same decision as on the web page
    q = {"id": "q1", "data": data, "from": {"first_name": "Rauf"},
         "message": {"message_id": 7, "chat": {"id": 42}, "text": msg["text"].replace("<b>", "").replace("</b>", "")}}
    telegram.handle({"callback_query": q})
    assert last("answerCallbackQuery")["text"] == "Qeyd olundu"
    assert "Qərar: Yerində təsdiqləndi" in last("editMessageText")["text"]
    d = c.get(f"/api/analyses/{aid}/episodes").json()["items"][ep - 1]["decision"]
    assert d["status"] == "approved" and d["user_id"] == "u_engineer" and d["note"] == "Telegram", d

    # a stranger's chat cannot press it
    telegram.handle({"callback_query": {**q, "id": "q2", "message": {**q["message"], "chat": {"id": 99}}}})
    assert last("answerCallbackQuery").get("show_alert") is True

    # an operator's chat may only ask for a check
    op = {"x-user-id": "u_operator"}
    code = c.post("/api/telegram/link", headers=op).json()["url"].split("start=")[1]
    telegram.handle({"message": {"text": f"/start {code}", "chat": {"id": 50}, "from": {}}})
    c.post(f"/api/analyses/{aid}/episodes/{ep}/telegram", json={}, headers=op)
    m2 = last("sendMessage")
    rows = m2["reply_markup"]["inline_keyboard"]
    base = {"id": "q3", "from": {}, "message": {"message_id": 8, "chat": {"id": 50}, "text": "x"}}
    telegram.handle({"callback_query": {**base, "data": rows[0][0]["callback_data"]}})
    assert "mühəndis" in last("answerCallbackQuery")["text"]
    telegram.handle({"callback_query": {**base, "id": "q4", "data": rows[1][0]["callback_data"]}})
    assert last("answerCallbackQuery")["text"] == "Qeyd olundu"
    d = c.get(f"/api/analyses/{aid}/episodes").json()["items"][ep - 1]["decision"]
    assert d["status"] == "needs_check" and d["version"] == 2, d

    # silent meter
    assert c.post(f"/api/analyses/{aid}/telegram/silent", json={"hours": 2}).json() == {"sent": 1}
    assert "2 saatdır" in last("sendMessage")["text"]

    # unlink
    c.delete("/api/telegram/link")
    assert c.get("/api/telegram").json()["linked"] is False
    print("check_telegram PASS")


if __name__ == "__main__":
    check()
    sys.exit(0)
