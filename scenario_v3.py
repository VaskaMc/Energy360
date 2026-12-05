"""Reconcile annual equipment totals and hourly meter readings by matrix balancing."""
import argparse
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from scenario import excel_rows, LIGHTING_GROUP


from scenario_v2 import balance
import detector_v2 as detector


def evidence(times, meter, temp, people, regimes, workbook):
    hours = np.array([t.hour for t in times])
    design = detector.build_design_matrix(regimes, hours, temp, people)
    pred, sigma = detector.run_oof_12m(times, meter, regimes, hours, np.arange(len(times))//24, design)
    off = regimes == "Qeyri-iş günü"
    calendar = detector.er.load_offday_calendar(workbook)
    clusters, _, _ = detector.detect_and_cluster(times, meter-pred, sigma, is_offday=calendar, max_rows=10000)
    top = sorted(clusters, key=lambda c: -c["sz"]*np.log1p(c["ekwh"]))[:24]
    excess = np.zeros(len(times))
    for cluster in top:
        for episode in cluster["sub_eps"]:
            i = int((episode.start-times[0]).total_seconds()/3600)
            excess[i:i+len(episode.weights)] = episode.weights
    days = np.where(off,"Qeyri-iş günü","İş günü")
    chronic = detector.measure_chronic_offday(times,meter,days,temp,people,hours)
    return excess, off, chronic["net_kwh"], sum(c["ekwh"] for c in clusters), len(clusters)


def main():
    parser = argparse.ArgumentParser()
    for name in ("hourly", "equipment"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--area", type=float, default=18600)
    parser.add_argument("--floors", type=int, default=12)
    parser.add_argument("--rooms", type=int, default=55)
    parser.add_argument("--common", type=float, default=.2)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_suffix(".md"))
    args = parser.parse_args()
    if not (0 <= args.common < 1 and min(args.rooms,args.floors,args.area)>0 and np.isfinite(args.area)):
        parser.error("Invalid geometry")
    data = excel_rows(args.hourly, 11)
    times = [datetime.fromisoformat(f"{r[0]}T{r[1]}") for r in data]
    start = datetime(times[0].year, 1, 1)
    if times[-1]+timedelta(hours=1)!=start.replace(year=start.year+1) or any(
            t != start+timedelta(hours=i) for i,t in enumerate(times)):
        raise ValueError("Expected complete hourly year")
    meter,temp,people = np.array([(r[2],r[5],r[6]) for r in data],float).T
    if not np.isfinite([meter,temp,people]).all() or min(people)<0:
        raise ValueError("Invalid measurements")
    if any(r[4] not in {"İş saatı","Qeyri-iş saatı","Qeyri-iş günü"} for r in data):
        raise ValueError("Unknown schedule")
    work = np.array([r[4]=="İş saatı" for r in data])
    totals = {k:v for k,v,_ in excel_rows(args.equipment,5)}
    cooling = totals["Mərkəzi çiller və VRF soyutma"]
    air = totals["AHU ventilyasiyası və VAV"]
    heat = totals["Mərkəzi isitmə: qazanxana və nasoslar"]
    mixed = totals["Fərdi elektrik qızdırıcıları və rozetkalar"]
    group = totals[LIGHTING_GROUP]
    server = totals["Server otağının dəqiq kondisionerləri"]
    if abs(sum([cooling,air,heat,mixed,group,server])-meter.sum())>.01:
        raise ValueError("Annual totals disagree")
    if min(meter)<0:
        raise ValueError("Negative meter")
    # Server and IT share follow the meter when the load falls below their typical level.
    target = server + .25*group
    cap = meter*.8
    low, high = 0., float(cap.max())
    if cap.sum()<target:
        raise ValueError("Annual protected budget infeasible")
    for _ in range(60):
        mid = (low+high)/2
        if np.minimum(cap,mid).sum()<target:
            low=mid
        else:
            high=mid
    fixed = np.minimum(cap,high)
    available = meter-fixed
    rooms = args.rooms*args.floors
    protected = np.minimum(1,(np.ceil(people/2)+12)/rooms)
    lit = np.where(work,.8,np.maximum(.15,protected))
    power = args.area * .008
    lighting = power*((1-args.common)*lit + args.common*np.where(work,.8,.25))
    scale = .55*group/lighting.sum()
    activity = .05 + people/max(1,people.max()) + work*.4
    cold = np.maximum(18-temp,0)
    hot = np.maximum(temp-22,0)
    weights = np.column_stack([activity*np.maximum(temp-12,0)*(1+hot),activity,
                               activity*(.02+cold),activity*cold,lighting*scale,activity,.25+activity])
    budgets = np.array([cooling,air,heat,.4*mixed,.55*group,.20*group,.6*mixed])
    loads = balance(weights,budgets,available)
    regimes = np.array([r[4] for r in data])
    excess,off,chronic,all_kwh,count = evidence(times,meter,temp,people,regimes,args.hourly)
    evening = (~off) & np.isin([t.hour for t in times],[18,19])
    # Savings are constrained by both equipment potential and the observed signal.
    avoidable = power*(1-args.common)*np.maximum(lit-protected,0)/lighting
    fractions = np.column_stack([.10*(temp>12),np.full(len(data),.15),.10*(temp<18),
                                 .20*(temp<18),(~work)*avoidable,np.zeros((len(data),2))])
    potential = (loads*fractions).sum(axis=1)
    episodic = np.minimum(potential,excess)
    chronic_room = (potential-episodic)[off].sum()
    assert np.all(episodic<=meter+1e-7) and np.all(loads[temp<12,0]==0)
    assert np.max(abs(loads.sum(axis=1)+fixed-meter))<1e-6
    lines = ["# A-003 ilə uzlaşdırma · v3", "",
             f"İlk 24 epizod {excess.sum():.2f} kWh, bütün {count} epizod {all_kwh:.2f} kWh, qeyri-iş günü üzrə fərq {chronic:.2f} kWh. İlk 24-də qeyri-iş gününə düşən hissə {excess[off].sum():.2f} kWh.",
             f"Server və İT illik {target:.2f} kWh, saatlıq maksimum {high:.2f} kWh, sayğacın ən çox 80%-i. Minimum qalan yük {available.min():.2f} kWh. Rozetkalar doluluqla dəyişir. İşıq miqyası {scale:.4f}.",
             f"12°C-dən aşağı çiller 0 kWh. {evening.sum()} axşam saatı yoxlandı. Axşam epizod potensialı {episodic[evening].sum():.2f}, iş saatları {episodic[work].sum():.2f} kWh (brüt).",
             "İllik qrup cəmləri və saatlıq sayğac üzrə balans. Qarışıq qrupun 40%-i qızdırıcı, işıq qrupunun 55%-i işıq, 25%-i İT. Soyutma və isitmə üçün 10%, ventilyasiya 15%, qızdırıcı 20%, işıq üçün boş otaq payı sınaq hədləridir. Hər epizod saatında fərq və texniki potensialın kiçiyi götürülür.",
             "Xroniki fərq iş günü gecələri ilə müqayisədən gəlir. Gündüz ehtiyacları fərqləndiyi üçün ayrıca həssaslıq sınağı aparılır. Qeyri-iş günündə epizod payı çıxılır. 10% geri artım, 0,125 AZN/kWh. Bunlar şərti hesablamalardır.", "",
             "| Xroniki fərqin aradan qaldırılan payı | Xalis kWh | AZN |","|---|---:|---:|"]
    for share in (0,.25,.5,1):
        extra = min(chronic_room,share*max(0,chronic-excess[off].sum()))
        net = .9*(episodic.sum()+extra)
        lines.append(f"| {share:.0%} | {net:.2f} | {net*.125:.2f} |")
    args.output.write_text("\n".join(lines)+"\n",encoding="utf-8")
    print(*lines[-4:])


if __name__ == "__main__":
    main()
