import pandas as pd, numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
d=pd.read_pickle('d3.pkl'); d['date']=pd.to_datetime(d.date)
def part(h): return 'night' if (h>=23 or h<5) else 'early' if h<8 else 'wh' if h<18 else 'eve'
d['part']=d.h.map(part)
g=d.groupby(['date','part']).agg(k=('kwh','mean'),t=('temp','mean'),o=('occ','mean'),w=('work','first')).reset_index()
fig,ax=plt.subplots(5,1,figsize=(20,22))
for a,p in zip(ax,['night','early','eve']):
    s=g[g.part==p]
    a.scatter(s.date[s.w],s.k[s.w],s=8,label='work'); a.scatter(s.date[~s.w],s.k[~s.w],s=8,c='r',label='nonwork')
    a2=a.twinx(); a2.plot(s.date,s.t,'g',lw=.6); a.set_title(p); a.grid(); a.xaxis.set_major_locator(matplotlib.dates.WeekdayLocator(byweekday=0,interval=2))
    for l in a.get_xticklabels(): l.set_rotation(90); l.set_fontsize(7)
# each hour of the evening separately workdays
for hh,c in zip([18,19,20,21,22],['k','b','g','m','c']):
    s=d[d.work&(d.h==hh)]; ax[3].plot(s.date,s.kwh,'.',c=c,ms=3,label=str(hh))
ax[3].legend(); ax[3].set_ylim(0,250); ax[3].grid()
for hh,c in zip([5,6,7,8],['k','b','g','m']):
    s=d[d.work&(d.h==hh)]; ax[4].plot(s.date,s.kwh,'.',c=c,ms=3,label=str(hh))
ax[4].legend(); ax[4].grid(); ax[4].set_ylim(0,350)
plt.tight_layout(); plt.savefig('parts.png',dpi=55)
