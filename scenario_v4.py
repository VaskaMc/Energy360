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
    return top, excess, off, chronic["net_kwh"], sum(c["ekwh"] for c in clusters), len(clusters)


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
    top,excess,off,chronic,all_kwh,count = evidence(times,meter,temp,people,regimes,args.hourly)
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
    hvac = loads[:,:4].sum(axis=1)
    light = np.where(~off & ~work,loads[:,4]*avoidable,0)
    ahu = np.where((np.array([t.hour for t in times])==19)&~off,loads[:,1]*.15,0)
    lines = ["# Energy360 · kommersiya sınağı", "",
             f"İş günü axşam/gecə işığı {light.sum():.1f} kWh, 19-da AHU-nun 15%-i {ahu.sum():.1f} kWh. Gecikmə hər klasterin ilk siqnalından keçən təqvim saatıdır. 10% geri artım və 0,125 AZN/kWh qəbul edilib. Qeyri-iş günü üzrə pay texniki potensialla məhdudlaşdırılır.",
             "", "| Gecikmə | Qarşısı alınan | Xroniki pay | kWh | AZN | 15 bina | 25 bina | 100 min üçün bina |","|---|---|---|---:|---:|---:|---:|---:|"]
    for delay in (3,24):
        eligible = excess.copy()
        for c in top:
            for ep in c["sub_eps"]:
                i = int((ep.start-times[0]).total_seconds()/3600)
                stop = min(i+len(ep.weights),c["s"]+delay)
                if stop>i:
                    eligible[i:stop]=0
        for rate in (.5,.85):
            action = np.minimum(eligible*rate,hvac)
            combined = light+action+np.minimum(ahu,hvac-action)
            assert np.all(combined<=available+1e-6)
            for share in (.5,1):
                extra = min(np.maximum(0,potential[off]-combined[off]).sum(),share*max(0,chronic-excess[off].sum()))
                kwh = .9*(combined.sum()+extra)
                azn = kwh*.125
                lines.append(f"| {delay} saat | {rate:.0%} | {share:.0%} | {kwh:.1f} | {azn:.2f} | {15*azn-15000:.0f} | {25*azn-15000:.0f} | {int(np.ceil(115000/azn))} |")
    lines.extend(["","Portfel sütunları eyni nəticə verən binalar üçün 15 000 AZN ümumi illik haqq çıxıldıqdan sonra qalan AZN-dir. Quraşdırma, əməyin dəyəri və əlavə avadanlıq ayrıca hesablanmalıdır. 85% qarşısıalınma və 3 saat reaksiya nikbin fərziyyələrdir. Klasterin təkrarlanan hissələrində bir müdaxilənin qüvvədə qaldığı qəbul edilir."])
    args.output.write_text("\n".join(lines)+"\n",encoding="utf-8")


if __name__ == "__main__":
    main()
