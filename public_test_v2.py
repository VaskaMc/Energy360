"""Robin benchmark. Run with --weather pointing at BDG2 v1.0 weather.csv."""
import argparse
import csv
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean, median, quantiles

import numpy as np

ROOT = Path(__file__).resolve().parent
CUT = datetime(2017,7,2,6)
HOUR = timedelta(hours=1)


def group(t):
    return t.weekday()>=5,t.hour


def weather(path):
    values = defaultdict(list)
    with path.open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row["site_id"]=="Robin" and row["airTemperature"].strip():
                values[datetime.fromisoformat(row["timestamp"])].append(float(row["airTemperature"]))
    return {t:mean(v) for t,v in values.items()}


def windows(errors):
    return {t:sum(errors[t+i*HOUR] for i in range(6)) for t in errors
            if all(t+i*HOUR in errors for i in range(6))}


def limits(errors,local):
    buckets = defaultdict(list)
    for t,e in errors.items():
        buckets[group(t) if local else None].append(e)
    thresholds = {k:quantiles(v,n=100,method="inclusive")[98] for k,v in buckets.items()}
    return lambda t:thresholds[group(t) if local else None]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--weather",type=Path,required=True)
    temperatures = weather(parser.parse_args().weather)
    with (ROOT/"public.csv").open(encoding="utf-8-sig") as f:
        meter = {datetime.fromisoformat(r["timestamp"]):float(r["kwh"]) for r in csv.DictReader(f)}
    errors, features = {}, {}
    for t in sorted(meter):
        past = [t-i*168*HOUR for i in range(1,9) if t-i*168*HOUR in meter]
        if len(past)<5 or t-168*HOUR not in meter:
            continue
        errors[t] = meter[t]-median(meter[p] for p in past)
        history = [temperatures[p] for p in past if p in temperatures]
        if t in temperatures and len(history)>=4:
            current, typical = temperatures[t],median(history)
            features[t] = [max(0,current-k)-max(0,typical-k) for k in (-50,15,22)]
    # Fit the weather correction before 2017. Calibrate both local models on identical dates.
    split = datetime(2017,1,1)
    train = [t for t in features if t<split]
    beta = np.linalg.lstsq([features[t] for t in train],[errors[t] for t in train],rcond=None)[0]
    corrected = {t:e-np.dot(features[t],beta) if t in features else e for t,e in errors.items()}
    test = [t for t in errors if t>=CUT]
    starts = [test[i] for i in range(100,3700,300)]
    assert len(test)==4386 and len(starts)==12
    lines = ["# Robin · eyni 4 386 test saatı və 12 interval",
             f"2017-07-02 06:00-dan başlayır. Temperatur {len(set(meter)&set(temperatures))} saatda var. Testdə {sum(t not in features for t in test)} saat üçün median ehtiyat proqnozudur.",
             "BDG2 v1.0 weather.csv, Robin. Təkrar temperaturun ortası götürülür. 2016-da cari temperaturun son 8 həftənin eyni saatındakı median temperaturdan fərqi üzrə hissəli reqressiya qurulur (15 və 22°C). Lokal hədlər 2017-ci ilin testdən əvvəlki hissəsində həftəiçi/həftəsonu və başlanğıc saatı üzrə 99-cu persentildir.",
             "Hər xanada 12 sınaqdan saatlıq/cəm üsulu ilə aşkarlanan say göstərilir. Saatlıq üsul 6 saatdan azı 3-də hədd aşımı tələb edir. Son sütun ilkin testdə həddi aşan üst-üstə düşə bilən 6 saatlıq pəncərələrdir.",
             "", "| Model | MAE kWh | +0 | +10 | +25 | +40 | İlkin pəncərə |","|---|---:|---:|---:|---:|---:|---:|"]
    for label,series,local in [("V1",errors,False),("Lokal",errors,True),("Lokal + temperatur",corrected,True)]:
        cal = {t:e for t,e in series.items() if t<CUT and (not local or t>=split)}
        single,block = limits(cal,local),limits(windows(cal),local)
        sums = windows({t:series[t] for t in test})
        counts = []
        for extra in (0,10,25,40):
            hourly = sum(sum(series[t+i*HOUR]+extra>single(t+i*HOUR) for i in range(6))>=3 for t in starts)
            total = sum(sums[t]+6*extra>block(t) for t in starts)
            counts.append(f"{hourly}/{total}")
        if not local:
            assert counts==["0/0","0/1","2/4","12/12"]
        native = sum(v>block(t) for t,v in sums.items())
        lines.append(f"| {label} | {mean(abs(series[t]) for t in test):.3f} | "+" | ".join(counts)+f" | {native}/{len(sums)} |")
    lines.extend(["", "V1 bütün əvvəlki tarixçədə kalibrə olunub. Lokal modellərin öz aralarındakı fərq temperaturun təsirini göstərir. 12 interval 300 saat ara ilə seçildiyindən yalnız iki başlanğıc saatını əhatə edir. Təbii siqnalların həqiqi səbəbi məlum deyil."])
    (ROOT/"public_results_v2.md").write_text("\n".join(lines)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
