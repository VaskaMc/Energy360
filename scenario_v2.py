"""Reconcile annual equipment totals and hourly meter readings by matrix balancing."""
import argparse
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from scenario import excel_rows, LIGHTING_GROUP


def balance(weights, budgets, available):
    allocation = weights.copy()
    for _ in range(1000):
        allocation *= budgets / allocation.sum(axis=0)
        allocation *= (available / allocation.sum(axis=1))[:, None]
        if np.max(abs(allocation.sum(axis=0) - budgets)) < .001:
            return allocation
    raise ValueError("Infeasible hourly allocation")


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
    # Constant protected demand, assuming 25% of the shared lighting group is IT.
    fixed = (server+.25*group+.6*mixed)/len(data)
    available = meter-fixed
    if min(available)<=0:
        raise ValueError("Protected baseline exceeds meter. Review assumptions.")
    rooms = args.rooms*args.floors
    protected = np.minimum(1,(np.ceil(people/2)+12)/rooms)
    lit = np.where(work,.8,np.maximum(.15,protected))
    power = args.area * .008
    lighting = power*((1-args.common)*lit + args.common*np.where(work,.8,.25))
    scale = .55*group/lighting.sum()
    activity = .05 + people/max(1,people.max()) + work*.4
    cold = np.maximum(18-temp,0)
    hot = np.maximum(temp-22,0)
    weights = np.column_stack([activity*(.02+hot), activity, activity*(.02+cold),
                               activity*cold, lighting*scale, activity])
    budgets = np.array([cooling,air,heat,.4*mixed,.55*group,.20*group])
    loads = balance(weights,budgets,available)
    quiet = (~work) & (people<=10)
    avoidable = power*(1-args.common)*np.maximum(lit-protected,0)/lighting
    fractions = np.column_stack([quiet*(temp>22)*.10,quiet*.15,quiet*(temp<18)*.10,
                                 quiet*.20,(~work)*avoidable,np.zeros(len(data))])
    saved = loads*fractions
    gap = abs(loads.sum(axis=1)+fixed-meter).max()
    assert gap<1e-6 and np.all(saved>=0) and np.all(saved.sum(axis=1)<=available+1e-6)
    net = saved.sum()*.9
    lines = ["# Bakı · illik ssenari v2", "",
             f"{len(data)} saat · {meter.sum():,.2f} kWh. Mərkəzi HVAC {cooling+air+heat:,.2f} kWh ({(cooling+air+heat)/meter.sum():.2%}).",
             f"{args.floors} × {args.rooms} otaq, {args.area:g} m². Ümumi sahə {args.common:.0%}, otaq başına {(1-args.common)*args.area/rooms:.2f} m².",
             f"Qorunan sabit yük {fixed:.2f} kW. Server {server/len(data):.2f}, İT {.25*group/len(data):.2f}, rozetka {.6*mixed/len(data):.2f} kW.",
             f"İşıqlandırma ilkin {lighting.sum():.1f} kWh, scale={scale:.4f}, 8 W/m² üçün ekvivalent {8*scale:.2f} W/m². İllik büdcə sabit olduğundan sahə dəyişməsi təkbaşına illik yükü dəyişmir.",
             "", "| Qrup | İllik kWh | Brüt azalma kWh |","|---|---:|---:|"]
    for name,total,delta in zip(["Çiller/VRF","AHU/VAV","Mərkəzi isitmə","Fərdi qızdırıcı","İşıq","Lift"],budgets,saved.sum(axis=0)):
        lines.append(f"| {name} | {total:.2f} | {delta:.2f} |")
    lines.extend(["",f"10% geri artımdan sonra {net:.2f} kWh ({net/meter.sum():.2%}), 0,125 AZN/kWh ilə {net*.125:.2f} AZN. 15 000 AZN haqq çıxıldıqda {net*.125-15000:.2f} AZN.",
                  f"Saatlıq maksimum balans xətası {gap:.2e} kWh. İllik qrup xətası <0,001 kWh.",
                  "Saatlıq bölgü fərziyyədir. İllik qrup və saatlıq sayğac cəmləri növbə ilə balanslaşdırılır. Temperatur, iş rejimi və doluluq ilkin çəkiləri müəyyən edir. Qarışıq yükün 40%-i 18°C-dən aşağı qızdırıcılara ayrılır. İşıq/lift/İT bölgüsü 55/20/25%-dir.",
                  "İşdən kənar ≤10 nəfər olduqda 22°C-dən yuxarı soyutma və 18°C-dən aşağı isitmə 10%, hava sistemi 15%, fərdi qızdırıcı 20% azalır. İşıqda işdən sonra 15% otaq, ən azı hər iki nəfərə bir otaq və 12 əlavə otaq nəzərdə tutulur. Ümumi sahə işığı qorunur. Faizlər sınaq üçündür. Faktiki təsir ayrıca ölçülməlidir."])
    args.output.write_text("\n\n".join(lines[:5])+"\n"+"\n".join(lines[5:])+"\n",encoding="utf-8")
    print(net,net*.125,gap)


if __name__ == "__main__":
    main()
