"""Telegram delivery of alerts, with on-site confirmation buttons.

Off unless a bot token exists: env TELEGRAM_BOT_TOKEN, or a file `telegram.token` next to the database
(on the server: ~/apps/energy360-data/telegram.token, outside the deployed code, so deploys keep it).

Flow:
  1. A user presses "Telegramı qoş" -> POST /api/telegram/link returns a t.me link with a one-time code (30 min).
  2. In Telegram they press Start; the bot stores the chat with that user's id and role.
  3. "Telegrama göndər" on an alert -> POST {BASE}/episodes/{ep}/telegram sends the alert text and the
     work order PDF to the user's linked chats, with three buttons: confirmed on site / needs a check / no problem.
  4. A button press records the same engineer decision as the web page (POST .../decision), with the role
     the chat was linked with: an operator may only mark "needs a check", as on the web.

Updates arrive by long polling in one background thread (uvicorn runs one worker), so no webhook, open port or
shared secret is needed. Message text is plain HTML with every value escaped.
"""
from __future__ import annotations

import html
import json
import os
import secrets
import threading
import time

import httpx
from fastapi import APIRouter, Body
from pydantic import Field

from .main import BASE, DB, Analysis, Decision, Params, User, db, decide, episode, fail, load, now, profile
from .plain import plain

router = APIRouter()
LINK_TTL = 30 * 60
STATUS = {  # button -> decision status, reason (same reasons as the web decision form)
    "a": ("approved", "Səbəb yerində təsdiqləndi", "Yerində təsdiqləndi"),
    "c": ("needs_check", "Yerində yoxlama lazımdır", "Yoxlama lazımdır"),
    "r": ("rejected", "Problem yerində tapılmadı", "Problem yoxdur"),
}

with db() as _c:
    _c.executescript("""
    CREATE TABLE IF NOT EXISTS tg_links(code TEXT PRIMARY KEY, user_id TEXT, created REAL);
    CREATE TABLE IF NOT EXISTS tg_chats(chat_id INTEGER PRIMARY KEY, user_id TEXT, name TEXT, linked TEXT);
    CREATE TABLE IF NOT EXISTS tg_msgs(k TEXT PRIMARY KEY, aid TEXT, ep INTEGER, chat_id INTEGER, sent TEXT);
    """)


def token() -> str | None:
    t = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not t:
        f = DB.parent / "telegram.token"
        t = f.read_text().strip() if f.exists() else None
    return t or None


_me: dict = {}


def api(method: str, http_timeout: float = 15, files=None, **params):
    t = token()
    if not t:
        fail(503, "telegram_off", "Telegram botu qoşulmayıb")
    url = f"https://api.telegram.org/bot{t}/{method}"
    try:
        if files:
            r = httpx.post(url, data={k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in params.items()}, files=files, timeout=http_timeout)
        else:
            r = httpx.post(url, json=params, timeout=http_timeout)
        body = r.json()
    except (httpx.HTTPError, ValueError):
        fail(502, "telegram_unreachable", "Telegram cavab vermir")
    if not body.get("ok"):
        fail(502, "telegram_error", "Telegram mesajı qəbul etmədi")
    return body["result"]


def bot() -> dict:
    if not _me:
        _me.update(api("getMe"))
    return _me


def chats(user_id: str) -> list[int]:
    with db() as c:
        return [r[0] for r in c.execute("select chat_id from tg_chats where user_id=?", (user_id,))]


@router.get("/api/telegram")
def status(u: User):
    if not token():
        return dict(enabled=False, linked=False)
    try:
        name = bot()["username"]
    except Exception:  # noqa: BLE001 — a bad token or no network: show the feature as off, not an error page
        return dict(enabled=False, linked=False)
    return dict(enabled=True, bot=name, linked=bool(chats(u["user_id"])))


@router.post("/api/telegram/link")
def link(u: User):
    name = bot()["username"]
    code = secrets.token_urlsafe(12)
    with db() as c:
        c.execute("delete from tg_links where created < ?", (time.time() - LINK_TTL,))
        c.execute("insert into tg_links values (?,?,?)", (code, u["user_id"], time.time()))
    return dict(url=f"https://t.me/{name}?start={code}", expires_in=LINK_TTL)


