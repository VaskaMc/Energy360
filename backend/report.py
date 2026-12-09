"""Printable PDF audit report and one-page work orders, built only from a stored analysis.

    report_pdf(a, early_warning=None) -> bytes          the audit report (cover, official table, one section
                                                        per finding, savings, method and limits)
    work_order_pdf(a, ep_id, early_warning=None) -> bytes   one printable page for one finding

`a` is the dict GET /api/analyses/{id}/... routes see (backend.main.load: meta + stored result + engineer
decisions) or the raw result of backend.analysis.analyze() (a batch run: no building, decisions or id; pass
building=dict(name=..., tariff=...) to name the building and price the kWh). Every figure in the PDF comes
from that dict, from backend.simulation.simulate on its stored scenario cache, or from the early-warning
replay of backend.forecast (passed in by the route). The validation figures on the method page are quoted
from ml/README.md. Nothing here touches the network or FastAPI.

Routes (registered when backend.main includes `router`):
    GET {BASE}/report.pdf
    GET {BASE}/episodes/{ep_id}/work-order.pdf

Text is Azerbaijani; numbers use a no-break space for thousands and a decimal comma (89 874 kVt·saat,
30,0 °C). Font: Lexend, as on the website (SIL OFL 1.1, static instances of the Google Fonts variable font, in
backend/fonts/), with a small DejaVu Sans symbol subset for the few glyphs Lexend lacks (→).
"""

import io
import math
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from xml.sax.saxutils import escape

import numpy as np
from reportlab.lib.colors import Color, HexColor
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import FILL_NON_ZERO, Canvas
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    TableStyle,
)
from reportlab.platypus import Table as _Table

ROOT = Path(__file__).resolve().parents[1]
FONTS = Path(__file__).resolve().parent / "fonts"
LOGO = ROOT / "brand/logo/svg/energy360-logo-small-light.svg"  # Simple cut: print 25-120 mm (brand/README.md)
BAKU = timezone(timedelta(hours=4))
DEFAULT_TARIFF = 0.125  # same fallback as backend.forecast.tariff, used only when the analysis has no building
# 0.125 AZN/kWh is the official rate for non-household "other" consumers (not industry/agriculture), VAT included:
# Tariff Council decision No. 19 of 29 Dec 2024, line 3.2.2 (12.5 qəpik/kWh). An administrative building is in that line.
TARIFF_SOURCE = " (Tarif Şurasının 29.12.2024 tarixli 19 nömrəli qərarı, qeyri-əhali, «digər» qrupu, ƏDV ilə)"

# ---------------------------------------------------------------- palette: "Xəzər" light theme (web/app/globals.css)


def _hex(h: str) -> Color:
    return HexColor(h)


def _over_white(h: str, alpha: float) -> Color:
    """rgba(h, alpha) flattened onto white paper: printers and viewers get solid colours, no transparency."""
    c = HexColor(h)
    return Color(1 - alpha * (1 - c.red), 1 - alpha * (1 - c.green), 1 - alpha * (1 - c.blue))


INK = _hex("#08141a")
INK2 = _hex("#26383f")
INK3 = _hex("#47585e")
INK4 = _hex("#5d6c71")
LINE = _over_white("#08141a", 0.14)
LINE_STRONG = _over_white("#08141a", 0.30)
FOG = _hex("#e6eeee")  # sea fog
SURFACE = _hex("#f2f7f7")
BAND = _over_white("#08141a", 0.05)
MERCAN = _hex("#c8442f")  # waste only
MERCAN_SOFT = _over_white("#c8442f", 0.12)
MERCAN_FILL = _over_white("#c8442f", 0.38)
MERCAN_LINE = _over_white("#c8442f", 0.40)
OK = _hex("#1f7a55")  # savings
OK_SOFT = _over_white("#1f7a55", 0.12)
INFO = _hex("#22778b")
INFO_SOFT = _over_white("#22778b", 0.10)
SAND = _hex("#9a6b14")  # status "approved": never reads as waste
PEER = _over_white("#08141a", 0.38)

# ---------------------------------------------------------------- shared vocabulary (mirrors of web/lib/*.ts)

# web/lib/causes.ts: short titles of the e360/classify.py cause classes
CAUSE_TITLE = {
    "NONWORK_SETBACK": "Həftəsonu rejiminə keçmir",
    "HOLIDAY_NOT_SETBACK": "Bayram günü tam işləyir",
    "NIGHT_COOLING_ON": "Gecə soyutma işləyir",
    "NIGHT_HEATING_ON": "Gecə isitmə işləyir",
    "NIGHT_LEFT_ON": "Gecə avadanlıq açıq qalır",
    "EARLY_START": "Sistemlər tez işə düşür",
    "EVENING_OVERRUN": "Axşam gec sönür",
    "ALLDAY_ON": "Sutka boyu dayanmadan işləyir",
    "CHILLER_DEGRADATION": "Çillerin səmərəliliyi düşür",
    "CHILLER_FAULT": "Çillerin ayarı və ya nasazlığı",
    "CHANGEOVER_OVERLAP": "İsitmə və soyutma üst-üstə düşür",
    "PLUG_HEATERS": "Fərdi elektrik qızdırıcıları",
    "HEATING_OVERRUN": "İsitmə artıq işləyir",
    "ONE_OFF": "Birdəfəlik artım",
    "SPIKE": "Qısa pik",
    "BASELOAD_CREEP": "Baza yükü tədricən artır",
}

# web/lib/causes.ts STATUS (colours: confirmed sand, check aqua, dismissed grey)
STATUS = {
    "approved": ("Təsdiqlənib", SAND),
    "needs_check": ("Yoxlama lazımdır", INFO),
    "rejected": ("Rədd edilib", INK4),
    "pending": ("Baxılmayıb", INK3),
}

# web/lib/recurrence.ts: how likely the loss repeats next year if the root cause stays
RECUR_HIGH = {
    "NONWORK_SETBACK", "HOLIDAY_NOT_SETBACK", "NIGHT_LEFT_ON", "NIGHT_COOLING_ON", "NIGHT_HEATING_ON",
    "EARLY_START", "EVENING_OVERRUN", "ALLDAY_ON", "CHILLER_DEGRADATION",
}
RECUR_MEDIUM = {"CHANGEOVER_OVERLAP", "HEATING_OVERRUN", "PLUG_HEATERS", "CHILLER_FAULT"}
RECUR = {
    "high": (1.0, "yüksək", "qrafik/ayar və ya köhnəlmə: düzəldilənə qədər davam edir"),
    "medium": (0.6, "orta", "mövsümi: hər il həmin mövsümdə qayıda bilər"),
    "low": (0.0, "aşağı", "birdəfəlik hadisə"),
}

# Priority of a work order: expected cost next year if nothing is done, as a share of all findings' excess.
PRIORITY_RULE = ((0.10, "Yüksək", MERCAN), (0.03, "Orta", INK), (0.0, "Aşağı", INK3))

# Who does the check. The engineer approves every work order (sign-off on the printed page).
WHO = {
    "NONWORK_SETBACK": "BMS operatoru",
    "HOLIDAY_NOT_SETBACK": "BMS operatoru",
    "NIGHT_COOLING_ON": "HVAC texniki",
    "NIGHT_HEATING_ON": "İstilik sistemi texniki",
    "NIGHT_LEFT_ON": "BMS operatoru, elektrik",
    "EARLY_START": "BMS operatoru",
    "EVENING_OVERRUN": "BMS operatoru",
    "ALLDAY_ON": "BMS operatoru, HVAC texniki",
    "CHILLER_DEGRADATION": "HVAC texniki (çiller servisi)",
    "CHILLER_FAULT": "HVAC texniki (çiller idarəsi)",
    "CHANGEOVER_OVERLAP": "HVAC texniki, BMS operatoru",
    "PLUG_HEATERS": "Təsərrüfat xidməti, elektrik",
    "HEATING_OVERRUN": "İstilik sistemi texniki",
    "ONE_OFF": "Növbətçi mühəndis",
    "SPIKE": "Növbətçi mühəndis",
    "BASELOAD_CREEP": "Elektrik mühəndisi",
}

# web/components/Intervention.tsx: the four checks the intervention journal asks for
JOURNAL_CHECKS = ["Şərait", "Alt-sayğac", "BMS / iş jurnalı", "Yerində yoxlama"]

# web/app/savings/page.tsx PRESETS, one building, no fees: the low / base / high scenario of scenario_v4
PRESETS = [
    ("Ehtiyatlı", "Gec reaksiya, az tutulma", dict(delay_hours=24, capture_rate=0.3, chronic_share=0.3, rebound=0.15)),
    ("Əsas", "3 saatda reaksiya, yarısı tutulur", dict(delay_hours=3, capture_rate=0.5, chronic_share=0.5, rebound=0.1)),
    ("Güclü", "BMS ilə 1 saatda reaksiya", dict(delay_hours=1, capture_rate=0.75, chronic_share=0.7, rebound=0.05)),
]

# ml/README.md, "Held-out results" (deployed: day-part calibrator trained on synthetic + BDG2, 8 Dec 2026)
VALIDATION = dict(
    synth=dict(years=300, anomalies=935, recall=0.778, kwh_found=0.814, false_rows=3.26, cause_top1=0.934),
    bdg2=dict(buildings=65, years=325, anomalies=975, recall=0.550, kwh_found=0.552, false_rows=2.44, cause_top1=0.842),
    bdg2_pool=322,
    bdg2_hard=dict(spike=0.11, single_day=0.29, holiday=0.20),
)

OFF_DAY = "Qeyri-iş günü"
NONWORK = "qeyri-iş günü"
ALLDAY = "bütün gün"
MONTHS = ["yan", "fev", "mar", "apr", "may", "iyn", "iyl", "avq", "sen", "okt", "noy", "dek"]

# ---------------------------------------------------------------- fonts


@lru_cache(maxsize=1)
def _fonts() -> frozenset:
    """Register Lexend (Light/Regular/Medium) and the symbol fallback once; return Lexend's code points."""
    for name, file in [
        ("Lexend-Light", "Lexend-Light.ttf"),
        ("Lexend", "Lexend-Regular.ttf"),
        ("Lexend-Medium", "Lexend-Medium.ttf"),
        ("E360Sym", "DejaVuSans-Symbols.ttf"),
    ]:
        pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    pdfmetrics.registerFontFamily("Lexend", normal="Lexend", bold="Lexend-Medium", italic="Lexend", boldItalic="Lexend-Medium")
    pdfmetrics.registerFontFamily("Lexend-Light", normal="Lexend-Light", bold="Lexend-Medium", italic="Lexend-Light", boldItalic="Lexend-Medium")
    return frozenset(pdfmetrics.getFont("Lexend").face.charToGlyph)


def _sym_chars() -> frozenset:
    return frozenset(pdfmetrics.getFont("E360Sym").face.charToGlyph)


def _runs(text: str):
    """Split text into (font role, run): 'main' for Lexend, 'sym' for glyphs only the fallback has."""
    have = _fonts()
    sym = _sym_chars()
    out, cur, role = [], "", "main"
    for ch in text:
        r = "main" if (ord(ch) in have or ord(ch) not in sym) else "sym"
        if r != role and cur:
            out.append((role, cur))
            cur = ""
        role = r
        cur += ch
    if cur:
        out.append((role, cur))
    return out


def t(s) -> str:
    """Data text → Paragraph markup: escaped, with missing glyphs routed to the symbol font."""
    out = []
    for role, run in _runs(str(s)):
        run = escape(run)
        out.append(run if role == "main" else f'<font name="E360Sym">{run}</font>')
    return "".join(out)


def draw_text(c: Canvas, x, y, text, font="Lexend", size=8, color=INK, space=0.0, align="left"):
    """One line on the canvas with letter spacing and glyph fallback; returns its width."""
    parts = [("E360Sym" if role == "sym" else font, run) for role, run in _runs(text)]
    widths = [pdfmetrics.stringWidth(r, f, size) + space * len(r) for f, r in parts]
    total = sum(widths) - (space if text else 0)
    if align == "right":
        x -= total
    elif align == "center":
        x -= total / 2
    c.saveState()
    c.setFillColor(color)
    for (f, r), w in zip(parts, widths):
        tx = c.beginText(x, y)
        tx.setFont(f, size)
        tx.setCharSpace(space)
        tx.textOut(r)
        c.drawText(tx)
        x += w
    c.restoreState()
    return total


def text_width(text, font="Lexend", size=8, space=0.0):
    return sum(pdfmetrics.stringWidth(r, "E360Sym" if role == "sym" else font, size) + space * len(r) for role, r in _runs(text)) - (space if text else 0)


# ---------------------------------------------------------------- Azerbaijani formatting (web/lib/format.ts)

NBSP = " "  # a no-break space keeps 89 874 on one line


def num(v, digits=0) -> str:
    if v is None or not math.isfinite(float(v)):
        return "–"
    v = round(float(v), digits)
    s = f"{abs(v):,.{digits}f}".replace(",", " ").replace(".", ",").replace(" ", NBSP)
    return ("−" if v < 0 else "") + s


