import pandas as pd, numpy as np
d=pd.read_pickle('d4.pkl')
B=[('2025-01-09','2025-01-09'),('2025-01-15','2025-01-31'),('2025-02-05','2025-02-05'),('2025-04-07','2025-05-06'),('2025-06-23','2025-07-16'),('2025-08-12','2025-08-20'),('2025-08-25','2025-09-26'),('2025-11-03','2025-11-06'),('2025-11-12','2025-11-28')]
for a,b in B:
    s=d[d.work&(d.date>=a)&(d.date<=b)]
    print(a,b,'wh8-17',round(s[s.h.between(8,17)].r4.sum()),'h18-22',round(s[s.h.between(18,22)].r4.sum()),'night/early',round(s[(s.h<8)|(s.h>22)].r4.sum()),
      'days',s.date.nunique(),'mean kWh/h wh',round(s[s.h.between(8,17)].kwh.mean()),'exp',round(s[s.h.between(8,17)].e4.mean()),'T',round(s.temp.mean(),1))
