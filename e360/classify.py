"""Waste-signature classifier: the *shape* of an anomaly tells which system and which
human/control failure is behind it, so a meter alarm becomes a work order.

Signature features: day-part, day type, outdoor temperature regime, duration,
ramp (does the excess grow day by day?), onset (does it start with the HVAC at 08:00
or when people arrive at 09:00?), abrupt end.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import causes as learned
from .baseline import Baseline
from .detect import ALLDAY, NONWORK, Finding

# The learned ranker's top cause replaces the rule class only at this probability or above.
# Below it, ranker and rules are a coin flip on the held-out synthetic bench (ml/README.md),
# so the explainable rule label is kept; the ranker's top 3 still go out in `causes`.
RANKER_MIN_P = 0.6

EQ = {
    "chiller": "Mərkəzi çiller və VRF soyutma",
    "ahu": "AHU ventilyasiyası və VAV",
    "heat": "Mərkəzi isitmə: qazanxana və nasoslar",
    "plug": "Fərdi elektrik qızdırıcıları və rozetkalar",
    "light": "İşıqlandırma, liftlər və İT avadanlıqları",
    "server": "Server otağının dəqiq kondisionerləri",
}

# class → (cause, equipment keys, action, fixability)
CLASSES: dict[str, tuple[str, list[str], str, float]] = {
    "NONWORK_SETBACK": (
        "Qeyri-iş günlərində HVAC/AHU həftəsonu (setback) rejiminə keçmir. Binada yalnız növbətçi heyət olsa da sərf iş günü gecəsindən yüksəkdir",
        ["ahu", "chiller"],
        "BMS-də qeyri-iş günü qrafikini və bayram təqvimini yoxlayın; Sentinel hər qeyri-iş gecəsi 02:00-da yükün setback səviyyəsinə düşdüyünü yoxlayır",
        0.9,
    ),
    "HOLIDAY_NOT_SETBACK": (
        "Bayram/qeyri-iş günündə sistemlər iş rejimində qalıb (təqvim BMS-ə yüklənməyib)",
        ["ahu", "chiller", "light"],
        "Bayramdan 1 gün əvvəl yoxlama siyahısı; ilk gecə 02:00 avtomatik yoxlama və eskalasiya",
        0.9,
    ),
    "NIGHT_COOLING_ON": (
        "Gecə soyutma (çiller/VRF) söndürülməyib",
        ["chiller"],
        "Çiller/VRF gecə qrafikini (taymer/kontaktor) bərpa edin; gecə yükü həddini Sentinel-də aktivləşdirin",
        0.9,
    ),
    "NIGHT_HEATING_ON": (
        "Gecə elektrik isitməsi/qızdırıcılar açıq qalıb",
        ["plug", "heat"],
        "Qızdırıcıları taymerli rozetkalara keçirin; qazanxana nasoslarının gecə rejimini yoxlayın",
        0.85,
    ),
    "NIGHT_LEFT_ON": (
        "Gecə ventilyasiya/işıqlandırma açıq qalıb",
        ["ahu", "light"],
        "AHU və işıqlandırma gecə qrafikini yoxlayın; hərəkət sensorları",
        0.9,
    ),
    "EARLY_START": (
        "HVAC səhər çox erkən işə düşür (start vaxtı/optimum start səhv qurulub)",
        ["ahu", "chiller", "heat"],
        "Start vaxtını 07:00–07:30-a çəkin; optimum-start alqoritmini xarici temperatura bağlayın",
        0.9,
    ),
    "EVENING_OVERRUN": (
        "İş saatından sonra HVAC/işıqlandırma vaxtında söndürülmür",
        ["ahu", "light", "chiller"],
        "Söndürmə vaxtını 18:30-a qoyun; axşam qalan işçilər üçün zona üzrə uzatma düyməsi",
        0.9,
    ),
    "ALLDAY_ON": (
        "Avadanlıq 24 saat fasiləsiz işləyib (qrafik söndürülüb və ya əl rejimində qalıb)",
        ["ahu", "chiller"],
        "BMS-də əl rejimi (override) jurnalını yoxlayın; əl rejiminə avtomatik bitmə vaxtı qoyun",
        0.9,
    ),
    "CHILLER_DEGRADATION": (
        "Çillerin səmərəliliyi tədricən düşür (kondensator çirklənməsi/freon itkisi) və ya setpoint aşağı salınıb. Artıq sərf gündən-günə artır",
        ["chiller"],
        "Çiller servisi: kondensator təmizliyi, freon təzyiqi, COP yoxlaması; setpoint dəyişiklik jurnalı",
        0.85,
    ),
    "CHILLER_FAULT": (
        "Çillerin pilləli idarəsi və ya soyutma setpoint xətası (eyni havada artıq soyutma)",
        ["chiller"],
        "Çiller ardıcıllığını (staging) və setpointləri yoxlayın; soyuq su temperaturunu 7→9 °C reset",
        0.85,
    ),
    "CHANGEOVER_OVERLAP": (
        "Keçid mövsümündə isitmə və soyutma eyni vaxtda işləyir və ya mülayim havada soyutma tam gücdədir",
        ["chiller", "heat", "ahu"],
        "Mövsüm keçidi qaydası: 7 günlük orta xarici temperatura görə çiller/qazanxana keçidi; eyni anda işləməyə blok",
        0.9,
    ),
    "PLUG_HEATERS": (
        "Fərdi elektrik qızdırıcıları: artım HVAC-ın start saatında yox, işçilər gələndə (09:00) başlayır",
        ["plug"],
        "Zonalar üzrə istilik komfortunu (mərkəzi isitmə) yoxlayın; qızdırıcıları taymerli rozetkaya keçirin",
        0.5,
    ),
    "HEATING_OVERRUN": (
        "İsitmə sistemində artıq iş və ya AHU qızdırıcısı ilə soyutmanın toqquşması",
        ["heat", "ahu"],
        "Qazanxana əyrisini (heating curve) və AHU qızdırıcı klapanlarını yoxlayın",
        0.8,
    ),
    "ONE_OFF": (
        "Birdəfəlik artım (tədbir, sınaq, avadanlığın əl ilə işə salınması)",
        ["ahu", "chiller", "light"],
        "Həmin gün üçün istismar jurnalını yoxlayın; təkrarlanarsa avtomatik bilet açılır",
        0.3,
    ),
    "BASELOAD_CREEP": (
        "Baza yükü tədricən artır: gecə və qeyri-iş saatlarında da daimi yük gündən-günə böyüyür (yeni daimi avadanlıq, söndürülməyən server/İT yükü, nasos və ya klapan nasazlığı)",
        ["light", "server"],
        "Gecə 02:00 baza yükünü həftəlik izləyin; son vaxtlar əlavə olunmuş daimi yükləri (server, nasos, kompressor) və klapanları yoxlayın",
        0.7,
    ),
    "SPIKE": (
        "Qısa müddətli pik (avadanlığın işə düşməsi, nasazlıq və ya sayğac xətası)",
        ["ahu", "chiller"],
        "Saatlıq jurnalı yoxlayın; təkrarlanarsa avadanlıq səviyyəsində ölçmə",
        0.3,
    ),
}



def _dec(x: float, digits: int = 1) -> str:
    """Azerbaijani decimal comma for evidence text (30,0 °C)."""
    return f"{x:.{digits}f}".replace(".", ",")

def _daily(df: pd.DataFrame, f: Finding) -> pd.Series:
    return pd.Series(f.excess_by_hour).groupby(df["date"].to_numpy()[f.hours]).sum().sort_index()


def _ramp(daily: pd.Series) -> float:
    """End/start ratio of a straight line fitted to the daily excess (1 = flat)."""
    if len(daily) < 8:
        return 1.0
    x = np.arange(len(daily), dtype=float)
    b, a = np.polyfit(x, daily.to_numpy(float), 1)
    start, end = a, a + b * x[-1]
    return float(end / start) if start > 0 else 1.0


def _onset_late(df: pd.DataFrame, f: Finding) -> bool:
    h = df["h"].to_numpy()[f.hours]
    ex = pd.Series(f.excess_by_hour).groupby(h).mean()
    if 8 not in ex.index or len(ex) < 4:
        return False
    rest = ex.drop(8).mean()
    return bool(rest > 0 and ex[8] < 0.4 * rest)


def _twin_days(df: pd.DataFrame, base: Baseline, f: Finding) -> str:
    """Same-weather comparison outside the finding: the evidence judges can verify."""
    if f.part in (NONWORK, ALLDAY) or f.kind != "run":
        return ""
    sel = df["work"].to_numpy() & (df["part"].to_numpy() == f.part) & base.clean
    day = pd.DataFrame({"date": df["date"].to_numpy()[sel], "kwh": df["kwh"].to_numpy()[sel],
                        "t": df["temp"].to_numpy()[sel]}).groupby("date").agg(k=("kwh", "mean"), t=("t", "mean"))
    t0 = f.detail.get("mean_temp", np.nan)
    far = (day.index < f.start - pd.Timedelta(days=7)) | (day.index > f.end + pd.Timedelta(days=7))
    tw = day[far & (np.abs(day["t"] - t0) <= 1.5)]
    if len(tw) < 3:
        return ""
    months = sorted({d.strftime("%m.%d") for d in tw.index})
    span = f"{tw.index.min():%d.%m}–{tw.index.max():%d.%m}" if len(tw) > 1 else months[0]
    return f"; eyni temperaturda {len(tw)} normal gün ({span}): {tw['k'].mean():.0f} kVt·saat/saat"


def classify(df: pd.DataFrame, base: Baseline, f: Finding, equipment: list[dict] | None = None,
             use_model: bool = True) -> Finding:
    t = f.detail.get("mean_temp", np.nan)
    daily = _daily(df, f)
    ramp = _ramp(daily)
    f.detail["ramp_ratio"] = round(ramp, 2)
    n_days = f.detail.get("n_days", 1)

    if f.kind == "nonwork_uplift":
        cls = "NONWORK_SETBACK"
    elif f.kind == "spike":
        cls = "SPIKE"
    elif f.kind == "allday" or f.part == ALLDAY:
        cls = "ALLDAY_ON"
    elif f.part == NONWORK:
        cls = "HOLIDAY_NOT_SETBACK"
    elif f.kind == "shoulder_hours":
        cls = "EARLY_START" if f.part in ("səhər tezdən", "gecə") and f.detail.get("hour", 0) < 12 else "EVENING_OVERRUN"
    elif f.part == "gecə":
        cls = "NIGHT_COOLING_ON" if t >= 20 else "NIGHT_HEATING_ON" if t <= 10 else "NIGHT_LEFT_ON"
    elif f.part == "səhər tezdən":
        cls = "EARLY_START"
    elif f.part == "axşam":
        cls = "EVENING_OVERRUN"
    elif n_days == 1:
        cls = "ONE_OFF"
    elif t >= 27 or (t >= 24 and ramp >= 1.3):
        cls = "CHILLER_DEGRADATION" if ramp >= 1.3 else "CHILLER_FAULT"
    elif t >= 14:
        cls = "CHANGEOVER_OVERLAP"
    else:
        cls = "PLUG_HEATERS" if _onset_late(df, f) else "HEATING_OVERRUN"

    f.detail["rule_cls"] = cls
    ranked = learned.rank(df, base.expected, f) if use_model else None
    if ranked:
        f.causes = ranked  # always the ranker's top 3, even when the label below stays the rule's
        if ranked[0]["code"] in CLASSES and ranked[0]["p"] >= RANKER_MIN_P:
            cls = ranked[0]["code"]
    else:  # no model (file or scikit-learn missing): the rule class, uncalibrated
        f.causes = [{"code": cls, "label_az": learned.LABELS_AZ.get(cls, cls), "p": None}]
    f.detail["cls_source"] = "rules" if cls == f.detail["rule_cls"] else "ranker"

    cause, eq_keys, action, fix = CLASSES[cls]
    f.cls, f.cause, f.action, f.fixability = cls, cause, action, fix
    f.equipment = "; ".join(EQ[k] for k in eq_keys)

    # plausibility cap: excess per hour vs the equipment group's average draw
    if equipment:
        names = {e["group"]: e for e in equipment}
        g = names.get(EQ[eq_keys[0]])
        if g:
            avg_kw = g["kwh"] / 8760
            per_h = f.kwh / max(len(f.hours), 1)
            f.detail["equipment_avg_kw"] = round(avg_kw, 1)
            f.detail["excess_vs_equipment"] = round(per_h / avg_kw, 2) if avg_kw else None

    d = f.detail
    if f.kind == "nonwork_uplift":
        ev = (f"Qeyri-iş günü orta {d['nonwork_mean']:.0f} kVt·saat/saat vs eyni temperaturda iş günü gecəsi "
              f"{d['workday_night_equiv']:.0f}; +{_dec(d['uplift_kwh_h'])} kVt·saat/saat, {d['n_days']} qeyri-iş günü")
    elif f.kind == "shoulder_hours":
        hrs = d.get("hours_of_day", [d.get("hour")])
        ev = (f"İş günü {', '.join(f'{h:02d}:00' for h in hrs)} saatlarında binada demək olar heç kim yoxdur, "
              f"amma sərf eyni günün gecəsindən +{_dec(d['uplift_kwh_h'])} kVt·saat/saat yüksəkdir ({d['n_days']} gün)")
    elif f.kind == "spike":
        ev = (f"{f.start:%Y-%m-%d} {d['first_hour']:02d}:00, {d['n_hours']} saat: {d['actual_mean']:.0f} vs gözlənilən "
              f"{d['expected_mean']:.0f} kVt·saat (z={f.z:.0f})")
    else:
        # the text is always computed from the row's final hours: a row relabelled or re-cut upstream can still carry
        # the statistics of its earlier shape in f.detail (those stay as they are, the learned steps read them)
        hrs = np.asarray(f.hours, int)
        act, exp_ = float(df["kwh"].to_numpy(float)[hrs].mean()), float(np.asarray(base.expected, float)[hrs].mean())
        sig = np.asarray(base.sigma, float)[hrs]
        zz = float((df["kwh"].to_numpy(float)[hrs] - np.asarray(base.expected, float)[hrs]).sum() / np.sqrt((sig ** 2).sum()))
        nd = int(len(np.unique(df["date"].to_numpy()[hrs])))
        tt = float(df["temp"].to_numpy(float)[hrs].mean())
        ev = (f"Orta {act:.0f} vs gözlənilən {exp_:.0f} kVt·saat/saat "
              f"({nd} gün, orta T {_dec(tt)} °C, z={zz:.0f})" + _twin_days(df, base, f))
        if ramp >= 1.5 and n_days >= 5:
            ev += f"; artıq sərf dövr ərzində {_dec(ramp)} dəfə artır"
    f.evidence = ev
    f.confidence = "yüksək" if f.z >= 20 else "orta" if f.z >= 8 else "aşağı"
    return f