def kwh(v, digits=0) -> str:
    return f"{num(v, digits)}{NBSP}kVt·saat"


def azn(v, digits=0) -> str:
    return f"{num(v, digits)}{NBSP}AZN"


def pct(share, digits=1) -> str:
    return f"{num(100 * share, digits)}{NBSP}%"


IN_PART = {"gecə": "gecələr", "səhər tezdən": "səhər tezdən", "iş saatları": "iş saatlarında", "axşam": "axşamlar",
           "bütün gün": "bütün gün boyu", "qeyri-iş günü": "qeyri-iş günlərində"}


def az_cap(s: str) -> str:
    return (az_upper(s[0]) + s[1:]) if s else s


def az_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def az_text(s: str) -> str:
    """Decimal points of stored evidence/cause text → commas (30.0 °C → 30,0 °C). Dates such as 24.07 (two
    digits after the dot) and ISO dates are left alone; classify.py writes every decimal with one digit."""
    return re.sub(r"(?<![\d.,])(\d+)\.(\d)(?![\d.])", r"\1,\2", s)


def _d(v) -> date:
    return v if isinstance(v, date) and not isinstance(v, datetime) else date.fromisoformat(str(v)[:10])


def day(v, year=False) -> str:
    d = _d(v)
    return f"{d.day}{NBSP}{MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")


def period(start, end) -> str:
    a, b = _d(start), _d(end)
    if (a.month, a.day, b.month, b.day) == (1, 1, 12, 31) and a.year == b.year:
        return f"bütün {a.year}"
    if a == b:
        return day(a, True)
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day}–{b.day}{NBSP}{MONTHS[a.month - 1]} {a.year}"
    if a.year == b.year:
        return f"{day(a)} – {day(b)} {b.year}"
    return f"{day(a, True)} – {day(b, True)}"


def stamp(iso: str | None) -> str:
    if not iso:
        return "–"
    try:
        dt = datetime.fromisoformat(str(iso))
    except ValueError:
        return str(iso)[:16]
    if dt.tzinfo:
        dt = dt.astimezone(BAKU)
    return f"{day(dt.date(), True)}, {dt:%H:%M}"


