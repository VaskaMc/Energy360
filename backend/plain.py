"""Plain words first: what is happening, what to do, who does it. Numbers stay in the finding as proof.

Every sentence here is a fixed template per cause class, filled only with values the engine already stored
(dates, part of day, the averages in the evidence). No language model writes them, so a sentence can never
carry a number the engine did not produce. The engine's own texts (`cause`, `evidence`, `action`) are not
changed: they stay in the official table and under "Ətraflı".
"""
from __future__ import annotations

import re

DEFAULT_WHAT = "Bina gözləniləndən çox enerji işlədib"
WHAT = {
    "NONWORK_SETBACK": "Qeyri-iş günlərində bina azaldılmış rejimə keçmir: boş binada sistemlər iş günü gecəsindən çox enerji işlədir",
    "HOLIDAY_NOT_SETBACK": "Bayram günü sistemlər adi iş günü kimi işləyib",
    "NIGHT_COOLING_ON": "Gecələr soyutma sistemi açıq qalıb",
    "NIGHT_HEATING_ON": "Gecələr isitmə və ya qızdırıcılar açıq qalıb",
    "NIGHT_LEFT_ON": "Gecələr ventilyasiya və ya işıqlar açıq qalıb",
    "EARLY_START": "Sistemlər səhər lazım olduğundan tez işə düşür",
    "EVENING_OVERRUN": "Axşamlar sistemlər iş bitəndən sonra da işləyir",
    "ALLDAY_ON": "Avadanlıq gecə-gündüz dayanmadan işləyib",
    "CHILLER_DEGRADATION": "Soyutma sistemi getdikcə daha çox enerji işlədib: çillerin səmərəliliyi düşür",
    "CHILLER_FAULT": "Soyutma sistemi lazım olduğundan çox enerji işlədib: çillerin ayarı pozulub və ya nasazlıq var",
    "CHANGEOVER_OVERLAP": "Keçid mövsümündə isitmə və soyutma eyni vaxtda işləyib",
    "PLUG_HEATERS": "Soyuq günlərdə otaqlarda fərdi elektrik qızdırıcıları işlədilib",
    "HEATING_OVERRUN": "İsitmə sistemi lazım olduğundan çox işləyib",
    "ONE_OFF": "Bir gün ərzində sərf gözləniləndən xeyli yüksək olub",
    "SPIKE": "Qısa müddətə sərf kəskin artıb",
    "BASELOAD_CREEP": "Binanın daimi yükü tədricən artıb: nəsə əlavə olunub və ya sönmür",
}

DEFAULT_DO = ["Həmin dövrün əməliyyat jurnalına baxın.", "Səbəbi yerində yoxlayın."]
DO = {
    "NONWORK_SETBACK": ["Bina idarəetmə sistemində (BMS) qeyri-iş günləri və bayramlar üçün qrafiki yoxlayın.",
                        "Həftəsonu ventilyasiya və soyutmanı azaldılmış rejimə keçirin."],
    "HOLIDAY_NOT_SETBACK": ["Bayram təqvimini bina idarəetmə sisteminə (BMS) yükləyin.",
                            "Bayramdan bir gün əvvəl sistemlərin azaldılmış rejimə keçəcəyini yoxlayın."],
    "NIGHT_COOLING_ON": ["Soyutma sisteminin gecə söndürülmə qrafikini (taymerini) bərpa edin.",
                         "Bir həftə gecə sərfinə baxın: əvvəlki səviyyəyə düşməlidir."],
    "NIGHT_HEATING_ON": ["Otaqlardakı qızdırıcıları taymerli rozetkalara keçirin.",
                         "Qazanxana nasoslarının gecə rejimini yoxlayın."],
    "NIGHT_LEFT_ON": ["Ventilyasiya və işıqlandırmanın gecə qrafikini yoxlayın.",
                      "Boş sahələrə hərəkət sensoru qoyun."],
    "EARLY_START": ["Sistemlərin səhər işə düşmə vaxtını 07:00–07:30-a çəkin.",
                    "Soyuq və isti günlərdə binanın 08:00-a hazır olduğunu yoxlayın."],
    "EVENING_OVERRUN": ["Sistemlərin söndürülmə vaxtını 18:30-a qoyun.",
                        "Axşam qalan işçilər üçün yalnız öz zonasını uzadan düymə nəzərdə tutun."],
    "ALLDAY_ON": ["Hansı avadanlığın gecə-gündüz işlədiyini yerində müəyyən edin.",
                  "Onu qrafikə və ya taymerə bağlayın."],
    "CHILLER_DEGRADATION": ["Çillerə servis çağırın: kondensatoru təmizlətdirin, freon təzyiqini yoxlatdırın.",
                            "Soyutma temperaturu ayarının dəyişdirilib-dəyişdirilmədiyinə baxın."],
    "CHILLER_FAULT": ["Çillerin temperatur ayarını və idarəetməsini yoxlayın.",
                      "Nasazlıq varsa, servis çağırın."],
    "CHANGEOVER_OVERLAP": ["İsitmə və soyutmanın eyni gündə işləməməsi üçün keçid qaydası qoyun.",
                           "Mülayim havada yalnız ventilyasiyadan istifadə edin."],
    "PLUG_HEATERS": ["Hansı otaqların soyuq olduğunu öyrənin və mərkəzi isitməni orada tənzimləyin.",
                     "Fərdi qızdırıcıları taymerli rozetkalara keçirin."],
    "HEATING_OVERRUN": ["Qazanxananın temperatur əyrisini və klapanları yoxlayın.",
                        "İsitmə ilə soyutmanın eyni vaxtda işləmədiyinə əmin olun."],
    "ONE_OFF": ["Həmin günün əməliyyat jurnalına baxın: tədbir, təmir və ya sınaq olubmu?",
                "Təkrarlanarsa, səbəbi yerində yoxlayın."],
    "SPIKE": ["Həmin saatda nəyin işə salındığını jurnaldan yoxlayın.",
              "Təkrarlanarsa, avadanlığın işə düşmə ardıcıllığına baxın."],
    "BASELOAD_CREEP": ["Son aylarda binaya hansı avadanlığın əlavə olunduğunu müəyyən edin.",
                       "Gecə saatlarında nəyin işlədiyini yerində yoxlayın."],
}

