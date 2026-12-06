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


def _find_header(raw: pd.DataFrame) -> int:
    for i in range(min(len(raw), 60)):
        cells = [_norm(c) for c in raw.iloc[i].tolist()]
        if any(c.startswith("tarix") or c == "date" for c in cells) and any(
            c.startswith("saat") or c == "hour" for c in cells
        ):
            return i
    raise ValueError("Cədvəl başlığı tapılmadı (Tarix / Saat sütunları yoxdur)")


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
    missing = {"date", "hour", "kwh"} - used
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


def load(path: str | Path) -> Dataset:
    path = Path(path)
    if path.suffix.lower() in (".csv", ".txt"):
        raw = pd.read_csv(path, header=None, dtype=object)
    else:
        raw = pd.read_excel(path, header=None, dtype=object)
    h = _find_header(raw)
    mapping = _map_columns(raw.iloc[h].tolist())
    body = raw.iloc[h + 1 :, list(mapping)].copy()
    body.columns = [mapping[i] for i in mapping]
    issues: list[str] = []

    body = body[body["date"].notna() & body["hour"].notna()]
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
            body[c] = pd.to_numeric(body[c], errors="coerce")
    if "temp" not in body:
        body["temp"] = np.nan
        issues.append("Temperatur sütunu yoxdur, model temperatursuz işləyir")
    if "occ" not in body:
        body["occ"] = np.nan
        issues.append("İnsan sayı sütunu yoxdur")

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
