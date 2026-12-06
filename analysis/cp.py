import pandas as pd, numpy as np
pd.set_option('display.width',250); pd.set_option('display.max_rows',500)
d=pd.read_pickle('dk.pkl')
def design(g,Th,Tc): return np.c_[np.ones(len(g)),g.occ,np.clip(Th-g.temp,0,None),np.clip(g.temp-Tc,0,None)]
def fit(d,mask,Th,Tc):
    exp=np.zeros(len(d)); sse=0
    for (wk,h),g in d.groupby(['work','h']):
        gm=g[mask[g.index]]
        X=design(gm,Th,Tc); b=np.linalg.lstsq(X,gm.kwh.values,rcond=None)[0]
        exp[g.index]=design(g,Th,Tc)@b; sse+=((gm.kwh.values-X@b)**2).sum()
    return exp,sse
mask=np.ones(len(d),bool)
for it in range(4):
    best=None
    for Th in [8,10,12,14,16]:
        for Tc in [16,18,20,22,24]:
            e,s=fit(d,mask,Th,Tc)
            if best is None or s<best[0]: best=(s,Th,Tc,e)
    s,Th,Tc,e=best; r=d.kwh-e
    sig=r[mask].groupby([d.work,d.h]).std()
    z=r/ d.set_index(['work','h']).index.map(sig).values
    # flag days: daily mean z within part > 1.5
    mask=np.abs(z)<2.5
    dz=pd.Series(z).groupby(d.date).transform('mean')
    mask&=np.abs(dz)<1.0
    print(it,Th,Tc,round(s),mask.mean())
d['e3']=e; d['r3']=r; d['z3']=z
d.to_pickle('d3.pkl')
print(sig.unstack(0).round(1).T.to_string())