WHEN = {
    "gecə": "gecələr",
    "səhər tezdən": "səhər tezdən",
    "iş saatları": "iş saatlarında",
    "axşam": "axşamlar",
    "bütün gün": "gecə-gündüz",
    "qeyri-iş günü": "qeyri-iş günlərində",
}
# the other likely cause, named in a few words after "Digər ehtimal:"
SHORT = {
    "NONWORK_SETBACK": "qeyri-iş günlərində azaldılmış rejimin işləməməsi",
    "HOLIDAY_NOT_SETBACK": "bayram günü sistemlərin tam işləməsi",
    "NIGHT_COOLING_ON": "gecə açıq qalan soyutma",
    "NIGHT_HEATING_ON": "gecə açıq qalan isitmə",
    "NIGHT_LEFT_ON": "gecə açıq qalan ventilyasiya və ya işıqlar",
    "EARLY_START": "sistemlərin səhər tez işə düşməsi",
    "EVENING_OVERRUN": "sistemlərin axşam gec sönməsi",
    "ALLDAY_ON": "dayanmadan işləyən avadanlıq",
    "CHILLER_DEGRADATION": "çillerin səmərəliliyinin düşməsi",
    "CHILLER_FAULT": "çillerin ayarı və ya nasazlığı",
    "CHANGEOVER_OVERLAP": "isitmə və soyutmanın eyni vaxtda işləməsi",
    "PLUG_HEATERS": "fərdi elektrik qızdırıcıları",
    "HEATING_OVERRUN": "isitmənin artıq işləməsi",
    "ONE_OFF": "birdəfəlik hadisə",
    "SPIKE": "qısa pik",
    "BASELOAD_CREEP": "daimi yükün artması",
}
CONFIDENCE = {"yüksək": "yüksək", "orta": "orta", "aşağı": "aşağı"}
_TAG = re.compile(r"<[^>]+>")


def _text(markup: str) -> str:
    return _TAG.sub("", markup).replace(" ", " ").replace("&amp;", "&").strip()


def plain(e: dict) -> dict:
    """The plain-language view of one stored finding."""
    from . import report as R  # the PDF module owns the date words, the owner table and the evidence sentences

    cls = e.get("cause_class") or ""
    part = e.get("part_of_day") or ""
    when = WHEN.get(part, part)
    pct = None
    if m := R._RUN.search(e.get("evidence") or ""):
        act, exp = int(m["act"]), int(m["exp"])
        if exp > 0 and 3 <= round((act - exp) / exp * 100) <= 400:
            pct = round((act - exp) / exp * 100)
    per = R.period(e["start_date"], e["end_date"]).replace(" ", " ")
    fact = f"{R.az_cap(per)}, {when}" + (f": gözləniləndən {pct} % çox" if pct else "")
    chart = f"{R.az_cap(when)} bina gözləniləndən {pct} % çox enerji işlədib" if pct else f"{R.az_cap(when)}: faktiki və gözlənilən sərf"
    proof = [_text(p) for p in R.plain_evidence(e) if not p.startswith(("Etibarlılıq:", "İkinci yoxlama"))]  # both shown separately
    also = None  # the model is torn: name the other likely cause too
    ranked = [c for c in (e.get("causes") or []) if c.get("p") is not None]
    if ranked and ranked[0]["p"] < 0.6:
        other = next((c for c in ranked if c.get("code") != cls), None)
        if other:
            also = SHORT.get(other["code"])
    return dict(
        what=WHAT.get(cls, DEFAULT_WHAT),
        also=also or None,
        fact=fact,
        pct=pct,
        chart_title=chart,
        steps=DO.get(cls, DEFAULT_DO),
        who=R.WHO.get(cls, "Növbətçi mühəndis"),
        proof=proof,
        confidence=CONFIDENCE.get(e.get("confidence") or "", None),
    )


def approx(v: float) -> float:
    """A number for a sentence: 2 697 → 2 700, 613 → 610. Tables and exports keep the exact value."""
    a = abs(v)
    step = 100 if a >= 1000 else 10 if a >= 100 else 1
    return round(v / step) * step