@router.delete("/api/telegram/link")
def unlink(u: User):
    with db() as c:
        c.execute("delete from tg_chats where user_id=?", (u["user_id"],))
    return dict(linked=False)


class Alert(Params):
    when: str = Field(default="", max_length=80)  # "25 iyn 2025, 11:00 · problemin 4-cü günü", as the card shows it
    lost_azn: float | None = Field(default=None, ge=0, le=1e7)
    week_azn: float | None = Field(default=None, ge=0, le=1e7)


def _num(x: float) -> str:
    v = round(x, -1) if x >= 100 else round(x)
    return f"{v:,.0f}".replace(",", " ")


def alert_text(a: dict, e: dict, p: Alert) -> str:
    pl = plain(e)
    esc = html.escape
    lines = [f"<b>Energy360 · {esc(a.get('building_name') or 'Bina')}</b>"]
    if p.when:
        lines.append(esc(p.when))
    lines += ["", f"<b>{esc(pl['what'])}</b>"]
    if pl.get("steps"):
        lines.append(f"Nə etməli: {esc(pl['steps'][0])}")
    if pl.get("who"):
        lines.append(f"İcraçı: {esc(pl['who'])}")
    if p.lost_azn is not None and p.week_azn is not None:
        lines += ["", f"İndiyədək ≈ {_num(p.lost_azn)} AZN itib. Gözləsəniz, hər həftə ≈ {_num(p.week_azn)} AZN."]
    lines += ["", "Yerində baxandan sonra aşağıdakı düymələrdən birini basın."]
    return "\n".join(lines)


def buttons(k: str):
    return {"inline_keyboard": [
        [{"text": STATUS["a"][2], "callback_data": f"d:{k}:a"}],
        [{"text": STATUS["c"][2], "callback_data": f"d:{k}:c"}, {"text": STATUS["r"][2], "callback_data": f"d:{k}:r"}],
    ]}


@router.post(BASE + "/episodes/{ep_id}/telegram")
def send(id: str, ep_id: int, a: Analysis, u: User, p: Alert = Body(default_factory=Alert)):
    e = episode(a, ep_id)
    to = chats(u["user_id"])
    if not to:
        fail(409, "telegram_not_linked", "Əvvəl Telegramı qoşun")
    text = alert_text(a, e, p)
    pdf = None
    try:
        from .report import work_order_pdf

        pdf = work_order_pdf(a, ep_id, None)
    except Exception:  # noqa: BLE001 — the alert still goes without the attachment
        pdf = None
    sent = 0
    for chat in to:
        k = secrets.token_urlsafe(9)  # callback_data has a 64-byte limit: a short key, not the analysis id
        with db() as c:
            c.execute("insert into tg_msgs values (?,?,?,?,?)", (k, id, ep_id, chat, now()))
        api("sendMessage", chat_id=chat, text=text, parse_mode="HTML", reply_markup=buttons(k), disable_web_page_preview=True)
        if pdf:
            try:
                api("sendDocument", http_timeout=30, chat_id=chat, files={"document": (f"Energy360-is-tapsirigi-{ep_id}.pdf", pdf, "application/pdf")})
            except Exception:  # noqa: BLE001
                pass
        sent += 1
    return dict(sent=sent)


class Silent(Params):
    hours: int = Field(ge=1, le=8784)


@router.post(BASE + "/telegram/silent")
def silent(id: str, p: Silent, a: Analysis, u: User):
    to = chats(u["user_id"])
    if not to:
        fail(409, "telegram_not_linked", "Əvvəl Telegramı qoşun")
    name = html.escape(a.get("building_name") or "Bina")
    text = (f"<b>Energy360 · {name}</b>\n\nSayğac {p.hours} saatdır məlumat göndərmir.\n"
            "Nə etməli: sayğacın enerjisini və rabitəsini yoxlayın.\nİcraçı: elektrik texniki")
    for chat in to:
        api("sendMessage", chat_id=chat, text=text, parse_mode="HTML")
    return dict(sent=len(to))