def ordinal(n: int) -> str:
    k = int(round(n))
    last, tens = k % 10, (k // 10) % 10
    if last:
        s = {1: "ci", 2: "ci", 3: "cü", 4: "cü", 5: "ci", 6: "cı", 7: "ci", 8: "ci", 9: "cu"}[last]
    elif k % 100 == 0:
        s = "cü"
    else:
        s = {1: "cu", 2: "ci", 3: "cu", 4: "cı", 5: "ci", 6: "cı", 7: "ci", 8: "ci", 9: "cı"}[tens]
    return f"{k}-{s}"


def clip(s: str, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


def cause_title(e: dict) -> str:
    return CAUSE_TITLE.get(e.get("cause_class") or "", "") or (e.get("cause") or "Gözləniləndən artıq sərfiyyat").split(".")[0]


def status_of(e: dict) -> str:
    return ((e.get("decision") or {}).get("status")) or "pending"


def recurrence(e: dict) -> str:
    chronic = e.get("kind") == "nonwork_uplift" or (str(e["start_date"])[5:10] == "01-01" and str(e["end_date"])[5:10] == "12-31")
    if chronic or e.get("cause_class") in RECUR_HIGH:
        return "high"
    return "medium" if e.get("cause_class") in RECUR_MEDIUM else "low"


# ---------------------------------------------------------------- the logo (brand/ SVG drawn as vectors)

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def _matrix(spec: str | None) -> np.ndarray:
    m = np.eye(3)
    for op, args in re.findall(r"(\w+)\s*\(([^)]*)\)", spec or ""):
        v = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if op == "translate":
            step = np.array([[1, 0, v[0]], [0, 1, v[1] if len(v) > 1 else 0], [0, 0, 1]])
        elif op == "scale":
            step = np.diag([v[0], v[1] if len(v) > 1 else v[0], 1])
        elif op == "matrix":
            step = np.array([[v[0], v[2], v[4]], [v[1], v[3], v[5]], [0, 0, 1]])
        else:
            continue
        m = m @ step
    return m


def _path_ops(d: str, m: np.ndarray) -> list:
    """SVG path data (absolute and relative M L H V C S Q T Z) → absolute ops, cubic curves only."""
    tok = _TOKEN.findall(d)
    i, cmd, ops = 0, None, []
    x = y = sx = sy = 0.0
    last_c = last_q = None

    def P(px, py):
        return float(m[0, 0] * px + m[0, 1] * py + m[0, 2]), float(m[1, 0] * px + m[1, 1] * py + m[1, 2])

    def nums(k):
        nonlocal i
        v = [float(z) for z in tok[i : i + k]]
        i += k
        return v

    while i < len(tok):
        if tok[i].isalpha():
            cmd = tok[i]
            i += 1
            if cmd in "Zz":
                ops.append(("Z",))
                x, y = sx, sy
                last_c = last_q = None
                continue
        rel = cmd.islower()
        c = cmd.upper()
        if c == "M":
            dx, dy = nums(2)
            x, y = (x + dx, y + dy) if rel else (dx, dy)
            sx, sy = x, y
            ops.append(("M", *P(x, y)))
            cmd = "l" if rel else "L"  # further pairs are line-tos
            last_c = last_q = None
        elif c in "LHV":
            if c == "L":
                dx, dy = nums(2)
                x, y = (x + dx, y + dy) if rel else (dx, dy)
            elif c == "H":
                (dx,) = nums(1)
                x = x + dx if rel else dx
            else:
                (dy,) = nums(1)
                y = y + dy if rel else dy
            ops.append(("L", *P(x, y)))
            last_c = last_q = None
        elif c in "CS":
            if c == "C":
                x1, y1, x2, y2, ex, ey = nums(6)
                if rel:
                    x1, y1, x2, y2, ex, ey = x + x1, y + y1, x + x2, y + y2, x + ex, y + ey
            else:
                x2, y2, ex, ey = nums(4)
                if rel:
                    x2, y2, ex, ey = x + x2, y + y2, x + ex, y + ey
                x1, y1 = (2 * x - last_c[0], 2 * y - last_c[1]) if last_c else (x, y)
            ops.append(("C", *P(x1, y1), *P(x2, y2), *P(ex, ey)))
            last_c, last_q = (x2, y2), None
            x, y = ex, ey
        elif c in "QT":
            if c == "Q":
                qx, qy, ex, ey = nums(4)
                if rel:
                    qx, qy, ex, ey = x + qx, y + qy, x + ex, y + ey
            else:
                ex, ey = nums(2)
                if rel:
                    ex, ey = x + ex, y + ey
                qx, qy = (2 * x - last_q[0], 2 * y - last_q[1]) if last_q else (x, y)
            c1 = (x + 2 / 3 * (qx - x), y + 2 / 3 * (qy - y))
            c2 = (ex + 2 / 3 * (qx - ex), ey + 2 / 3 * (qy - ey))
            ops.append(("C", *P(*c1), *P(*c2), *P(ex, ey)))
            last_q, last_c = (qx, qy), None
            x, y = ex, ey
        else:  # pragma: no cover - arcs are not used by the brand files
            raise ValueError(f"SVG command {cmd} not supported")
    return ops


@lru_cache(maxsize=1)
def _logo():
    """(width, height, [(fill, ops)]) of the wordmark in viewBox units, or None if brand/ is not shipped."""
    try:
        root = ET.parse(LOGO).getroot()
    except (OSError, ET.ParseError):
        return None
    vb = [float(v) for v in root.get("viewBox").split()]
    shapes = []

    def walk(el, m, fill):
        tag = el.tag.rsplit("}", 1)[-1]
        m = m @ _matrix(el.get("transform"))
        fill = el.get("fill", fill)
        if tag == "path" and el.get("d"):
            shapes.append((fill, _path_ops(el.get("d"), m)))
        for ch in el:
            walk(ch, m, fill)

    walk(root, np.eye(3), "#000000")
    return vb[2], vb[3], shapes


def draw_logo(c: Canvas, x, y, height):
    """Wordmark with its bottom-left corner at (x, y); returns the drawn width."""
    logo = _logo()
    if not logo:
        return draw_text(c, x, y + height * 0.15, "Energy360", "Lexend-Light", height * 0.9, INK)
    w, h, shapes = logo
    s = height / h
    c.saveState()
    for fill, ops in shapes:
        c.setFillColor(HexColor(fill))
        p = c.beginPath()
        for op in ops:
            if op[0] == "M":
                p.moveTo(x + op[1] * s, y + (h - op[2]) * s)
            elif op[0] == "L":
                p.lineTo(x + op[1] * s, y + (h - op[2]) * s)
            elif op[0] == "C":
                p.curveTo(*[x + v * s if k % 2 == 0 else y + (h - v) * s for k, v in enumerate(op[1:])])
            else:
                p.close()
        c.drawPath(p, stroke=0, fill=1, fillMode=FILL_NON_ZERO)
    c.restoreState()
    return w * s


# ---------------------------------------------------------------- styles

PAGE_W, PAGE_H = A4
M_L = M_R = 54
M_TOP = 70
M_BOT = 54
CW = PAGE_W - M_L - M_R


TEXT_SCALE = 0.9
DISPLAY = {"h1", "h2", "numeral", "numeral_s", "title"}


def _styles():
    _fonts()
    S = {}

    def add(name, **kw):
        base = dict(fontName="Lexend", fontSize=9.2, leading=13.4, textColor=INK2, spaceBefore=0, spaceAfter=0)
        base.update(kw)
        if name not in DISPLAY:  # Lexend runs ~15 % wider than League Spartan was: text sizes scaled to keep the layout
            base["fontSize"] = round(base["fontSize"] * TEXT_SCALE, 2)
            base["leading"] = round(base["leading"] * (TEXT_SCALE + 1) / 2, 2)
        S[name] = ParagraphStyle(name, **base)

    add("body")
    add("lead", fontName="Lexend-Light", fontSize=12.5, leading=18, textColor=INK2)
    add("h1", fontName="Lexend", fontSize=25, leading=29, textColor=INK)
    add("h2", fontName="Lexend", fontSize=16, leading=20, textColor=INK)
    add("h3", fontName="Lexend-Medium", fontSize=9.6, leading=13, textColor=INK)
    add("small", fontSize=7.9, leading=11, textColor=INK3)
    add("tiny", fontSize=7, leading=9.4, textColor=INK4)
    add("cell", fontSize=7.5, leading=10, textColor=INK2)
    add("cell_r", fontSize=7.5, leading=10, textColor=INK2, alignment=TA_RIGHT)
    add("cell_h", fontName="Lexend-Medium", fontSize=7, leading=9, textColor=INK3)
    add("cell_hr", fontName="Lexend-Medium", fontSize=7, leading=9, textColor=INK3, alignment=TA_RIGHT)
    add("numeral", fontName="Lexend", fontSize=24, leading=26, textColor=INK)
    add("numeral_s", fontName="Lexend", fontSize=17, leading=19, textColor=INK)
    add("unit", fontSize=7.2, leading=9, textColor=INK4)
    add("step", fontSize=8.8, leading=12.4, textColor=INK2)
    add("title", fontName="Lexend", fontSize=21, leading=24, textColor=INK)
    return S


# ---------------------------------------------------------------- flowables


class Table(_Table):
    """reportlab's Table, with Lexend as the cell font (empty string cells would pull in Helvetica)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), "Lexend")]))



class Eyebrow(Flowable):
    """Small spaced capitals: they name a thing, nothing more."""

    def __init__(self, text, color=INK4, size=6.8, space_after=5, align="left"):
        super().__init__()
        self.text, self.color, self.size, self.after, self.align = az_upper(text), color, size, space_after, align

    def wrap(self, aw, ah):
        self.width = aw
        return aw, self.size * 1.25 + self.after

    def draw(self):
        space = self.size * 0.22
        while space > 0.2 and text_width(self.text, "Lexend", self.size, space) > self.width:
            space -= 0.2
        x = {"left": 0, "right": self.width, "center": self.width / 2}[self.align]
        draw_text(self.canv, x, self.after + self.size * 0.2, self.text, "Lexend", self.size, self.color, space, self.align)


class Rule(Flowable):
    def __init__(self, color=LINE, width=0.6, before=0, after=0):
        super().__init__()
        self.color, self.lw, self.before, self.after = color, width, before, after

    def wrap(self, aw, ah):
        self.width = aw
        return aw, self.before + self.after + self.lw

    def draw(self):
        c = self.canv
        c.setStrokeColor(self.color)
        c.setLineWidth(self.lw)
        c.line(0, self.after, self.width, self.after)


class Anchor(Flowable):
    """PDF outline entry + link target at this point of the story."""

    def __init__(self, key, title, level=0):
        super().__init__()
        self.key, self.title, self.level = key, title, level

    def wrap(self, aw, ah):
        return 0, 0

    def draw(self):
        self.canv.bookmarkPage(self.key, fit="XYZ", top=self.canv._pagesize[1])
        self.canv.addOutlineEntry(self.title, self.key, level=self.level)


class Meter(Flowable):
    """Hairline + 3 pt fill (the app's meters)."""

    def __init__(self, share, color=MERCAN, width=None, height=3):
        super().__init__()
        self.share, self.color, self.w, self.h = max(0.0, min(1.0, share)), color, width, height

    def wrap(self, aw, ah):
        self.width = self.w or aw
        return self.width, self.h + 1

    def draw(self):
        c = self.canv
        c.setFillColor(LINE)
        c.rect(0, 0.5, self.width, self.h, stroke=0, fill=1)
        if self.share > 0:
            c.setFillColor(self.color)
            c.rect(0, 0.5, max(self.width * self.share, 0.8), self.h, stroke=0, fill=1)


class Box(Flowable):
    """Empty checkbox, drawn (Lexend has no ballot box glyph)."""

    def __init__(self, size=7.5, color=INK3, checked=False):
        super().__init__()
        self.s, self.color, self.checked = size, color, checked

    def wrap(self, aw, ah):
        return self.s, self.s + 3

    def draw(self):
        c = self.canv
        c.setStrokeColor(self.color)
        c.setLineWidth(0.7)
        c.rect(0, 2.4, self.s, self.s, stroke=1, fill=0)


class WriteLine(Flowable):
    """A labelled line to write on."""

    def __init__(self, label="", height=18, label_w=0):
        super().__init__()
        self.label, self.h, self.label_w = label, height, label_w

    def wrap(self, aw, ah):
        self.width = aw
        return aw, self.h

    def draw(self):
        c = self.canv
        x0 = 0
        if self.label:
            w = draw_text(c, 0, 3, self.label, "Lexend", 7.4, INK3)
            x0 = max(self.label_w, w + 6)
        c.setStrokeColor(LINE_STRONG)
        c.setLineWidth(0.5)
        c.line(x0, 2, self.width, 2)


def _nice_step(span, target=4):
    raw = span / max(target, 1)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _top(peak, step):
    top = math.ceil(peak / step) * step
    return top + step if peak > 0.97 * top else top


class SeriesChart(Flowable):
    """Actual (ink) vs expected (dashed) with the finding's excess filled in mərcan; vector only.

    x: day positions (float days since x0), values per point; `band` = (from, to) in the same units,
    shaded as the finding's period; `fill_mask` = points that belong to the finding."""

    def __init__(self, x, actual, expected, fill_mask, band, ticks, unit, width=CW, height=128, step=False):
        super().__init__()
        self.x, self.a, self.e, self.m = np.asarray(x, float), np.asarray(actual, float), np.asarray(expected, float), np.asarray(fill_mask, bool)
        self.band, self.ticks, self.unit, self.w, self.h, self.step = band, ticks, unit, width, height, step

    def wrap(self, aw, ah):
        self.width = min(self.w, aw)
        return self.width, self.h

    def draw(self):
        c = self.canv
        gx, gb, top = 30, 14, 12  # left gutter, bottom gutter, legend strip
        W, H = self.width - gx, self.h - gb - top
        lo_x, hi_x = float(self.x.min()), float(self.x.max()) + (1 if self.step else 0)
        hi_y = max(float(np.nanmax(self.a)), float(np.nanmax(self.e)), 1e-9)
        stepv = _nice_step(hi_y, 4)
        hi_y = _top(hi_y, stepv)
        X = lambda v: gx + (v - lo_x) / max(hi_x - lo_x, 1e-9) * W  # noqa: E731
        Y = lambda v: gb + v / hi_y * H  # noqa: E731
        # finding period
        b0, b1 = max(self.band[0], lo_x), min(self.band[1], hi_x)
        if b1 > b0:
            c.setFillColor(BAND)
            c.rect(X(b0), gb, X(b1) - X(b0), H, stroke=0, fill=1)
        # grid
        c.setLineWidth(0.4)
        v = 0.0
        while v <= hi_y + 1e-9:
            c.setStrokeColor(LINE if v else LINE_STRONG)
            c.line(gx, Y(v), gx + W, Y(v))
            draw_text(c, gx - 4, Y(v) - 2.2, num(v), "Lexend", 6.3, INK4, align="right")
            v += stepv
        draw_text(c, 0, gb + H + 3.5, self.unit, "Lexend", 6.3, INK4)
        for pos, label in self.ticks:
            if lo_x <= pos <= hi_x:
                c.setStrokeColor(LINE_STRONG)
                c.line(X(pos), gb, X(pos), gb - 2.5)
                draw_text(c, X(pos), gb - 9.5, label, "Lexend", 6.3, INK4, align="center")
        xs = self.x + (0.5 if self.step else 0)
        # excess fill: contiguous runs of finding points where actual > expected
        over = self.m & (self.a > self.e)
        c.setFillColor(MERCAN_FILL)
        i, n = 0, len(xs)
        while i < n:
            if not over[i]:
                i += 1
                continue
            j = i
            while j + 1 < n and over[j + 1]:
                j += 1
            p = c.beginPath()
            p.moveTo(X(xs[i]), Y(self.e[i]))
            for k in range(i, j + 1):
                p.lineTo(X(xs[k]), Y(self.a[k]))
            for k in range(j, i - 1, -1):
                p.lineTo(X(xs[k]), Y(self.e[k]))
            p.close()
            c.drawPath(p, stroke=0, fill=1)
            i = j + 1

        def line(vals, color, width, dash=None):
            c.saveState()
            c.setStrokeColor(color)
            c.setLineWidth(width)
            c.setLineJoin(1)
            if dash:
                c.setDash(*dash)
            p = c.beginPath()
            p.moveTo(X(xs[0]), Y(vals[0]))
            for k in range(1, n):
                p.lineTo(X(xs[k]), Y(vals[k]))
            c.drawPath(p, stroke=1, fill=0)
            c.restoreState()

        line(self.e, INK3, 0.6, (2.2, 1.6))
        line(self.a, INK, 0.55)
        # legend (top right)
        x = self.width
        y = gb + H + 3.5
        for label, kind in (("Artıq", "fill"), ("Gözlənilən", "dash"), ("Faktiki", "line")):
            x -= text_width(label, "Lexend", 6.6)
            draw_text(c, x, y, label, "Lexend", 6.6, INK3)
            x -= 15
            c.saveState()
            if kind == "fill":
                c.setFillColor(MERCAN_FILL)
                c.rect(x, y - 0.5, 11, 5.5, stroke=0, fill=1)
            else:
                c.setStrokeColor(INK3 if kind == "dash" else INK)
                c.setLineWidth(0.8)
                if kind == "dash":
                    c.setDash(2.2, 1.6)
                c.line(x, y + 2.2, x + 11, y + 2.2)
            c.restoreState()
            x -= 10


class Bars(Flowable):
    """Monthly excess bars (the chronic non-working-day finding: its expectation absorbs the uplift)."""

    def __init__(self, labels, values, unit, width=CW, height=120):
        super().__init__()
        self.labels, self.values, self.unit, self.w, self.h = labels, np.asarray(values, float), unit, width, height

    def wrap(self, aw, ah):
        self.width = min(self.w, aw)
        return self.width, self.h

    def draw(self):
        c = self.canv
        gx, gb, top = 30, 14, 12
        W, H = self.width - gx, self.h - gb - top
        hi = max(float(self.values.max()) if len(self.values) else 1, 1e-9)
        stepv = _nice_step(hi, 4)
        hi = _top(hi * 1.08, stepv)
        Y = lambda v: gb + v / hi * H  # noqa: E731
        c.setLineWidth(0.4)
        v = 0.0
        while v <= hi + 1e-9:
            c.setStrokeColor(LINE if v else LINE_STRONG)
            c.line(gx, Y(v), gx + W, Y(v))
            draw_text(c, gx - 4, Y(v) - 2.2, num(v), "Lexend", 6.3, INK4, align="right")
            v += stepv
        draw_text(c, 0, gb + H + 3.5, self.unit, "Lexend", 6.3, INK4)
        n = len(self.values)
        slot = W / max(n, 1)
        for k, (lab, val) in enumerate(zip(self.labels, self.values)):
            x = gx + k * slot + slot * 0.22
            c.setFillColor(MERCAN)
            c.rect(x, gb, slot * 0.56, max(Y(val) - gb, 0.3), stroke=0, fill=1)
            draw_text(c, x + slot * 0.28, gb - 9.5, lab, "Lexend", 6.3, INK4, align="center")
            draw_text(c, x + slot * 0.28, Y(val) + 2.5, num(val), "Lexend", 6, INK3, align="center")


class PeerStrip(Flowable):
    """The finding's peak hour (mərcan diamond) against the matched normal hours (dots) and their median."""

    def __init__(self, peers, ref, width=None, height=34):
        super().__init__()
        self.peers, self.ref, self.w, self.h = sorted(peers), ref, width, height

    def wrap(self, aw, ah):
        self.width = self.w or aw
        return self.width, self.h

    def draw(self):
        c = self.canv
        vals = self.peers + [self.ref]
        lo, hi = min(vals) * 0.95, max(vals) * 1.03
        X = lambda v: 4 + (v - lo) / max(hi - lo, 1e-9) * (self.width - 8)  # noqa: E731
        y = self.h - 12
        c.setStrokeColor(LINE_STRONG)
        c.setLineWidth(0.5)
        c.line(0, y, self.width, y)
        c.setFillColor(PEER)
        for v in self.peers:
            c.circle(X(v), y, 1.9, stroke=0, fill=1)
        med = self.peers[len(self.peers) // 2]
        c.setStrokeColor(INK)
        c.setLineWidth(0.9)
        c.line(X(med), y - 6, X(med), y + 6)
        c.saveState()
        c.translate(X(self.ref), y)
        c.rotate(45)
        c.setFillColor(MERCAN)
        c.rect(-3, -3, 6, 6, stroke=0, fill=1)
        c.restoreState()
        draw_text(c, 0, 1.5, f"normal saatlar · median {num(med, 1)}", "Lexend", 6.6, INK3)
        draw_text(c, self.width, 1.5, f"bu tapıntı · {num(self.ref, 1)}", "Lexend", 6.6, MERCAN, align="right")


class Facade(Flowable):
    """The year as a lit facade (web/components/Facade.tsx, light theme, flattened for print):
    columns = weeks, rows = hours; darker = more energy; mərcan = finding hours above the expectation."""

    def __init__(self, f: dict, live: list, width=CW, height=150):
        super().__init__()
        self.f, self.live, self.w, self.h = f, live, width, height

    def wrap(self, aw, ah):
        self.width = min(self.w, aw)
        return self.width, self.h

    def draw(self):
        c, f = self.canv, self.f
        n_days = len(f["days"])
        weeks = max(1, min(52, math.ceil(n_days / 7)))
        di = f["day_idx"]
        w = np.minimum(di // 7, weeks - 1)
        k = w * 24 + f["hour"]
        A = np.bincount(k, f["actual"], weeks * 24)
        B = np.bincount(k, f["expected"], weeks * 24)
        N = np.bincount(k, None, weeks * 24)
        over = np.clip(f["actual"] - f["expected"], 0, None)
        inside = np.zeros(len(over), bool)
        for e in self.live:
            inside |= episode_mask(f, e)
        X = np.bincount(k, np.where(inside, over, 0), weeks * 24)
        mean = np.divide(A, N, out=np.zeros_like(A), where=N > 0)
        mx = max(mean.max(), 1e-9)
        gl, gb = 18, 13
        gap = 1.0
        cw = (self.width - gl - gap * (weeks - 1)) / weeks
        ch = (self.h - gb - gap * 23) / 24
        lit = HexColor("#0b2834")
        for wk in range(weeks):
            for h in range(24):
                kk = wk * 24 + h
                if not N[kk]:
                    continue
                lvl = (mean[kk] / mx) ** 1.35
                a = 0.05 + 0.42 * lvl
                col = Color(1 - a * (1 - lit.red), 1 - a * (1 - lit.green), 1 - a * (1 - lit.blue))
                waste = X[kk] / B[kk] if B[kk] > 0 else 0
                if waste > 0.04:
                    al = min(1.0, 0.45 + 0.55 * min(1.0, waste / 0.35))
                    col = Color(
                        col.red * (1 - al) + MERCAN.red * al,
                        col.green * (1 - al) + MERCAN.green * al,
                        col.blue * (1 - al) + MERCAN.blue * al,
                    )
                c.setFillColor(col)
                x = gl + wk * (cw + gap)
                y = self.h - (h + 1) * ch - h * gap
                c.rect(x, y, cw, ch, stroke=0, fill=1)
        for h in (0, 6, 12, 18):
            y = self.h - (h + 1) * ch - h * gap
            draw_text(c, 0, y + ch / 2 - 2.2, f"{h:02d}", "Lexend", 6.2, INK4)
        first = f["days"][0]
        for m in range(12):
            d0 = np.datetime64(f"{first.astype(object).year:04d}-{m + 1:02d}-01")
            idx = int((d0 - first).astype(int))
            if 0 <= idx < n_days:
                wk = min(idx // 7, weeks - 1)
                draw_text(c, gl + wk * (cw + gap), 1, az_upper(MONTHS[m]), "Lexend", 6.2, INK4, space=0.8)


# ---------------------------------------------------------------- data: the stored series as arrays


def frame(a: dict) -> dict:
    s = a.get("series") or []
    ts = np.array([r["timestamp"][:19] for r in s], dtype="datetime64[s]").astype("datetime64[h]")
    days_h = ts.astype("datetime64[D]")
    hour = (ts - days_h.astype("datetime64[h]")).astype(int)
    regime = np.array([r.get("regime", "") for r in s])
    days, day_idx = np.unique(days_h, return_inverse=True)
    off_day = np.ones(len(days), bool)
    np.logical_and.at(off_day, day_idx, regime == OFF_DAY)
    part = np.select([(hour >= 23) | (hour < 5), hour < 8, hour < 18], ["gecə", "səhər tezdən", "iş saatları"], "axşam")
    return dict(
        ts=ts,
        date=days_h,
        hour=hour,
        days=days,
        day_idx=day_idx,
        work=~off_day[day_idx],
        part=part,
        actual=np.array([float(r["actual"]) for r in s]),
        expected=np.array([float(r["baseline"]) for r in s]),
        observed=np.array([bool(r.get("meter_observed", True)) for r in s]),
    )


def episode_mask(f: dict, e: dict) -> np.ndarray:
    """Hours of a finding, the same rule as backend.forecast.episode_mask (dates, day-part, work/non-work)."""
    rng = (f["date"] >= np.datetime64(str(e["start_date"])[:10])) & (f["date"] <= np.datetime64(str(e["end_date"])[:10]))
    part = e.get("part_of_day")
    if e.get("kind") == "nonwork_uplift" or part == NONWORK:
        return rng & ~f["work"]
    if part == ALLDAY:
        return rng
    return rng & f["work"] & (f["part"] == part)


def _chart(f: dict, e: dict, width=CW, height=128):
    """Chart for one finding: hourly around short periods, daily for long ones, monthly bars for the chronic
    non-working-day uplift (its hourly expectation is fitted on non-working days and absorbs the uplift)."""
    if not len(f["ts"]):
        return None, ""
    if e.get("kind") == "nonwork_uplift":
        monthly = e.get("monthly_kwh") or {}
        keys = sorted(monthly)
        if not keys:
            return None, ""
        labels = [MONTHS[int(k[5:7]) - 1] for k in keys]
        return Bars(labels, [monthly[k] for k in keys], "kVt·saat", width, height), "Aylar üzrə artıq sərf"
    s, en = np.datetime64(str(e["start_date"])[:10]), np.datetime64(str(e["end_date"])[:10])
    span = int((en - s).astype(int)) + 1
    mask = episode_mask(f, e)
    d0 = f["days"][0]
    if span <= 45:
        pad = max(2, round(span * 0.15))
        lo, hi = s - np.timedelta64(pad, "D"), en + np.timedelta64(pad, "D")
        sel = (f["date"] >= lo) & (f["date"] <= hi)
        x = (f["ts"][sel] - d0.astype("datetime64[h]")).astype(float) / 24
        days_in = np.unique(f["date"][sel])
        every = max(1, math.ceil(len(days_in) / 9))
        ticks = [(float((d - d0).astype(int)), day(d.astype(object))) for d in days_in[::every]]
        chart = SeriesChart(
            x, f["actual"][sel], f["expected"][sel], mask[sel],
            (float((s - d0).astype(int)), float((en - d0).astype(int)) + 1), ticks, "kVt·saat / saat", width, height,
        )
        return chart, "Faktiki və gözlənilən sərf · saatlıq"
    # long finding: daily sums of its own hours
    di = f["day_idx"][mask]
    days_sel = np.unique(di)
    a = np.bincount(di, f["actual"][mask], len(f["days"]))[days_sel]
    ex = np.bincount(di, f["expected"][mask], len(f["days"]))[days_sel]
    x = days_sel.astype(float)
    months = [(float(i), MONTHS[f["days"][i].astype(object).month - 1]) for i in days_sel if f["days"][i].astype(object).day == 1]
    chart = SeriesChart(x, a, ex, np.ones(len(x), bool), (x.min(), x.max() + 1), months or [(x[0], day(f["days"][days_sel[0]].astype(object)))], "kVt·saat / gün", width, height, step=True)
    return chart, "Faktiki və gözlənilən sərf · gündəlik, tapıntının saatları"


# ---------------------------------------------------------------- evidence in plain words

_RUN = re.compile(r"Orta (?P<act>\d+) vs gözlənilən (?P<exp>\d+) kVt·saat/saat \((?P<days>\d+) gün, orta T (?P<t>-?[\d.,]+) °C, z=(?P<z>\d+)\)")
_TWIN = re.compile(r"eyni temperaturda (?P<n>\d+) normal gün \((?P<span>[^)]*)\): (?P<k>\d+) kVt·saat/saat")
_RAMP = re.compile(r"(?P<r>\d+(?:[.,]\d+)?) dəfə artır")
_NONWORK = re.compile(r"Qeyri-iş günü orta (?P<act>\d+) kVt·saat/saat vs eyni temperaturda iş günü gecəsi (?P<exp>\d+); \+(?P<up>[\d.,]+) kVt·saat/saat, (?P<days>\d+) qeyri-iş günü")
_SHOULDER = re.compile(r"İş günü (?P<hours>.+?) saatlarında .*?\+(?P<up>[\d.,]+) kVt·saat/saat \((?P<days>\d+) gün\)")
_SPIKE = re.compile(r"(?P<date>\d{4}-\d\d-\d\d) (?P<h>\d\d):00, (?P<n>\d+) saat: (?P<act>\d+) vs gözlənilən (?P<exp>\d+) kVt·saat \(z=(?P<z>\d+)\)")


def _f(v: str) -> float:
    """The engine writes decimals with a comma (30,0 °C); older stored analyses used a point."""
    return float(v.replace(",", "."))


def _span_text(span: str) -> str:
    """'24.07–15.08' (dd.mm from classify._twin_days) → '24 iyl – 15 avq'."""
    def one(s):
        m = re.fullmatch(r"(\d\d)\.(\d\d)", s.strip())
        return f"{int(m[1])}{NBSP}{MONTHS[int(m[2]) - 1]}" if m else s

    return " – ".join(one(p) for p in span.split("–"))


def _peers(e: dict):
    """(reference hour, matched normal hours' kWh) when they support the finding, else (None, [])."""
    ref, peers = e.get("reference_hour"), [float(p["actual"]) for p in e.get("peer_hours") or []]
    if not ref or not peers or e.get("kind") == "nonwork_uplift":
        return None, []
    if float(ref["actual"]) <= sorted(peers)[len(peers) // 2]:
        return None, []
    return ref, peers


def plain_evidence(e: dict) -> list[str]:
    """The stored evidence (classify.py's sentence) and the matched hours, told in plain words. Markup."""
    ev = e.get("evidence") or ""
    out = []
    part = e.get("part_of_day") or ""
    if m := _RUN.search(ev):
        act, exp = int(m["act"]), int(m["exp"])
        where = f"{IN_PART[part]} " if part in IN_PART else ""
        out.append(
            f"Bu dövrün {m['days']} günündə {t(where)}bina saatda orta hesabla <b>{num(act)}{NBSP}kVt·saat</b> işlədib; "
            f"eyni hava və doluluq üçün gözlənilən {num(exp)} idi: hər saat {num(act - exp)} kVt·saat "
            f"({pct((act - exp) / exp, 0) if exp else '–'}) artıq. Orta xarici temperatur {num(_f(m['t']), 1)}{NBSP}°C."
        )
        if tw := _TWIN.search(ev):
            k = int(tw["k"])
            tail = " Deməli, artımı hava izah etmir." if k < act else ""
            out.append(
                f"Eyni temperaturlu {tw['n']} adi gündə ({t(_span_text(tw['span']))}) bina saatda {num(k)}{NBSP}kVt·saat işlədib.{tail}"
            )
        if r := _RAMP.search(ev):
            out.append(f"Artıq sərf dövr ərzində {num(_f(r['r']), 1)} dəfə artıb: problem öz-özünə keçmir.")
    elif m := _NONWORK.search(ev):
        out.append(
            f"Qeyri-iş günlərində bina saatda orta <b>{num(int(m['act']))}{NBSP}kVt·saat</b> işlədib; eyni temperaturda iş günü "
            f"gecəsi isə {num(int(m['exp']))} (bina hər iki halda demək olar boşdur). Fərq hər saat +{num(_f(m['up']), 1)}{NBSP}kVt·saat, "
            f"{m['days']} qeyri-iş günü boyunca."
        )
    elif m := _SHOULDER.search(ev):
        out.append(
            f"İş günləri {t(m['hours'])} saatlarında binada demək olar heç kim yoxdur, amma sərf eyni günün gecəsindən hər saat "
            f"+{num(_f(m['up']), 1)}{NBSP}kVt·saat yüksəkdir ({m['days']} gün)."
        )
    elif m := _SPIKE.search(ev):
        out.append(
            f"{day(m['date'], True)}, {m['h']}:00-dan {m['n']} saat: sərf {num(int(m['act']))}{NBSP}kVt·saat, gözlənilən {num(int(m['exp']))}."
        )
    else:
        out.append(t(az_text(ev)))
    ref, peers = _peers(e)
    if ref:
        med = sorted(peers)[len(peers) // 2]
        out.append(
            f"Ən yüksək saat {day(ref['timestamp'], True)}, {ref['timestamp'][11:16]}: {num(ref['actual'], 1)}{NBSP}kVt·saat. "
            f"Eyni saatda, oxşar hava və doluluqda {len(peers)} normal saatın medianı {num(med, 1)}{NBSP}kVt·saat."
        )
    c = e.get("crosscheck")
    if c:
        verdict = ("İki üsul uyğun gəlir." if c["agree"] else
                   "Oxşar saat azdır: həcmi yerində yoxlayın." if c["reason"] == "coverage" else
                   "İki üsul fərqli nəticə verir: həcmi yerində yoxlayın.")
        out.append(f"İkinci yoxlama, modelsiz: oxşar normal saatlarla müqayisə təxminən {num(c['kwh'], 0)}{NBSP}kVt·saat "
                   f"artıq sərf verir (model: {num(c['model_kwh'], 0)}). {verdict}")
    z = e.get("signal_z")
    if z is not None and e.get("confidence"):
        out.append(f"Etibarlılıq: {t(e['confidence'])} (siqnalın gücü {num(z, 0)}).")
    return out


# ---------------------------------------------------------------- the analysis, prepared once


def _scenarios(a: dict, tariff: float):
    cache = a.get("cache")
    if not cache:
        return None
    if str(ROOT) not in sys.path:  # simulation imports scenario.py from the repo root, as backend.analysis does
        sys.path.insert(0, str(ROOT))
    try:
        from .simulation import simulate
    except ImportError:
        return None
    out = []
    for label, hint, o in PRESETS:
        p = SimpleNamespace(**o, tariff=None, commercial_mode="portfolio", building_count=1, annual_license_azn=0.0,
                            integration_cost_per_building_azn=0.0, esco_share=0.0)
        r = simulate(cache, p, tariff)
        out.append(dict(label=label, hint=hint, opts=o, kwh=float(r["annual_kwh_per_building"]), azn=float(r["gross_azn"])))
    return out


def _official_rows(live: list[dict]):
    """The export's rows: backend.main export / exporter.prepare_export_rows (rejected out, renumbered, ≤ 25)."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        from exporter import prepare_export_rows

        return prepare_export_rows(live, include_rejected=False)
    except ImportError:  # pragma: no cover - exporter ships with the repo
        return [
            SimpleNamespace(row_no=i, start_date=_d(e["start_date"]), end_date=_d(e["end_date"]), part_of_day=e["part_of_day"],
                            excess_kwh=round(float(e["excess_kwh"]), 2), cause=e.get("cause", ""), evidence=e.get("evidence", ""))
            for i, e in enumerate(live[:25], 1)
        ]


def prepare(a: dict, building: dict | None = None, early_warning: dict | None = None) -> SimpleNamespace:
    b = dict(a.get("building") or {})
    b.update(building or {})
    tariff = float(b.get("tariff") or DEFAULT_TARIFF)
    f = frame(a)
    episodes = list(a.get("episodes") or [])
    live = [e for e in episodes if status_of(e) != "rejected"][:25]
    rows = _official_rows(live)
    live = live[: len(rows)]
    total = float(a.get("total_kwh") or float(f["actual"].sum()))
    excess = float(sum(r.excess_kwh for r in rows))
    hours = len(f["ts"])
    years = hours / 8760 if hours else 0
    per_year = 0.95 <= years <= 1.05
    exposure = {e["ep_id"]: float(e["excess_kwh"]) * RECUR[recurrence(e)][0] for e in live}
    ew = {i["ep_id"]: i for i in (early_warning or {}).get("items", [])}
    aid = str(a.get("analysis_id") or "")
    return SimpleNamespace(
        a=a, f=f, building=b, name=b.get("name") or "Bina", tariff=tariff, episodes=episodes, live=live, rows=rows,
        rejected=[e for e in episodes if status_of(e) == "rejected"], total=total, excess=excess,
        start=str(f["ts"][0])[:10] if hours else None, end=str(f["ts"][-1])[:10] if hours else None,
        hours=hours, filled=int((~f["observed"]).sum()), per_year=per_year,
        cost_unit="AZN/il" if per_year else "AZN (dövr üzrə)", exposure=exposure, ew=ew, ew_meta=early_warning,
        aid=aid, aid8=aid[:8] if aid else "–", created=a.get("created_at"), model=a.get("model_version") or "–",
        sha=a.get("sha256") or "", issues=list(a.get("issues") or []),
        scen=_scenarios(a, tariff), generated=datetime.now(BAKU),
    )


def priority(R, e) -> tuple[str, Color]:
    share = R.exposure.get(e["ep_id"], 0.0) / max(R.excess, 1e-9)
    for lim, label, col in PRIORITY_RULE:
        if share >= lim:
            return label, col
    return PRIORITY_RULE[-1][1:]


def who(e) -> str:
    return WHO.get(e.get("cause_class") or "", "Növbətçi mühəndis")


def steps(e) -> list[str]:
    """Work-order steps in plain words (backend/plain.py), the same ones the app shows; the engine's own action
    text is the fallback for a class without a template."""
    from .plain import DO

    if e.get("cause_class") in DO:
        return list(DO[e["cause_class"]])
    return [az_cap(s.strip().rstrip(".")) + "." for s in (e.get("action") or "").split(";") if s.strip()] or ["Səbəbi yerində yoxlayın."]


# ---------------------------------------------------------------- document


def _canvas_maker(footer):
    class NumberedCanvas(Canvas):
        """Two-pass page numbers: pages are kept until save(), then stamped 'n / total'."""

        def __init__(self, *args, **kwargs):
            kwargs["initialFontName"] = "Lexend"  # no stray (unembedded) Helvetica in the page resources
            super().__init__(*args, **kwargs)
            self._pages = []

        def showPage(self):
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                footer(self, total)
                super().showPage()
            super().save()

    return NumberedCanvas


def _doc(buf, R, title, subject):
    doc = BaseDocTemplate(
        buf, pagesize=A4, leftMargin=M_L, rightMargin=M_R, topMargin=M_TOP, bottomMargin=M_BOT,
        title=title, author="Energy360", subject=subject, creator="Energy360 (backend/report.py)", lang="az",
        keywords=f"analiz {R.aid}; model {R.model}",
    )
    return doc


def _running_header(R, label):
    def on_page(c: Canvas, doc):
        c.saveState()
        draw_logo(c, M_L, PAGE_H - 42, 11)
        draw_text(c, PAGE_W - M_R, PAGE_H - 39.5, label, "Lexend", 7.3, INK3, align="right")
        c.setStrokeColor(LINE)
        c.setLineWidth(0.5)
        c.line(M_L, PAGE_H - 50, PAGE_W - M_R, PAGE_H - 50)
        c.restoreState()

    return on_page


def _footer(R, skip_first=True):
    def foot(c: Canvas, total):
        n = c.getPageNumber()
        if skip_first and n == 1:
            return
        c.saveState()
        left = f"Energy360 · analiz {R.aid8} · hazırlanıb {stamp(R.generated.isoformat())}"
        draw_text(c, M_L, 30, left, "Lexend", 6.8, INK4)
        draw_text(c, PAGE_W - M_R, 30, f"{n} / {total}", "Lexend", 7.3, INK3, align="right")
        c.restoreState()

    return foot


# ---------------------------------------------------------------- report: cover


def _cover(R, S):
    def on_page(c: Canvas, doc):
        c.saveState()
        top = PAGE_H - 58
        draw_logo(c, M_L, top - 16, 20)
        draw_text(c, PAGE_W - M_R, top - 9, az_upper("Enerji auditi · hesabat"), "Lexend", 7, INK3, space=1.5, align="right")
        # title block, from the top
        y = PAGE_H - 190
        draw_text(c, M_L, y, az_upper("Bina"), "Lexend", 7, INK4, space=1.5)
        p = Paragraph(t(R.name), ParagraphStyle("ct", fontName="Lexend", fontSize=44, leading=48, textColor=INK))
        _, h = p.wrap(CW, 120)
        p.drawOn(c, M_L, y - 10 - h)
        y = y - 10 - h - 10
        sub = Paragraph("Saatlıq sayğac məlumatı əsasında artıq elektrik sərfiyyatının auditi: harada, nə vaxt, niyə və nə etməli.",
                        ParagraphStyle("cs", fontName="Lexend-Light", fontSize=13.5, leading=18, textColor=INK2))
        _, h = sub.wrap(CW * 0.82, 80)
        sub.drawOn(c, M_L, y - h)
        y -= h + 30
        # from the bottom: footer line, spec sheet, KPI row
        foot_y, meta_y, kpi_y, kpi_h = 46, 150, 196, 74
        # facade fills what is left between the title and the KPI row
        if R.hours:
            fh = max(120.0, min(215.0, y - (kpi_y + kpi_h) - 44))
            fac = Facade(R.f, R.live, CW, fh)
            fac.wrap(CW, fh)
            fac.drawOn(c, M_L, y - fh)
            cap = Paragraph(
                f"{t(az_cap(period(R.start, R.end)))}, saat-saat: sütun = həftə, sətir = günün saatı. Tünd = çox sərf; "
                f"<font color='#c8442f'>mərcan</font> = tapıntı saatlarında gözləniləndən artıq sərf.",
                S["tiny"],
            )
            _, h = cap.wrap(CW, 30)
            cap.drawOn(c, M_L, y - fh - 9 - h)
        cells = [
            ("Tapıntı", num(len(R.live)), "rəsmi cədvəldə" + (", rədd edilmişlər xaric" if R.rejected else ""), INK),
            ("Artıq sərf", num(R.excess), "kVt·saat", MERCAN),
            ("Ümumi sərfin", pct(R.excess / R.total if R.total else 0), f"cəmi sərf {kwh(R.total)}", MERCAN),
            ("Dəyəri", num(R.excess * R.tariff), f"{R.cost_unit} · {num(R.tariff, 3)} AZN/kVt·saat", INK),
        ]
        cw = CW / 4
        c.setStrokeColor(LINE_STRONG)
        c.setLineWidth(0.6)
        c.line(M_L, kpi_y + kpi_h, M_L + CW, kpi_y + kpi_h)
        c.setStrokeColor(LINE)
        c.line(M_L, kpi_y, M_L + CW, kpi_y)
        for i, (lab, val, unit, col) in enumerate(cells):
            x = M_L + i * cw + (0 if i == 0 else 12)
            if i:
                c.line(M_L + i * cw, kpi_y + 8, M_L + i * cw, kpi_y + kpi_h - 8)
            draw_text(c, x, kpi_y + kpi_h - 16, az_upper(lab), "Lexend", 6.6, INK4, space=1.3)
            size = 30
            while text_width(val, "Lexend", size) > cw - 16 and size > 16:
                size -= 1
            draw_text(c, x, kpi_y + 26, val, "Lexend", size, col)
            up = Paragraph(t(unit), S["unit"])
            _, h = up.wrap(cw - 16, 30)
            up.drawOn(c, x, kpi_y + 20 - h)
        # spec sheet: 3 columns, the model version spans two
        col_w = CW / 3
        meta = [
            (0, 1, meta_y, "Dövr", f"{az_cap(period(R.start, R.end))} · {num(R.hours)} saat" if R.hours else "–"),
            (1, 1, meta_y, "Təhlil", stamp(R.created) if R.created else "–"),
            (2, 1, meta_y, "Bina", _building_line(R.building)),
            (0, 2, meta_y - 40, "Model", R.model.replace("+", " + ")),
            (2, 1, meta_y - 40, "Mənbə faylı · analiz", (f"SHA-256 {R.sha[:12]}…" if R.sha else "–") + (f" · {R.aid8}" if R.aid else "")),
        ]
        for col, span, yy, lab, val in meta:
            x = M_L + col * col_w
            draw_text(c, x, yy, az_upper(lab), "Lexend", 6.3, INK4, space=1.2)
            p = Paragraph(t(val), ParagraphStyle("cm", fontName="Lexend", fontSize=8, leading=10, textColor=INK2))
            _, h = p.wrap(col_w * span - 14, 30)
            p.drawOn(c, x, yy - 4 - h)
        draw_text(c, M_L, foot_y, f"Hazırlanıb {stamp(R.generated.isoformat())} · bütün rəqəmlər saxlanmış analizdən", "Lexend", 6.8, INK4)
        c.restoreState()

    return on_page


def _building_line(b: dict) -> str:
    bits = []
    if b.get("floors"):
        bits.append(f"{num(b['floors'])} mərtəbə")
    if b.get("area"):
        bits.append(f"{num(b['area'])} m²")
    return " · ".join(bits) or "–"


# ---------------------------------------------------------------- report: summary + official table


def _summary(R, S):
    st = []
    st += [Anchor("summary", "Xülasə")]
    n = len(R.live)
    if n:
        from .plain import approx

        st.append(Paragraph(f"Bu bina təxminən {num(approx(R.excess * R.tariff))}{NBSP}AZN-lik elektrik enerjisini boşa sərf edib", S["h1"]))
    else:
        st.append(Paragraph("Artıq sərf dövrü tapılmayıb", S["h1"]))
    st.append(Spacer(1, 10))
    lead = f"{t(period_phrase(R.start, R.end))} bina {kwh(R.total)} elektrik sərf edib. " if R.hours else ""
    if n:
        top = sorted(R.live, key=lambda e: -e["excess_kwh"])[:3]
        share_top = sum(e["excess_kwh"] for e in top) / max(R.excess, 1e-9)
        lead += (
            f"Model {num(n)} dövr tapıb: həmin dövrlərdə sərf eyni saat, hava və doluluq üçün gözləniləndən yüksək olub. "
            f"Cəmi <b>{kwh(R.excess)}</b>, yəni ümumi sərfin {pct(R.excess / R.total if R.total else 0)}-i; "
            f"{num(R.tariff, 3)} AZN/kVt·saat tarifi ilə <b>{azn(R.excess * R.tariff)}</b>. "
        )
        if n > 3:
            lead += f"Ən böyük {len(top)} tapıntı artıq sərfin {pct(share_top, 0)}-ni verir."
    else:
        lead += "Model bu dövrdə eyni saat, hava və doluluq üçün gözləniləndən yüksək sərf dövrü tapmayıb."
    st.append(Paragraph(lead, S["lead"]))
    if R.rejected:
        st.append(Spacer(1, 6))
        st.append(Paragraph(f"Mühəndis {num(len(R.rejected))} tapıntını rədd edib; onlar cədvələ, cəmə və hesabata daxil deyil.", S["small"]))
    if R.scen:
        lo, base, hi = R.scen
        st.append(Spacer(1, 8))
        st.append(Paragraph(
            f"Qənaət ssenarisi (Qənaət bölməsi): ildə <font color='#1f7a55'><b>{num(lo['azn'])}–{azn(hi['azn'])}</b></font>, "
            f"əsas ssenari {azn(base['azn'])}.", S["body"]))
    if not n:
        return st
    from .plain import plain

    rows = []
    for i, e in list(enumerate(R.live, 1))[:3]:
        pl = plain(e)
        rows.append([
            Paragraph(f"<font name='Lexend' size='13' color='#c8442f'>{i}</font>", S["cell"]),
            Paragraph(f"<font name='Lexend-Medium' color='#08141a'>{t(pl['what'])}.</font><br/>{t(pl['steps'][0])}<br/>"
                      f"<font color='#5d6c71'>{t(pl['fact'])}. İcraçı: {t(pl['who'])}</font>", S["step"]),
            Paragraph(f"<font color='#c8442f'>≈ {azn(approx(e['excess_kwh'] * R.tariff))}</font>", S["cell_r"]),
        ])
    ft = Table(rows, colWidths=[26, CW - 26 - 92, 92])
    ft.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                            ("LINEABOVE", (0, 0), (-1, 0), 0.6, LINE_STRONG), ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE)]))
    st += [Spacer(1, 12), KeepTogether([Paragraph("<font name='Lexend-Medium' color='#08141a'>Əvvəlcə bunları edin</font>", S["body"]), Spacer(1, 6), ft,
                                        Spacer(1, 5), Paragraph("Ən baha üç itki və hər birinin ilk addımı. Səbəblər sayğac məlumatından çıxarılan "
                                                                "ehtimaldır: hər birini yerində yoxlayın.", S["tiny"])])]
    st += [Spacer(1, 12), Eyebrow("Tapıntılar bir baxışda", INK3, space_after=6)]
    mx = max(e["excess_kwh"] for e in R.live)
    head = [Paragraph(x, S[s]) for x, s in (("№", "cell_h"), ("Səbəb, dövr", "cell_h"), ("", "cell_h"), ("kVt·saat", "cell_hr"),
                                             ("AZN", "cell_hr"), ("Prioritet", "cell_h"), ("Qərar", "cell_h"))]
    data = [head]
    for i, e in enumerate(R.live, 1):
        pr, pc = priority(R, e)
        stl, sc = STATUS[status_of(e)]
        data.append([
            Paragraph(f"<font name='Lexend' size='13' color='#c8442f'>{i}</font>", S["cell"]),
            Paragraph(f"<a href='#ep{e['ep_id']}' color='#08141a'><font name='Lexend-Medium' color='#08141a'>{t(cause_title(e))}</font></a><br/>"
                      f"<font color='#5d6c71'>{t(period(e['start_date'], e['end_date']))} · {t(e['part_of_day'])}</font>", S["cell"]),
            Meter(e["excess_kwh"] / mx, MERCAN, 74),
            Paragraph(num(e["excess_kwh"]), S["cell_r"]),
            Paragraph(num(e["excess_kwh"] * R.tariff), S["cell_r"]),
            Paragraph(f"<font color='{_hexstr(pc)}'>{pr}</font>", S["cell"]),
            Paragraph(f"<font color='{_hexstr(sc)}'>{stl}</font>", S["cell"]),
        ])
    data.append([Paragraph("", S["cell"]), Paragraph("<font name='Lexend-Medium'>Cəmi</font>", S["cell"]), "",
                 Paragraph(f"<font name='Lexend-Medium'>{num(R.excess)}</font>", S["cell_r"]),
                 Paragraph(f"<font name='Lexend-Medium'>{num(R.excess * R.tariff)}</font>", S["cell_r"]), "", ""])
    tbl = Table(data, colWidths=[26, 176, 82, 50, 44, 44, 65], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (4, 0), (4, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, LINE_STRONG),
        ("LINEBELOW", (0, 1), (-1, -2), 0.4, LINE),
        ("LINEABOVE", (0, -1), (-1, -1), 0.6, LINE_STRONG),
    ]))
    st.append(tbl)
    st.append(Spacer(1, 8))
    st.append(Paragraph(
        "Prioritet: düzəldilməsə gələn il gözlənilən itki (bu ilki artıq sərf × təkrarlanma ehtimalı) bütün tapıntıların artıq sərfinin "
        "≥ 10 %-i olduqda yüksək, ≥ 3 %-i olduqda orta. Səbəbin adına toxunsanız, tapıntının səhifəsi açılır.", S["tiny"]))
    return st


def period_phrase(start, end) -> str:
    a, b = _d(start), _d(end)
    if (a.month, a.day, b.month, b.day) == (1, 1, 12, 31) and a.year == b.year:
        return f"{ordinal(a.year)} il ərzində"
    return f"{period(a, b)} dövründə"


def _hexstr(c: Color) -> str:
    return "#%02x%02x%02x" % (round(c.red * 255), round(c.green * 255), round(c.blue * 255))


def _official_table(R, S):
    st = [PageBreak(), Anchor("table", "Tapıntılar cədvəli"), Paragraph("Tapıntılar cədvəli", S["h1"]), Spacer(1, 8)]
    st.append(Paragraph(
        "Rəsmi 7 sütunlu format: XLSX/CSV ixracı ilə eyni sətirlər və eyni ardıcıllıq. Rədd edilmiş tapıntılar daxil deyil. "
        "Mətnlər analizdə saxlandığı kimidir; yalnız onluq nöqtə vergüllə yazılıb.", S["small"]))
    st.append(Spacer(1, 12))
    cols = ["№", "Başlanğıc tarixi", "Son tarix", "Günün hissəsi", "Artıq istehlak, kVt·saat", "Ehtimal olunan səbəb", "Sübut (qısa)"]
    data = [[Paragraph(t(c), S["cell_hr" if i == 4 else "cell_h"]) for i, c in enumerate(cols)]]
    for r in R.rows:
        data.append([
            Paragraph(str(r.row_no), S["cell"]),
            Paragraph(r.start_date.isoformat(), S["cell"]),
            Paragraph(r.end_date.isoformat(), S["cell"]),
            Paragraph(t(r.part_of_day), S["cell"]),
            Paragraph(num(r.excess_kwh, 2), S["cell_r"]),
            Paragraph(t(az_text(r.cause)), S["cell"]),
            Paragraph(t(az_text(r.evidence)), S["cell"]),
        ])
    if not R.rows:
        data.append([Paragraph("", S["cell"]), Paragraph("Tapıntı yoxdur.", S["cell"]), "", "", "", "", ""])
    else:
        data.append(["", Paragraph("<font name='Lexend-Medium'>Cəmi</font>", S["cell"]), "", "",
                     Paragraph(f"<font name='Lexend-Medium'>{num(R.excess, 2)}</font>", S["cell_r"]), "", ""])
    tbl = Table(data, colWidths=[16, 46, 46, 48, 52, 125, 154], repeatRows=1)
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (4, 0), (4, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, 0), 0.6, LINE_STRONG),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE),
    ]
    if R.rows:
        style.append(("LINEABOVE", (0, -1), (-1, -1), 0.6, LINE_STRONG))
    tbl.setStyle(TableStyle(style))
    st.append(tbl)
    return st


# ---------------------------------------------------------------- report: one finding


def _kpis(cells, S, height_pad=6):
    """A row of label / numeral / unit cells separated by hairlines."""
    row = []
    w = CW / len(cells)
    for lab, val, unit, col in cells:
        size = 24
        while text_width(val, "Lexend", size) > w - 20 and size > 13:
            size -= 1
        row.append([
            Eyebrow(lab, INK4, 6.4, 6),
            Paragraph(f"<font color='{_hexstr(col)}'>{t(val)}</font>", ParagraphStyle("kn", parent=S["numeral"], fontSize=size, leading=26)),
            Spacer(1, 3),
            Paragraph(t(unit), S["unit"]),
        ])
    tbl = Table([row], colWidths=[w] * len(cells))
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12), ("LEFTPADDING", (0, 0), (0, 0), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), height_pad + 2), ("BOTTOMPADDING", (0, 0), (-1, -1), height_pad),
        ("LINEABOVE", (0, 0), (-1, 0), 0.6, LINE_STRONG), ("LINEBELOW", (0, 0), (-1, 0), 0.5, LINE),
    ]
    for i in range(1, len(cells)):
        style.append(("LINEBEFORE", (i, 0), (i, 0), 0.5, LINE))
    tbl.setStyle(TableStyle(style))
    return tbl


def _cause_block(e, S, width):
    out = [Eyebrow("Ehtimal olunan səbəb", INK3, space_after=7)]
    causes = e.get("causes") or []
    ranked = [c for c in causes if c.get("p") is not None]
    if ranked:
        for i, c in enumerate(ranked[:3]):
            label = c.get("label_az") or CAUSE_TITLE.get(c.get("code"), c.get("code"))
            row = Table([[Paragraph(f"<font name='{'Lexend-Medium' if i == 0 else 'Lexend'}' color='{'#08141a' if i == 0 else '#26383f'}'>{t(label)}</font>", S["step"]),
                          Paragraph(pct(c["p"], 0), S["cell_r"])]], colWidths=[width - 34, 34])
            row.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                     ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                                     ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
            out += [row, Meter(c["p"], MERCAN if i == 0 else MERCAN_LINE, width), Spacer(1, 5)]
        if ranked[0].get("code") != e.get("cause_class"):
            out.append(Paragraph(
                "Model iki səbəb arasında tərəddüd edir (60 %-dən az əminlik); başlıqda qayda əsaslı səbəb saxlanılıb.", S["tiny"]))
            out.append(Spacer(1, 4))
    else:
        out.append(Paragraph(f"<font name='Lexend-Medium' color='#08141a'>{t(cause_title(e))}</font>", S["step"]))
        out.append(Spacer(1, 4))
    out.append(Spacer(1, 3))
    out.append(Paragraph(t(az_text(e.get("cause") or "")), S["body"]))
    return out


def _evidence_block(e, S, width):
    out = [Eyebrow("Sübut, sadə dillə", INK3, space_after=7)]
    for i, line in enumerate(plain_evidence(e)):
        out.append(Paragraph(line, ParagraphStyle("ev", parent=S["body"], fontSize=8.8, leading=12.6, spaceAfter=4.5)))
    ref, peers = _peers(e)
    if ref:
        out.append(Spacer(1, 4))
        out.append(PeerStrip(peers, ref["actual"], width))
    return out


def _work_order_box(R, e, S, note=""):
    pr, pc = priority(R, e)
    rec = recurrence(e)
    fac, rec_label, _ = RECUR[rec]
    stl, sc = STATUS[status_of(e)]
    save = R.exposure.get(e["ep_id"], 0.0)
    left = [Eyebrow("İş tapşırığı · nə yoxlanılmalı", INK3, space_after=7)]
    for i, s in enumerate(steps(e), 1):
        row = Table([[Paragraph(f"<font color='#5d6c71'>{i}</font>", S["step"]), Paragraph(t(az_text(s)), S["step"])]], colWidths=[18, None])
        row.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                 ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        left.append(row)
    if e.get("equipment_hint"):
        left += [Spacer(1, 3), Paragraph(f"<font color='#5d6c71'>Avadanlıq:</font> {t(e['equipment_hint'])}", S["small"])]
    if note:
        left += [Spacer(1, 8), Paragraph(t(note), S["tiny"])]
    spec = [
        ("İcraçı", who(e), INK),
        ("Prioritet", pr, pc),
        ("Təxmini qənaət", f"{azn(save * R.tariff)}/il" if save > 0 else "–", OK if save > 0 else INK3),
        ("Mühəndis qərarı", stl, sc),
    ]
    right = []
    for lab, val, col in spec:
        right += [Eyebrow(lab, INK4, 6.2, 3), Paragraph(f"<font color='{_hexstr(col)}'>{t(val)}</font>", S["h3"]), Spacer(1, 5)]
    d = e.get("decision")
    if d and d.get("reason"):
        right.insert(len(right) - 1, Paragraph(f"{t(clip(d['reason'], 90))} <font color='#5d6c71'>({stamp(d.get('timestamp'))})</font>", S["tiny"]))
    right.append(Paragraph(f"Qənaət = {kwh(e['excess_kwh'])} × təkrar ehtimalı {pct(fac, 0)} (risk {rec_label}).", S["tiny"]))
    tbl = Table([[left, right]], colWidths=[CW * 0.64, CW * 0.36])
    tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, -1), SURFACE),
        ("LEFTPADDING", (0, 0), (-1, -1), 14), ("RIGHTPADDING", (0, 0), (-1, -1), 14),
        ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LINEBEFORE", (1, 0), (1, 0), 0.5, LINE),
        ("LINEABOVE", (0, 0), (-1, 0), 0.8, INK),
    ]))
    return tbl


def _plain(e):
    from .plain import plain

    return plain(e)


def _finding(R, S, i, e):
    st = [PageBreak(), Anchor(f"ep{e['ep_id']}", f"{i} · {cause_title(e)}", level=1)]
    head_right = [
        Paragraph(t(f"{period(e['start_date'], e['end_date'])}, {e['part_of_day']}"), S["small"]),
        Spacer(1, 3),
        Paragraph(t(cause_title(e)), S["title"]),
        Spacer(1, 4),
        Paragraph(t(_plain(e)["what"]) + ".", S["small"]),
    ]
    head = Table([[Paragraph(f"<font color='#c8442f'>{i}</font>", ParagraphStyle("big", fontName="Lexend", fontSize=38, leading=38)), head_right]],
                 colWidths=[58, CW - 58])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                              ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    st += [head, Spacer(1, 11)]
    span = (_d(e["end_date"]) - _d(e["start_date"])).days + 1
    chronic = e.get("kind") == "nonwork_uplift"
    ew = R.ew.get(e["ep_id"])
    if ew and ew.get("lead_days") is not None and not chronic:
        last = ("Erkən siqnal", f"{ordinal(math.floor(ew['lead_days']) + 1)} gün", f"canlı rejimdə, {num(span)} günlük dövrün", INFO)
    elif e.get("signal_z") is not None:
        last = ("Etibarlılıq", az_cap(e.get("confidence") or "–"), f"siqnalın gücü {num(e['signal_z'])}", INK)
    else:
        last = ("Günün hissəsi", e["part_of_day"], "", INK)
    st.append(_kpis([
        ("Artıq sərf", num(e["excess_kwh"]), "kVt·saat", MERCAN),
        ("Dəyəri", num(e["excess_kwh"] * R.tariff), f"AZN · ümumi artığın {pct(e['excess_kwh'] / max(R.excess, 1e-9), 0)}-i", INK),
        ("Müddət", f"{num(span)} gün", "təqvim günü, başlanğıcdan sona", INK),
        last,
    ], S))
    if ew and ew.get("alarm_at") and not chronic:
        lag = (R.ew_meta or {}).get("lag_hours", 24)
        st += [Spacer(1, 8), Paragraph(
            f"<font color='#22778b'>Erkən siqnal.</font> Energy360 canlı rejimdə bunu siqnal edərdi: {stamp(ew['alarm_at'])}. "
            f"Siqnaldan {num(lag)} saat sonra reaksiya verilsəydi, təxminən {kwh(ew['avoidable_kwh'])} ({azn(ew['avoidable_azn'])}) qənaət olunardı.",
            S["small"])]
    chart, label = _chart(R.f, e, CW, 110)
    if chart:
        st += [Spacer(1, 11), KeepTogether([Eyebrow(label, INK3, space_after=5), chart])]
    gutter = 22
    lw, rw = (CW - gutter) * 0.47, (CW - gutter) * 0.53
    two = Table([[_cause_block(e, S, lw), "", _evidence_block(e, S, rw)]], colWidths=[lw, gutter, rw])
    two.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                             ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    note = (f"Çap üçün tək səhifəlik iş tapşırığı: …/episodes/{e['ep_id']}/work-order.pdf" if R.aid else "")
    st += [Spacer(1, 12), two, Spacer(1, 12), KeepTogether([_work_order_box(R, e, S, note)])]
    return st


# ---------------------------------------------------------------- report: savings, method


def _savings(R, S):
    st = [PageBreak(), Anchor("savings", "Qənaət"), Paragraph("Qənaət", S["h1"]), Spacer(1, 8)]
    st.append(Paragraph(
        "Üç fərqli rəqəm: tapılandan ölçülənə qədər yol (real qərar və müdaxilə qeydləri), düzəldilməsə gələn il gözlənilən itki və "
        "ssenari modelinin illik qənaət potensialı.", S["lead"]))
    # ledger
    latest = {}
    for r in R.a.get("interventions") or []:
        cur = latest.get(r.get("ep_id"))
        if not cur or r.get("version", 0) > cur.get("version", 0):
            latest[r.get("ep_id")] = r
    approved = [e for e in R.live if status_of(e) == "approved"]
    fixed = [e for e in approved if (latest.get(e["ep_id"]) or {}).get("completion")]
    measured = sum(((latest[e["ep_id"]].get("measurement") or {}).get("savings_kwh") or 0) for e in fixed
                   if (latest[e["ep_id"]].get("measurement") or {}).get("status") == "measured")
    stages = [
        ("Tapılıb", f"{num(len(R.live))} tapıntı", R.excess, MERCAN),
        ("Təsdiqlənib", f"{num(len(approved))} tapıntı", sum(e["excess_kwh"] for e in approved), INK2),
        ("Düzəldilib", f"{num(len(fixed))} müdaxilə", sum(e["excess_kwh"] for e in fixed), INK2),
        ("Ölçülüb", "IPMVP C, düzəlişdən sonra", float(measured), OK),
    ]
    mx = max(R.excess, 1e-9)
    ledger_style = ParagraphStyle("lg", parent=S["cell_r"], fontSize=15, leading=17)
    data = []
    for lab, hint, v, col in stages:
        data.append([
            [Paragraph(f"<font name='Lexend-Medium' color='#08141a'>{lab}</font>", S["cell"]), Paragraph(t(hint), S["tiny"])],
            Meter(v / mx, col, 250, 7),
            [Paragraph(f"<font name='Lexend'>{num(v * R.tariff)}</font> <font size='7.5' color='#5d6c71'>AZN</font>", ledger_style),
             Paragraph(f"<font color='#5d6c71'>{kwh(v)}</font>", S["cell_r"])],
        ])
    tbl = Table(data, colWidths=[100, 262, 125])
    tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                             ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                             ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE)]))
    st += [Spacer(1, 18), KeepTogether([Eyebrow("Qənaət yolu", INK3, space_after=8), tbl, Spacer(1, 5),
                                        Paragraph("Yalnız real qərar və müdaxilə qeydlərindən. Ölçülmüş qənaət düzəlişdən sonrakı sayğac "
                                                  "məlumatı Energy360-a yükləndikdə hesablanır.", S["tiny"])])]
    # scenarios
    block = [Eyebrow("Ssenari modeli: illik qənaət potensialı", INK3, space_after=8)]
    if R.scen:
        cells = []
        for s in R.scen:
            o = s["opts"]
            cells.append([
                Eyebrow(s["label"], INK3, 6.6, 5),
                Paragraph(f"<font color='#1f7a55'>{num(s['azn'])}</font>", S["numeral"]),
                Spacer(1, 2),
                Paragraph(f"AZN/il · {kwh(s['kwh'])}", S["unit"]),
                Spacer(1, 8),
                Paragraph(t(s["hint"]), S["small"]),
                Spacer(1, 4),
                Paragraph(
                    f"Reaksiya gecikməsi {num(o['delay_hours'])} saat<br/>Epizodik itkilərin tutulma payı {pct(o['capture_rate'], 0)}<br/>"
                    f"Qeyri-iş günü artığının azaldılması {pct(o['chronic_share'], 0)}<br/>Geri artım (rebound) ehtiyatı {pct(o['rebound'], 0)}",
                    S["tiny"]),
            ])
        sc = Table([cells], colWidths=[CW / 3] * 3)
        sc.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 12), ("LEFTPADDING", (0, 0), (0, 0), 0),
                                ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                                ("LINEABOVE", (0, 0), (-1, 0), 0.6, LINE_STRONG), ("LINEBELOW", (0, 0), (-1, 0), 0.5, LINE),
                                ("LINEBEFORE", (1, 0), (-1, 0), 0.5, LINE)]))
        block += [sc, Spacer(1, 6), Paragraph(
            f"Saatlıq simulyasiya (scenario_v4) alt-sayğac bölgüsü, saxlanmış artıq sərf və {num(R.tariff, 3)} AZN/kVt·saat tarifi ilə, bir bina üçün. "
            "Bu ssenaridir, ölçülmüş qənaət deyil.", S["tiny"])]
    else:
        block.append(Paragraph("Ssenari üçün avadanlıq (alt-sayğac) faylı lazımdır; bu analizdə yoxdur.", S["small"]))
    st += [Spacer(1, 22), KeepTogether(block)]
    # exposure
    if R.live:
        total_next = sum(R.exposure.values())
        rows = []
        for e in sorted(R.live, key=lambda x: -R.exposure.get(x["ep_id"], 0)):
            nxt = R.exposure.get(e["ep_id"], 0)
            rows.append([
                Paragraph(f"{t(cause_title(e))}<br/><font color='#5d6c71' size='6.8'>{t(period(e['start_date'], e['end_date']))} · risk {RECUR[recurrence(e)][1]}</font>", S["cell"]),
                Paragraph(f"<font name='Lexend-Medium'>{azn(nxt * R.tariff)}</font>" if nxt > 0 else "–", S["cell_r"]),
            ])
        ex = Table(rows, colWidths=[CW * 0.62 - 70, 70])
        ex.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5), ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE)]))
        headline = [
            Eyebrow("Düzəldilməsə gələn il", INK3, space_after=8),
            Paragraph(f"<font color='#c8442f'>≈ {num(total_next * R.tariff)}</font>", ParagraphStyle("xl", fontName="Lexend", fontSize=30, leading=32)),
            Spacer(1, 3),
            Paragraph(f"AZN · {kwh(total_next)} · bu ilki itkinin {pct(total_next / max(R.excess, 1e-9), 0)}-i", S["unit"]),
            Spacer(1, 10),
            Paragraph("Səbəb aradan qaldırılmasa təkrarlanma ehtimalı (planlaşdırma təxmini): qrafik/ayar və köhnəlmə 100 %, mövsümi nasazlıq 60 %, "
                      "birdəfəlik hadisə 0 %.", S["tiny"]),
        ]
        two = Table([[headline, ex]], colWidths=[CW * 0.38, CW * 0.62])
        two.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (0, 0), 18),
                                 ("RIGHTPADDING", (1, 0), (1, 0), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
        st += [Spacer(1, 22), KeepTogether([two])]
    return st


def _method(R, S):
    v = VALIDATION
    st = [PageBreak(), Anchor("method", "Metod və hədlər"), Paragraph("Metod və hədlər", S["h1"]), Spacer(1, 12)]
    st.append(Eyebrow("Model nədir", INK3, space_after=7))
    for line in [
        "<b>Gözlənilən sərf.</b> Hər saat üçün binanın normal sərfi rejimdən (iş saatı, qeyri-iş saatı, qeyri-iş günü), saatdan, xarici temperaturdan "
        "və doluluqdan robust (Huber) reqressiya ilə hesablanır. Hər ayın gözləntisi o ay çıxarılmaqla qalan aylardan öyrədilir: tapıntı öz "
        "gözləntisini öyrədə bilmir.",
        "<b>Tapıntı.</b> Gözləniləndən yüksək sərfin ardıcıl dövrləri axtarılır və rəsmi günün hissəsinə bağlanır (gecə, səhər tezdən, iş saatları, "
        "axşam, qeyri-iş günü, bütün gün). Günün hissəsini öyrədilmiş kalibrator dəqiqləşdirir. Artıq sərf = faktiki − gözlənilən, tapıntının saatları üzrə.",
        "<b>Səbəb.</b> Yükün forması, temperatur və təqvimdən qayda əsaslı sinif və öyrədilmiş səbəb modeli (qradiyent bustinq, kalibrlənmiş). "
        "Model ən azı 60 % əmin olduqda onun səbəbi göstərilir, əks halda qayda. Hər səbəbin hazır iş tapşırığı var.",
        f"<b>Qənaət.</b> Alt-sayğac bölgüsü ilə saatlıq ssenari modeli (scenario_v4). Model versiyası: <font name='Lexend-Medium'>{t(R.model)}</font>.",
    ]:
        st += [Paragraph(line, S["body"]), Spacer(1, 5)]
    st += [Spacer(1, 12), Eyebrow("Necə yoxlanılıb", INK3, space_after=7)]
    s, b = v["synth"], v["bdg2"]
    rows = [
        ["", "Sintetik illər", "Real binalar (BDG2)"],
        ["Test dəsti (öyrədilmədə istifadə olunmayıb)", f"{num(s['years'])} il, {num(s['anomalies'])} anomaliya",
         f"{num(b['buildings'])} bina, {num(b['years'])} il, {num(b['anomalies'])} anomaliya"],
        ["Tapılma (münsif qaydaları: dövr, uzunluq, günün hissəsi)", pct(s["recall"]), pct(b["recall"])],
        ["kVt·saat ±30 % daxilində (tapılanlarda)", pct(s["kwh_found"]), pct(b["kwh_found"])],
        ["Yalançı sətir, ildə", num(s["false_rows"], 2), num(b["false_rows"], 2)],
        ["Səbəb düzgün (birinci yerdə)", pct(s["cause_top1"]), pct(b["cause_top1"])],
    ]
    data = [[Paragraph(t(c) if j == 0 or i == 0 else c, S["cell_h" if i == 0 and j == 0 else ("cell_hr" if i == 0 else ("cell" if j == 0 else "cell_r"))])
             for j, c in enumerate(r)] for i, r in enumerate(rows)]
    tbl = Table(data, colWidths=[CW - 2 * 120, 120, 120])
    tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                             ("TOPPADDING", (0, 0), (-1, -1), 4.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
                             ("LINEBELOW", (0, 0), (-1, 0), 0.6, LINE_STRONG), ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE)]))
    st += [tbl, Spacer(1, 5), Paragraph(
        "Sintetik illər: yarışma məlumat dəstindəki binanın təmizlənmiş ilinə 16 növ anomaliya əlavə edilib. Real binalar: Building Data Genome 2 (Miller et al., "
        f"Scientific Data 7, 368, 2020), ABŞ, Böyük Britaniya və İrlandiyadan {num(v['bdg2_pool'])} ofis və təhsil binası; anomaliyalar toxunulmamış "
        "real sayğac ilinin üzərinə əlavə edilib. Mənbə: ml/README.md.", S["tiny"])]
    st += [Spacer(1, 14), Eyebrow("Nəyi bilə bilməz", INK3, space_after=7)]
    h = v["bdg2_hard"]
    for line in [
        "Səbəb ehtimaldır, diaqnoz deyil: model sayğacı, temperaturu və təqvimi görür; BMS ayarlarını, setpointləri, iş jurnallarını və alt-sayğacları "
        "saatlıq görmür. Hər iş tapşırığı yerində yoxlama ilə təsdiqlənməlidir.",
        "Artıq sərf modelin gözləntisinə görə ölçülür, gözləntinin özü isə bu binanın keçmiş davranışıdır. İl boyu davam edən problem qismən normal "
        "sayıla bilər; qeyri-iş günü artımı buna görə ayrıca iş günü gecəsi ilə müqayisə olunur.",
        f"Real binalarda qısa piklər ({num(h['spike'], 2)}), tək günlük hadisələr ({num(h['single_day'], 2)}) və bayram günü setback-i "
        f"({num(h['holiday'], 2)}) nadir tapılır.",
        "Test anomaliyaları və onların səbəb adları bizim generatorumuzun tərifləridir; səbəb dəqiqliyini real binalar üçün yuxarı hədd kimi oxuyun.",
        "Ssenari qənaəti ölçülmüş qənaət deyil. Ölçülmüş qənaət yalnız düzəlişdən sonrakı sayğac məlumatı ilə, eyni saat, rejim və hava şəraitindəki "
        "saatlarla müqayisədə hesablanır.",
    ]:
        st.append(Table([[Paragraph("<font color='#c8442f'>—</font>", S["body"]), Paragraph(line, S["body"])]], colWidths=[14, CW - 14],
                        style=TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                          ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("VALIGN", (0, 0), (-1, -1), "TOP")])))
    st += [Spacer(1, 12), KeepTogether([Eyebrow("Bu hesabat və məlumat", INK3, space_after=7), Paragraph(
        f"Bütün rəqəmlər saxlanmış analizdəndir{(' (' + t(R.aid) + ')') if R.aid else ''}. "
        f"Sayğac: {num(R.hours)} saat, onlardan {num(R.filled)} saat boşluq doldurulub. Tarif {num(R.tariff, 3)} AZN/kVt·saat"
        f"{TARIFF_SOURCE if abs(R.tariff - 0.125) < 1e-9 else ''}. "
        "Prioritet və təxmini qənaət: bu ilki artıq sərf × təkrarlanma ehtimalı (qrafik/ayar və köhnəlmə 100 %, mövsümi 60 %, birdəfəlik 0 %); "
        "prioritet bu məbləğ bütün artıq sərfin ≥ 10 %-i olduqda yüksək, ≥ 3 %-i olduqda orta. İcraçı səbəb sinfinə görə təyin olunur; "
        "hər iş tapşırığını mühəndis təsdiqləyir.", S["small"])])]
    if R.issues:
        st += [Spacer(1, 6), Paragraph("Məlumat qeydləri: " + "; ".join(t(az_text(x)) for x in R.issues), S["small"])]
    return st


# ---------------------------------------------------------------- public API


def report_pdf(a: dict, early_warning: dict | None = None, building: dict | None = None) -> bytes:
    """The audit report as PDF bytes, from a stored analysis dict (see module doc)."""
    S = _styles()
    R = prepare(a, building, early_warning)
    buf = io.BytesIO()
    doc = _doc(buf, R, f"Energy360 · {R.name} · enerji auditi", "Artıq elektrik sərfiyyatı auditi")
    body = Frame(M_L, M_BOT, CW, PAGE_H - M_TOP - M_BOT, id="body", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    cover = Frame(M_L, M_BOT, CW, PAGE_H - M_TOP - M_BOT, id="cover", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    label = f"{R.name} · enerji auditi · {period(R.start, R.end)}" if R.hours else f"{R.name} · enerji auditi"
    doc.addPageTemplates([
        PageTemplate("cover", [cover], onPage=_cover(R, S)),
        PageTemplate("body", [body], onPage=_running_header(R, label)),
    ])
    story = [Anchor("cover", f"{R.name}: enerji auditi"), Spacer(1, 1), NextPageTemplate("body"), PageBreak()]
    story += _summary(R, S)
    story += _official_table(R, S)
    for i, e in enumerate(R.live, 1):
        story += _finding(R, S, i, e)
    story += _savings(R, S)
    story += _method(R, S)
    doc.build(story, canvasmaker=_canvas_maker(_footer(R)))
    return buf.getvalue()


def work_order_pdf(a: dict, ep_id: int, early_warning: dict | None = None, building: dict | None = None) -> bytes:
    """One printable page for one finding: what to check, who, priority, saving, journal fields and sign-offs."""
    S = _styles()
    R = prepare(a, building, early_warning)
    e = next((x for x in R.episodes if x.get("ep_id") == ep_id), None)
    if e is None:
        raise KeyError(f"episode {ep_id} not in analysis")
    # a rejected finding is out of the report, but its work order can still be printed (status shows it)
    R.exposure.setdefault(e["ep_id"], float(e["excess_kwh"]) * RECUR[recurrence(e)][0])
    number = f"{R.aid8.upper()}-{e['ep_id']}" if R.aid else f"{e['ep_id']}"
    def on_page(c: Canvas, d):
        c.saveState()
        draw_logo(c, M_L, PAGE_H - 44, 14)
        draw_text(c, PAGE_W - M_R, PAGE_H - 36, az_upper("İş tapşırığı"), "Lexend", 6.8, INK4, space=1.4, align="right")
        draw_text(c, PAGE_W - M_R, PAGE_H - 50, f"№ {number}", "Lexend-Medium", 10, INK, align="right")
        c.restoreState()

    def foot(c: Canvas, total):
        c.saveState()
        draw_text(c, M_L, 26, f"Energy360 · analiz {R.aid8} · tapıntı {e['ep_id']} · hazırlanıb {stamp(R.generated.isoformat())}", "Lexend", 6.6, INK4)
        draw_text(c, PAGE_W - M_R, 26, "Qeydləri Energy360-da «Müdaxilə» jurnalına köçürün: qənaət sayğacla ölçülür.", "Lexend", 6.6, INK4, align="right")
        c.restoreState()

    for chart_h in (92, 64, 0):  # one page: a long engineer note shrinks, then drops, the chart
        buf = io.BytesIO()
        doc = _doc(buf, R, f"Energy360 · iş tapşırığı {number}", f"{cause_title(e)} · {R.name}")
        frame_ = Frame(M_L, 44, CW, PAGE_H - 62 - 44, id="wo", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        doc.addPageTemplates([PageTemplate("wo", [frame_], onPage=on_page)])
        doc.build(_work_order_story(R, S, e, chart_h), canvasmaker=_canvas_maker(foot))
        if doc.page <= 1:
            break
    return buf.getvalue()


def _work_order_story(R, S, e, chart_h):
    pr, pc = priority(R, e)
    stl, sc = STATUS[status_of(e)]
    save = R.exposure.get(e["ep_id"], 0.0)
    st = [Spacer(1, 20), Eyebrow(f"{R.name} · {period(e['start_date'], e['end_date'])} · {e['part_of_day']}", INK4, 6.8, 6),
          Paragraph(t(cause_title(e)), S["title"]), Spacer(1, 3), Paragraph(t(_plain(e)["what"]) + ".", S["small"]), Spacer(1, 10)]
    spec = [
        ("Artıq sərf", kwh(e["excess_kwh"]), MERCAN),
        ("Dəyəri", azn(e["excess_kwh"] * R.tariff), INK),
        ("Prioritet", pr, pc),
        ("Təxmini qənaət", f"{azn(save * R.tariff)}/il" if save > 0 else "–", OK if save > 0 else INK3),
        ("İcraçı", who(e), INK),
        ("Avadanlıq", e.get("equipment_hint") or "–", INK),
        ("Mühəndis qərarı", stl, sc),
        ("Tapıntı", f"№ {e['ep_id']} · {period(e['start_date'], e['end_date'])}", INK),
    ]
    cells = [[Eyebrow(lab, INK4, 6, 3), Paragraph(f"<font color='{_hexstr(col)}'>{t(val)}</font>", ParagraphStyle("sv", parent=S["h3"], fontSize=8.8, leading=11))]
             for lab, val, col in spec]
    grid = Table([cells[0:4], cells[4:8]], colWidths=[CW / 4] * 4)
    grid.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("LEFTPADDING", (0, 0), (0, -1), 0),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                              ("LINEABOVE", (0, 0), (-1, 0), 0.8, INK), ("LINEBELOW", (0, 0), (-1, 0), 0.4, LINE), ("LINEBELOW", (0, 1), (-1, 1), 0.4, LINE),
                              ("LINEBEFORE", (1, 0), (-1, -1), 0.4, LINE)]))
    st += [grid]
    d = e.get("decision")
    if d:
        who_when = f"{t(d.get('user_id', ''))}, {stamp(d.get('timestamp'))}, v{d.get('version', '')}"
        note = f" · {t(clip(d['note'], 160))}" if d.get("note") else ""
        st += [Spacer(1, 5), Paragraph(f"<font color='{_hexstr(sc)}'>{stl}</font>: {t(clip(d.get('reason', ''), 200))}{note} <font color='#5d6c71'>({who_when})</font>", S["small"])]
    # why
    ev = plain_evidence(e)[:2]
    chart, label = _chart(R.f, e, CW, chart_h) if chart_h else (None, "")
    why = [Spacer(1, 12), Eyebrow("Niyə", INK3, space_after=5)] + [Paragraph(x, ParagraphStyle("wv", parent=S["body"], fontSize=8.4, leading=11.6, spaceAfter=3)) for x in ev]
    if chart:
        why += [Spacer(1, 4), chart]
    st += why
    # checklist
    st += [Spacer(1, 12), Eyebrow("Yoxlama siyahısı", INK3, space_after=6)]
    rows = []
    for i, s in enumerate(steps(e), 1):
        rows.append([Box(), Paragraph(f"<font color='#5d6c71'>{i}</font>  {t(az_text(s))}", S["step"]), ""])
    for i, c in enumerate(JOURNAL_CHECKS, len(rows) + 1):
        rows.append([Box(), Paragraph(f"<font color='#5d6c71'>{i}</font>  {t(c)}", S["step"]), WriteLine("nəticə")])
    rows.append([Box(), Paragraph(f"<font color='#5d6c71'>{len(rows) + 1}</font>  Qorunan yüklər (server otağı, növbətçi zonalar) və komfort yoxlanılıb", S["step"]), ""])
    ck = Table(rows, colWidths=[16, CW * 0.52, CW * 0.48 - 16])
    spans = [("SPAN", (1, k), (2, k)) for k, r in enumerate(rows) if r[2] == ""]
    ck.setStyle(TableStyle(spans + [("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                            ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5), ("LINEBELOW", (0, 0), (-1, -2), 0.3, LINE)]))
    st.append(ck)
    # journal fields
    st += [Spacer(1, 12), Eyebrow("Müdaxilə qeydi", INK3, space_after=4)]
    times = Table([[WriteLine("Bildiriş", 20, 48), WriteLine("Diaqnostika", 20, 56), WriteLine("Düzəliş", 20, 44)]], colWidths=[CW / 3] * 3)
    times.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 12), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    route = Table([[Paragraph("Müdaxilə növü:", S["small"]), Box(), Paragraph("Yerində", S["small"]), Box(), Paragraph("BMS ilə uzaqdan", S["small"]), ""]],
                  colWidths=[64, 13, 50, 13, 80, None])
    route.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 6),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    st += [times, route, WriteLine("Görülən iş və sübut", 22, 96), WriteLine("", 20)]
    # sign-off
    def sign(role):
        return [Eyebrow(role, INK3, 6.4, 2), WriteLine("Ad, soyad", 22, 50), WriteLine("İmza", 22, 50), WriteLine("Tarix", 22, 50)]
    so = Table([[sign("Texnik"), "", sign("Mühəndis (təsdiq)")]], colWidths=[(CW - 30) / 2, 30, (CW - 30) / 2])
    so.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    st += [Spacer(1, 14), so]
    return st


# ---------------------------------------------------------------- routes (PEP 562: built when backend.main asks for `router`)


def _make_router():
    from typing import Annotated

    from fastapi import APIRouter, Depends, Response

    # import backend.main first (uvicorn does); it includes this router after defining these names
    from . import forecast
    from .main import BASE, Analysis, episode

    r = APIRouter()

    def early(a):
        try:
            return forecast.early_warning(a)
        except Exception:  # the report must not fail because a replay failed  # noqa: BLE001
            return None

    def pdf(data: bytes, name: str):
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})

    @r.get(BASE + "/report.pdf")
    def report_route(a: Analysis):
        return pdf(report_pdf(a, early(a)), f"Energy360-audit-{a['analysis_id'][:8]}.pdf")

    @r.get(BASE + "/episodes/{ep_id}/work-order.pdf")
    def work_order_route(a: Analysis, e: Annotated[dict, Depends(episode)]):
        return pdf(work_order_pdf(a, e["ep_id"], early(a)), f"Energy360-is-tapsirigi-{a['analysis_id'][:8]}-{e['ep_id']}.pdf")

    return r


def __getattr__(name):
    # The router is built on first access, so `from backend.report import report_pdf` (a batch run) does not import
    # backend.main and its database; `from .report import router` in backend.main builds it with main's names.
    if name == "router":
        router = _make_router()
        globals()["router"] = router
        return router
    raise AttributeError(name)
