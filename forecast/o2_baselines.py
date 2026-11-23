import logging, sys, time
from pathlib import Path
import numpy as np, pandas as pd
from prophet import Prophet
logging.getLogger('cmdstanpy').setLevel(logging.WARNING)

SRC = sys.argv[1] if len(sys.argv) > 1 else 'data/processed/nasa_per_minute.csv'
OUT = Path('results'); OUT.mkdir(exist_ok=True)
SPLITS = {'train': ('1995-07-01', '1995-07-24 23:59'),
          'val':   ('1995-07-25', '1995-07-31 23:59'),
          'test':  ('1995-08-01', '1995-08-31 23:59')}
H = [1, 2, 5, 10]
DAY = 1440

y = pd.read_csv(SRC, index_col='timestamp', parse_dates=True)['requests'].astype(float)
tr = y[SPLITS['train'][0]:SPLITS['train'][1]]
scale = tr.diff().abs().mean()

def smape(a, f):
    d = np.abs(a) + np.abs(f)
    return 100 * np.mean(np.where(d == 0, 0, 2 * np.abs(a - f) / np.where(d == 0, 1, d)))

def fit_prophet(end):
    t = time.time()
    hist = y[:end].dropna().reset_index()
    hist.columns = ['ds', 'y']
    m = Prophet(daily_seasonality=True, weekly_seasonality=True, yearly_seasonality=False)
    m.fit(hist)
    p = m.predict(pd.DataFrame({'ds': y.index}))['yhat'].clip(lower=0).to_numpy()
    print(f'  prophet fit up to {end}: {time.time()-t:.0f}s')
    return pd.Series(p, index=y.index)

P = {'val': fit_prophet(SPLITS['train'][1]), 'test': fit_prophet(SPLITS['val'][1])}

rows = []
for split in ('val', 'test'):
    s, e = SPLITS[split]
    tgt = y[s:e].index
    p = P[split]
    for h in H:
        a = y.reindex(tgt)
        now = y.shift(h).reindex(tgt)
        fc = {'persistence': now,
              'seasonal_naive_1d': y.shift(DAY).reindex(tgt),
              'prophet': p.reindex(tgt),
              'prophet_adj': (p.reindex(tgt) + (now - p.shift(h).reindex(tgt))).clip(lower=0)}
        ok = a.notna() & now.notna() & fc['seasonal_naive_1d'].notna()
        for name, f in fc.items():
            err = (a[ok] - f[ok]).to_numpy()
            rows.append({'split': split, 'h_min': h, 'model': name, 'n': int(ok.sum()),
                         'MAE': np.mean(np.abs(err)), 'sMAPE': smape(a[ok].to_numpy(), f[ok].to_numpy()),
                         'MASE': np.mean(np.abs(err)) / scale})
        if split == 'test' and h == 2:
            pd.DataFrame({'actual': a, **fc}).to_csv(OUT / 'o2_test_preds_h2.csv', index_label='timestamp')

res = pd.DataFrame(rows)
res.to_csv(OUT / 'o2_metrics.csv', index=False)
pd.set_option('display.width', 120)
print(f'\nMASE scale (train 1-step naive MAE): {scale:.2f} req/min')
for split in ('val', 'test'):
    print(f'\n== {split} ==')
    print(res[res.split == split].pivot_table(index='model', columns='h_min', values=['sMAPE', 'MASE']).round(2).to_string())
print('\nn per horizon:', res[res.model == 'persistence'].set_index(['split', 'h_min'])['n'].to_dict())
