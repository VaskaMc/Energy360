import pandas as pd, numpy as np
pd.set_option('display.width',250); pd.set_option('display.max_rows',500)
d=pd.read_pickle('d3.pkl'); d['date']=pd.to_datetime(d.date)
B=[('2025-01-15','2025-01-31'),('2025-04-07','2025-05-02'),('2025-06-23','2025-07-16'),('2025-08-12','2025-08-20'),('2025-08-25','2025-09-26'),('2025-11-03','2025-11-28')]
bad=np.zeros(len(d),bool)
for a,b in B: bad|=(d.date>=a)&(d.date<=b)
d['bad']=bad
best=None
for Th in [6,8,10,12]:
  for Tc in [18,20,21,22,23,24]:
    exp=np.zeros(len(d)); sse=0
    for (wk,h),g in d.groupby(['work','h']):
        X=lambda g: np.c_[np.ones(len(g)),g.occ,np.clip(Th-g.temp,0,None),np.clip(g.temp-Tc,0,None),np.clip(g.temp-Tc,0,None)**2]
        gm=g[~g.bad]; b=np.linalg.lstsq(X(gm),gm.kwh.values,rcond=None)[0]
        exp[g.index]=X(g)@b; sse+=((gm.kwh-X(gm)@b)**2).sum()
    if best is None or sse<best[0]: best=(sse,Th,Tc,exp)
print(best[:3]); d['e4']=best[3]; d['r4']=d.kwh-d.e4
d.to_pickle('d4.pkl')
w=d[d.work&d.h.between(8,17)]
day=w.groupby('date').agg(r=('r4','sum'),t=('temp','mean'))
print('clean-day work-hours daily resid std',day.r[~w.groupby('date').bad.first()].std().round(1))
for a,b in B:
    s=w[(w.date>=a)&(w.date<=b)]
    print(a,b, 'hourly excess profile:', s.groupby('h').r4.mean().round(0).tolist())
day['r']=day.r.round(0)
print(day[day.r.abs()>150].to_string())
