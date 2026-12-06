import pandas as pd, numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
d=pd.read_pickle('dk.pkl')
fig,ax=plt.subplots(1,3,figsize=(24,22))
for a,col,v in [(ax[0],'kwh',None),(ax[1],'res2',60),(ax[2],'res2',15)]:
    M=d.pivot(index='date',columns='h',values=col)
    if v: im=a.imshow(M.values,aspect='auto',cmap='RdBu_r',vmin=-v,vmax=v)
    else: im=a.imshow(np.log(M.values),aspect='auto',cmap='viridis')
    a.set_yticks(range(0,365,7)); a.set_yticklabels([str(x)[5:] for x in M.index[::7]],fontsize=7); plt.colorbar(im,ax=a); a.set_title(f'{col} {v}')
    a.set_xticks(range(24))
    nw=d.groupby('date').work.first().values
    for i,w in enumerate(nw):
        if not w: a.plot([-1.2],[i],'k.',ms=3,clip_on=False)
plt.tight_layout(); plt.savefig('heat.png',dpi=55)
