"""Run from Energy360 with python -m backend.check_plain [hourly.xlsx equipment.xlsx].

The plain-language layer (backend/plain.py): every cause class × part of day × evidence form gives complete
sentences, and no jargon from the wording table reaches the first level of the screen. With a workbook, the
sentences of a real analysis are printed and checked too."""
import itertools
import re
import sys
from pathlib import Path

from e360.causes import LABELS_AZ, PARTS

from .plain import DO, SHORT, WHAT, plain

BANNED = ("z=", "z =", "CUSUM", "OOF", "NMBE", "ASHRAE", "IPMVP", "BDG2", "setback", "setpoint", "Sentinel", "{", "}")
EVIDENCE = [
    "Orta 599 vs gözlənilən 472 kVt·saat/saat (17 gün, orta T 30,0 °C, z=39); eyni temperaturda 17 normal gün (24.07–15.08): 465 kVt·saat/saat; artıq sərf dövr ərzində 2,1 dəfə artır",
    "Qeyri-iş günü orta 46 kVt·saat/saat vs eyni temperaturda iş günü gecəsi 40; +5,7 kVt·saat/saat, 125 qeyri-iş günü",
    "2025-03-04 14:00, 2 saat: 610 vs gözlənilən 380 kVt·saat (z=12)",
    "",
]


def check(e, p):
    texts = [p["what"], p["fact"], p["chart_title"], p["who"], *p["steps"], *([p["also"]] if p["also"] else [])]
    assert all(t and t.strip() for t in texts), (e["cause_class"], p)
    assert len(p["steps"]) >= 2
    for t in texts + p["proof"]:
        bad = [b for b in BANNED if b in t]
        bad += re.findall(r"\b(?:None|nan)\b", t)  # an unfilled value
        assert not bad, (e["cause_class"], bad, t)
    assert not any(p[k][0].islower() for k in ("what", "fact", "chart_title")), p  # a sentence starts with a capital or a date


def main():
    assert set(WHAT) == set(DO) == set(SHORT) == set(LABELS_AZ), "a cause class has no sentence"
    n = 0
    for cls, part, ev in itertools.product(list(LABELS_AZ) + ["UNKNOWN"], PARTS, EVIDENCE):
        for causes in (None, [dict(code=cls, label_az="x", p=0.5), dict(code="CHILLER_FAULT", label_az="y", p=0.4)]):
            e = dict(cause_class=cls, part_of_day=part, evidence=ev, start_date="2025-06-23", end_date="2025-07-16",
                     confidence="orta", signal_z=12, causes=causes, peer_hours=[], reference_hour=None)
            check(e, plain(e))
            n += 1
    print(f"PASS  {n} class × part × evidence combinations give complete, jargon-free sentences")
    if len(sys.argv) >= 2:
        from .analysis import analyze
        from .main import Building

        r = analyze(Path(sys.argv[1]), Path(sys.argv[2]) if len(sys.argv) > 2 else None, Building(name="A binası"))
        for e in r["episodes"]:
            p = plain(e)
            check(e, p)
            print(f"  {e['ep_id']}. {p['what']}. {p['fact']}. → {p['steps'][0]} ({p['who']})")
        print(f"PASS  {len(r['episodes'])} findings of {Path(sys.argv[1]).name}")


if __name__ == "__main__":
    main()
