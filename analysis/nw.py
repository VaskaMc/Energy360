import pandas as pd, numpy as np
d=pd.read_pickle('d4.pkl')
off=d[d.work&((d.h<=6)|(d.h>=21))]
nw=d[~d.work].copy()
base=[]
for i,r in nw.iterrows():
    m=off[(abs(off.temp-r.temp)<=1)&(abs(off.ts-r.ts)<=pd.Timedelta(days=10))]
    base.append(m.kwh.median() if len(m)>=5 else np.nan)
nw['b']=base; nw['x']=nw.kwh-nw.b
nw['m']=nw.ts.dt.month
print(nw.groupby('m').x.mean().round(1).to_dict())
print('total nonwork excess',nw.x.sum().round(0),'n hours',nw.x.notna().sum())
# offhour spikes on workdays
o=d[d.work&~d.h.between(8,19)]
s=o.r4.std(); print('offhour spikes', o[o.r4>5*s][['ts','kwh','e4','r4']].round(1).to_string())
n=d[~d.work]; print('nonwork spikes', n[(n.kwh-n.kwh.rolling(48,center=True).median())>20][['ts','kwh']].to_string())
