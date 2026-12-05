"""Generate artificial demo data only. Run from the repository root."""
from datetime import datetime,timedelta
from math import cos,pi
from pathlib import Path
import random,subprocess,sys
from openpyxl import Workbook
from scenario import LIGHTING_GROUP

out=Path("demo-data")
out.mkdir(exist_ok=True)
rng=random.Random(360)
wb=Workbook()
ws=wb.active
ws["A1"]="SİNTETİK DEMO"
ws["A9"]="2025"
ws.append(["Tarix","Saat","Elektrik enerjisi sərfiyyatı (kVt·saat)","Gün","Rejim","Temperatur","Say","Qeyd"])
total=0
for i in range(8760):
    t=datetime(2025,1,1)+timedelta(hours=i)
    off=t.weekday()>=5
    work=not off and 8<=t.hour<18
    temp=round(16-13*cos(i*2*pi/8760)-4*cos(t.hour*pi/12)+rng.uniform(-1,1),1)
    people=rng.randint(300,600) if work else rng.randint(1,7)
    extra=80 if i%641<6 else 0
    v=round(40+7*off+people*.22+max(0,temp-18)*(7 if work else .8)+extra+rng.uniform(-2,2),2)
    total+=v
    ws.append([t.date().isoformat(),t.strftime("%H:%M"),v,"Qeyri-iş günü" if off else "İş günü","Qeyri-iş günü" if off else "İş saatı" if work else "Qeyri-iş saatı",temp,people,"demo"])
wb.save(out/"hourly.xlsx")
wb=Workbook()
ws=wb.active
ws["A3"]="SİNTETİK DEMO"
ws.append(["Qrup","İllik kVt·saat","%"])
for key,p in zip(["Mərkəzi çiller və VRF soyutma","AHU ventilyasiyası və VAV","Mərkəzi isitmə: qazanxana və nasoslar","Fərdi elektrik qızdırıcıları və rozetkalar",LIGHTING_GROUP,"Server otağının dəqiq kondisionerləri"],[30,22,15,13,12,8]):
    ws.append([key,total*p/100,p])
ws.append(["CƏMİ",total,100])
wb.save(out/"equipment.xlsx")
subprocess.run([sys.executable,"frontend/build.py","--hourly",out/"hourly.xlsx","--equipment",out/"equipment.xlsx"],check=True)
