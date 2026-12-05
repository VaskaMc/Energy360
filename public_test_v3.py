from public_test_v2 import ROOT, CUT, HOUR, weather, windows, limits
import argparse
import csv
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean, median

import numpy as np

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
    test = [t for t in errors if t>=CUT]
    starts = test[:-5]
    assert len({t.hour for t in starts})==24
    corrected = errors.copy()
    # Refit on prior months only. Freeze the correction at the test boundary.
    for month in sorted({t.replace(day=1,hour=0) for t in features if t<CUT} | {CUT}):
        train = [t for t in features if t<month]
        if len(train)<672:
            continue
        beta = np.linalg.lstsq([features[t] for t in train],[errors[t] for t in train],rcond=None)[0]
        for t in features:
            if (month==CUT and t>=CUT) or (t<CUT and t.replace(day=1,hour=0)==month):
                corrected[t] = errors[t]-np.dot(features[t],beta)
    lines = ["# Robin · 24 başlanğıc saatı", "",
             "4 381 mümkün başlanğıcın hər biri ayrıca 6 saatlıq sınaqdır. Pəncərələr kəsişir. +0 sütunu ilkin hədd aşımlarıdır. Epizodlar üst-üstə düşən və bitişik pəncərələri birləşdirir. MAE vahidi kWh-dır.",
             "Tam kalibrasiya 2016-cı ildə ilk mövcud qalıqdan başlayır. Temperatur düzəlişi hər ay yalnız əvvəlki aylarla öyrədilir, minimum 672 saat, test başlananda dondurulur. Qısa variant v2-ni təkrar edir.","",
             "| Üsul | MAE | +0 | +10 | +25 | +40 | İlkin epizod |","|---|---:|---:|---:|---:|---:|"]
    split = datetime(2017,1,1)
    train = [t for t in features if t<split]
    beta = np.linalg.lstsq([features[t] for t in train],[errors[t] for t in train],rcond=None)[0]
    old = {t:e-np.dot(features[t],beta) if t in features else e for t,e in errors.items()}
    for name,series,short in [("V2 qısa",old,True),("V3 tam",corrected,False),("Temperatursuz",errors,False)]:
        cal = windows({t:e for t,e in series.items() if t<CUT and (not short or t>=split)})
        threshold = limits(cal,True)
        totals = windows({t:series[t] for t in test})
        signals = [t for t in starts if totals[t]>threshold(t)]
        episodes = sum(i==0 or t-signals[i-1]>6*HOUR for i,t in enumerate(signals))
        counts = [sum(totals[t]+6*extra>threshold(t) for t in starts) for extra in (0,10,25,40)]
        mae = mean(abs(series[t]) for t in test)
        lines.append(f"| {name} | {mae:.3f} | "+" | ".join(map(str,counts))+f" | {episodes} |")
    lines.extend(["","Hər əlavə yük sütunundan +0 sayını çıxmaq yeni siqnalları verir. Həqiqi israf etiketi yoxdur."])
    (ROOT/"public_results_v3.md").write_text("\n".join(lines)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
