"""Read the organisers' hourly Excel (or CSV) into a clean, validated frame.

The file has a free-form header block (building metadata) above the table, so the
header row is located by content, and columns are matched by keyword, not position.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

COLUMN_RULES: list[tuple[str, tuple[str, ...]]] = [
    # order matters: first rule that matches a header wins, each target used once
    ("hourtype", ("qeyri-iş saatı", "iş saatı")),
    ("daytype", ("qeyri-iş günü", "iş günü")),
    ("kwh", ("sərfiyyat", "kvt", "kwh", "istehlak")),
    ("temp", ("temperatur", "°c")),
    ("occ", ("istifadəçi", "işçi", "insan", "say")),
    ("note", ("qeyd",)),
    ("date", ("tarix", "date")),
    ("hour", ("saat", "hour")),
]

PARTS = ["gecə", "səhər tezdən", "iş saatları", "axşam"]


def part_of_day(h: int) -> str:
    if h >= 23 or h < 5:
        return "gecə"
    if h < 8:
        return "səhər tezdən"
    if h < 18:
        return "iş saatları"
    return "axşam"


@dataclass
class Dataset:
    df: pd.DataFrame
    meta: dict = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)
    source: str = ""


def _norm(s) -> str:
    s = str(s).replace("İ", "i").replace("\u0307", "")
    return re.sub(r"\s+", " ", s).strip().lower().replace("\u0307", "")


def _is_date_head(c: str) -> bool:
    return c.startswith("tarix") or c in ("date", "datetime", "timestamp", "vaxt") or c.startswith("date")


def _find_header(raw: pd.DataFrame) -> int:
    """The header row: a date column next to an hour column, or (one combined timestamp column) next to energy."""
    for i in range(min(len(raw), 60)):
        cells = [_norm(c) for c in raw.iloc[i].tolist()]
        has_date = any(_is_date_head(c) for c in cells)
        has_hour = any(c.startswith("saat") or c == "hour" for c in cells)
        has_kwh = any(any(k in c for k in ("sərfiyyat", "kvt", "kwh", "istehlak", "vt·saat", "wh")) for c in cells)
        if has_date and (has_hour or has_kwh):
            return i
    raise ValueError("Cədvəl başlığı tapılmadı (Tarix / Saat sütunları yoxdur)")


def _num(col: pd.Series) -> pd.Series:
    """Numbers that arrive as text: '47,81', '1 234,56', '1.234,56', '1,234.56'."""
    if col.dtype != object:
        return pd.to_numeric(col, errors="coerce")

    def one(v):
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return np.nan
        if isinstance(v, (int, float, np.integer, np.floating)):
            return float(v)
        t = str(v).strip().replace("\u00a0", "").replace("\u202f", "").replace(" ", "")
        if not t:
            return np.nan
        if "," in t and "." in t:
            t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
        elif "," in t:
            t = t.replace(",", ".") if t.count(",") == 1 else t.replace(",", "")
        try:
            return float(t)
        except ValueError:
            return np.nan

    return col.map(one).astype(float)


def _unit_factor(header: str) -> tuple[float, str | None]:
    """kWh is the working unit; Wh and MWh headers are converted."""
    n = _norm(header)
    if any(k in n for k in ("mvt", "mwh")):
        return 1000.0, "MVt·saat"
    if any(k in n for k in ("kvt", "kwh")):
        return 1.0, None
    if re.search(r"(^|[^a-zəıöüğşç])(vt|w)[\s·.]*(saat|h)", n) or "wh" in n:
        return 0.001, "Vt·saat"
    return 1.0, None


def _map_columns(header: list) -> dict[int, str]:
    used: set[str] = set()
    mapping: dict[int, str] = {}
    for idx, name in enumerate(header):
        n = _norm(name)
        if not n or n == "nan":
            continue
        for target, keys in COLUMN_RULES:
            if target in used:
                continue
            if any(k in n for k in keys):
                # "Saat" alone is the hour column, but "İş / qeyri-iş saatı" is hourtype
                if target == "hour" and "iş" in n:
                    continue
                mapping[idx] = target
                used.add(target)
                break
    missing = {"date", "kwh"} - used
    if missing:
        raise ValueError(f"Vacib sütunlar tapılmadı: {sorted(missing)}")
    return mapping


def _parse_hour(v) -> float:
    if isinstance(v, dt.time):
        return v.hour
    if isinstance(v, (dt.datetime, pd.Timestamp)):
        return v.hour
    if isinstance(v, (int, float, np.integer, np.floating)) and not pd.isna(v):
        f = float(v)
        return round(f * 24) if 0 <= f < 1 else f  # Excel time fraction or plain hour
    m = re.match(r"\s*(\d{1,2})", str(v))
    return float(m.group(1)) if m else np.nan


def _meta(raw: pd.DataFrame, header_row: int) -> dict:
    meta: dict = {}
    for i in range(header_row):
        row = raw.iloc[i].tolist()
        for j, c in enumerate(row):
            n = _norm(c)
            if not n.endswith(":") or j + 1 >= len(row):
                continue
            val = row[j + 1]
            if "sahə" in n:
                try:
                    meta["area_m2"] = float(val)
                except (TypeError, ValueError):
                    pass
            elif "işçi sayı" in n:
                m = re.match(r"\s*(\d+)", str(val))
                if m:
                    meta["staff"] = int(m.group(1))
            elif "adı" in n:
                meta["name"] = str(val)
            elif "iş saatları" in n:
                meta["work_hours"] = str(val)
    return meta


def _read_raw(path: Path) -> tuple[pd.DataFrame, int, str | None]:
    """The sheet that holds the table (not necessarily the first one) and its header row."""
    if path.suffix.lower() in (".csv", ".txt"):
        raw = pd.read_csv(path, header=None, dtype=object, sep=None, engine="python")
        return raw, _find_header(raw), None
    sheets = pd.read_excel(path, header=None, dtype=object, sheet_name=None)
    for name, raw in sheets.items():
        try:
            return raw, _find_header(raw), name
        except ValueError:
            continue
    raise ValueError("Cədvəl başlığı tapılmadı (Tarix / Saat sütunları yoxdur)")


def load(path: str | Path) -> Dataset:
    path = Path(path)
    raw, h, sheet = _read_raw(path)
    header = raw.iloc[h].tolist()
    mapping = _map_columns(header)
    body = raw.iloc[h + 1 :, list(mapping)].copy()
    body.columns = [mapping[i] for i in mapping]
    issues: list[str] = []
    if sheet is not None and sheet != next(iter(pd.ExcelFile(path).sheet_names), sheet):
        issues.append(f"Cədvəl \"{sheet}\" vərəqində tapıldı")

    combined = "hour" not in body  # one "Tarix və saat" column
    if combined:
        body["hour"] = body["date"]
    body = body[body["date"].notna() & body["hour"].notna()]
    if combined:
        stamp = pd.to_datetime(body["date"].astype(str), errors="coerce")
        body["date"] = stamp.dt.normalize()
        body["h"] = stamp.dt.hour.astype(float)
        issues.append("Tarix və saat bir sütundadır; saat tarixdən götürüldü")
    else:
        body["date"] = pd.to_datetime(body["date"], errors="coerce").dt.normalize()
        body["h"] = body["hour"].map(_parse_hour)
    bad = body["date"].isna() | body["h"].isna()
    if bad.any():
        issues.append(f"{int(bad.sum())} sətirdə tarix/saat oxunmadı və atıldı")
    body = body[~bad]
    body["h"] = body["h"].astype(int)
    body["ts"] = body["date"] + pd.to_timedelta(body["h"], unit="h")
    for c in ("kwh", "temp", "occ"):
        if c in body:
            body[c] = _num(body[c])
    kwh_head = header[next(i for i, t in mapping.items() if t == "kwh")]
    factor, unit = _unit_factor(kwh_head)
    if unit:
        body["kwh"] = body["kwh"] * factor
        issues.append(f"Sərfiyyat {unit} ilə verilib; kVt·saata çevrildi")
    if "temp" not in body or body["temp"].notna().sum() < 0.5 * len(body):
        # Typical Baku weather (fit to the 2025 hackathon file): ~2 °C mid-January, ~28 °C mid-July, ±4 °C day/night.
        doy, hr = body["ts"].dt.dayofyear, body["ts"].dt.hour
        typical = 15.0 - 12.8 * np.cos(2 * np.pi * (doy - 15) / 365.25) + 4.0 * np.cos(2 * np.pi * (hr - 15) / 24)
        body["temp"] = body["temp"].fillna(typical) if "temp" in body else typical
        issues.append("Temperatur sütunu yoxdur və ya boşdur: Bakı üçün tipik temperatur istifadə edildi")
    if "occ" not in body or body["occ"].notna().sum() < 0.5 * len(body):
        # Occupancy is "if available" in the organisers' file: fall back to the work schedule.
        busy = (body["ts"].dt.dayofweek < 5) & body["h"].between(8, 17)
        if "daytype" in body:
            dtn = body["daytype"].map(_norm)
            busy = (dtn.eq("iş günü") | (dtn.str.startswith("iş") & ~dtn.str.contains("qeyri"))) & body["h"].between(8, 17)
        proxy = np.where(busy, 100.0, 4.0)
        body["occ"] = body["occ"].fillna(pd.Series(proxy, index=body.index)) if "occ" in body else proxy
        issues.append("İnsan sayı yoxdur: iş qrafikinə görə təxmini doluluq istifadə edildi")
        occ_estimated = True
    else:
        occ_estimated = False

    dups = body["ts"].duplicated(keep="first")
    if dups.any():
        issues.append(f"{int(dups.sum())} təkrarlanan saat atıldı")
        body = body[~dups]
    body = body.sort_values("ts").reset_index(drop=True)

    full = pd.date_range(body["ts"].min(), body["ts"].max(), freq="h")
    missing = full.difference(body["ts"])
    if len(missing):
        issues.append(f"{len(missing)} saat çatışmır (məs. {missing[0]:%Y-%m-%d %H:00})")

    nk = body["kwh"].isna().sum()
    if nk:
        issues.append(f"{int(nk)} saatda sərfiyyat boşdur")

    # Work calendar: from the file when present, else Mon–Fri
    if "daytype" in body:
        dtn = body["daytype"].map(_norm)
        body["work"] = dtn.eq("iş günü") | (dtn.str.startswith("iş") & ~dtn.str.contains("qeyri"))
    else:
        body["work"] = body["ts"].dt.dayofweek < 5
        issues.append("İş günü sütunu yoxdur, bazar ertəsi–cümə iş günü sayıldı")
    # a calendar day is either work or not; take the majority per date
    body["work"] = body.groupby("date")["work"].transform(lambda s: s.mean() >= 0.5)

    body["temp"] = body["temp"].interpolate(limit_direction="both")
    body["occ"] = body["occ"].fillna(body.groupby(["work", "h"])["occ"].transform("median"))
    body["dow"] = body["ts"].dt.dayofweek
    body["part"] = body["h"].map(part_of_day)
    body["doy"] = body["ts"].dt.dayofyear

    meta = _meta(raw, h)
    meta.update(
        occ_estimated=occ_estimated,
        hours=int(len(body)),
        days=int(body["date"].nunique()),
        start=str(body["date"].min().date()),
        end=str(body["date"].max().date()),
        total_kwh=round(float(body["kwh"].sum()), 2),
        work_days=int(body.loc[body.work, "date"].nunique()),
        nonwork_days=int(body.loc[~body.work, "date"].nunique()),
    )
    cols = ["ts", "date", "h", "dow", "doy", "part", "work", "kwh", "temp", "occ"]
    return Dataset(df=body[cols], meta=meta, issues=issues, source=path.name)


def load_equipment(path: str | Path) -> list[dict]:
    """Annual per-equipment-group consumption (optional second file)."""
    raw = pd.read_excel(path, header=None, dtype=object)
    out = []
    for _, r in raw.iterrows():
        name, val = r.iloc[0], r.iloc[1] if len(r) > 1 else None
        try:
            kwh = float(val)
        except (TypeError, ValueError):
            continue
        if np.isnan(kwh) or pd.isna(name) or _norm(name).startswith("cəm"):
            continue
        out.append({"group": str(name).strip(), "kwh": kwh})
    tot = sum(o["kwh"] for o in out) or 1
    for o in out:
        o["share"] = o["kwh"] / tot
    return out
