import pandas as pd, numpy as np, sys
d=pd.read_excel(sys.argv[1],header=9)
d.columns=['date','hour','kwh','daytype','hourtype','temp','occ','note']
d['ts']=pd.to_datetime(d['date'].astype(str)+' '+d['hour'].astype(str))
d['h']=d.ts.dt.hour; d['dow']=d.ts.dt.dayofweek; d['work']=(d.daytype=='İş günü')
d.to_pickle(sys.argv[2])
print(d.shape, d.kwh.sum(), d.ts.is_unique, d.isna().sum().to_dict())
print(d.describe().to_string())