# ---------------------------------------------------------------- incoming updates


def _start(msg: dict, code: str):
    chat = msg["chat"]["id"]
    with db() as c:
        r = c.execute("select user_id, created from tg_links where code=?", (code,)).fetchone()
        c.execute("delete from tg_links where code=?", (code,))
        if not r or r[1] < time.time() - LINK_TTL:
            api("sendMessage", chat_id=chat, text="Bu keçid köhnəlib. Energy360-da «Telegramı qoş» düyməsini yenidən basın.")
            return
        who = msg.get("from", {})
        name = " ".join(x for x in (who.get("first_name"), who.get("last_name")) if x) or who.get("username") or ""
        c.execute("insert or replace into tg_chats values (?,?,?,?)", (chat, r[0], name[:80], now()))
    role = r[0].removeprefix("u_")
    api("sendMessage", chat_id=chat, text=f"Qoşuldu. Energy360 siqnalları bura gələcək (rol: {role}).")


def _press(q: dict):
    qid, chat = q["id"], q["message"]["chat"]["id"]
    try:
        _, k, s = q.get("data", "").split(":")
        status_, reason, label = STATUS[s]
    except (ValueError, KeyError):
        return api("answerCallbackQuery", callback_query_id=qid)
    with db() as c:
        m = c.execute("select aid, ep from tg_msgs where k=? and chat_id=?", (k, chat)).fetchone()
        owner = c.execute("select user_id from tg_chats where chat_id=?", (chat,)).fetchone()
    if not m or not owner:
        return api("answerCallbackQuery", callback_query_id=qid, text="Bu siqnal artıq yoxdur", show_alert=True)
    try:
        u = profile(x_user_id=owner[0], x_user_role=None)
        a = load(m[0], u)
        e = episode(a, m[1])
        version = len(e.get("decision_history") or [])
        decide(m[0], m[1], Decision(status=status_, reason=reason, note="Telegram", version=version), u, a)
    except Exception as err:  # noqa: BLE001 — HTTPException from the shared rules (role, deleted analysis)
        detail = getattr(err, "detail", None)
        msg = "Bu qərarı yalnız mühəndis verə bilər" if isinstance(detail, dict) and detail.get("code") == "forbidden" else "Qeyd olunmadı"
        return api("answerCallbackQuery", callback_query_id=qid, text=msg, show_alert=True)
    api("answerCallbackQuery", callback_query_id=qid, text="Qeyd olundu")
    who = q.get("from", {}).get("first_name") or ""
    stamp = now()[11:16]
    old = q["message"].get("text") or ""
    api("editMessageText", chat_id=chat, message_id=q["message"]["message_id"],
        text=html.escape(old.rsplit("\n\n", 1)[0]) + f"\n\n<b>Qərar: {label}</b> · {html.escape(who)} {stamp}",
        parse_mode="HTML")


def handle(update: dict):
    if (msg := update.get("message")) and (text := msg.get("text", "")).startswith("/start"):
        code = text.split(maxsplit=1)[1].strip() if " " in text else ""
        if code:
            _start(msg, code)
        else:
            api("sendMessage", chat_id=msg["chat"]["id"], text="Energy360 botu. Qoşulmaq üçün saytda «Telegramı qoş» düyməsini basın.")
    elif q := update.get("callback_query"):
        _press(q)


def _poll():
    offset = 0
    while True:
        if not token():
            time.sleep(30)
            continue
        try:
            for upd in api("getUpdates", http_timeout=40, offset=offset, timeout=25):
                offset = upd["update_id"] + 1
                try:
                    handle(upd)
                except Exception as err:  # noqa: BLE001 — one bad update must not stop the bot
                    print("telegram: update failed:", repr(err)[:200], flush=True)
        except Exception:  # noqa: BLE001 — network down, conflict during a restart: wait and retry
            time.sleep(5)


def start_polling():
    if os.environ.get("ENERGY360_NO_TELEGRAM") or not token():
        return
    threading.Thread(target=_poll, name="telegram", daemon=True).start()
