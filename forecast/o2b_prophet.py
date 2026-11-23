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
DAY, WINDOW_D, RAMP = 1440, 21, 0.20

y = pd.read_csv(SRC, index_col='timestamp', parse_dates=True)['requests'].astype(float)
scale = y[SPLITS['train'][0]:SPLITS['train'][1]].diff().abs().mean()

def smape(a, f):
    d = np.abs(a) + np.abs(f)
    return 100 * np.mean(np.where(d == 0, 0, 2 * np.abs(a - f) / np.where(d == 0, 1, d)))

def rolling_prophet(start, end):
    out = pd.Series(np.nan, index=y[start:end].index)
    for day in pd.date_range(start, end, freq='D'):
        nxt = day + pd.Timedelta(days=1)
        if y[day:nxt - pd.Timedelta(minutes=1)].notna().sum() == 0:
            continue
        hist = y[day - pd.Timedelta(days=WINDOW_D):day - pd.Timedelta(minutes=1)].dropna().reset_index()
        hist.columns = ['ds', 'y']
        t = time.time()
        m = Prophet(growth='flat', daily_seasonality=True, weekly_seasonality=True, yearly_seasonality=False)
        m.fit(hist)
        idx = pd.date_range(day, nxt - pd.Timedelta(minutes=1), freq='min')
        out.update(pd.Series(m.predict(pd.DataFrame({'ds': idx}))['yhat'].clip(lower=0).to_numpy(), index=idx))
        print(f'  {day.date()} fit on {len(hist)} min: {time.time()-t:.0f}s', flush=True)
    return out

P = {s: rolling_prophet(*SPLITS[s]) for s in ('val', 'test')}

def frame(split, h):
    s, e = SPLITS[split]
    tgt = y[s:e].index
    p = P[split].reindex(y.index)
    a, now = y.reindex(tgt), y.shift(h).reindex(tgt)
    fc = {'persistence': now,
          'seasonal_naive_1d': y.shift(DAY).reindex(tgt),
          'prophet': p.reindex(tgt),
          'prophet_adj': (p.reindex(tgt) + (now - p.shift(h).reindex(tgt))).clip(lower=0)}
    ok = a.notna() & now.notna() & fc['seasonal_naive_1d'].notna() & fc['prophet'].notna() & fc['prophet_adj'].notna()
    return a, now, fc, ok

W = {}
for h in H:
    a, now, fc, ok = frame('val', h)
    W[h] = round(float(min(np.arange(0, 1.01, 0.1), key=lambda w: np.mean(np.abs(a[ok] - (w * fc['prophet'][ok] + (1 - w) * now[ok]))))), 1)

rows = []
for split in ('val', 'test'):
    for h in H:
        a, now, fc, ok = frame(split, h)
        fc['blend'] = W[h] * fc['prophet'] + (1 - W[h]) * now
        ramp = ok & (a >= (1 + RAMP) * now)
        for name, f in fc.items():
            err = (a[ok] - f[ok]).to_numpy()
            rows.append({'split': split, 'h_min': h, 'model': name, 'n': int(ok.sum()), 'n_ramp': int(ramp.sum()),
                         'MAE': np.mean(np.abs(err)), 'sMAPE': smape(a[ok].to_numpy(), f[ok].to_numpy()),
                         'MASE': np.mean(np.abs(err)) / scale,
                         'under_rate': np.mean(err > 0) * 100,
                         'ramp_shortfall': np.mean(np.maximum(a[ramp] - f[ramp], 0))})
        if split == 'test' and h == 2:
            pd.DataFrame({'actual': a, **fc}).to_csv(OUT / 'o2b_test_preds_h2.csv', index_label='timestamp')

res = pd.DataFrame(rows)
res.to_csv(OUT / 'o2b_metrics.csv', index=False)
pd.set_option('display.width', 160)
print(f'\nMASE scale: {scale:.2f} req/min   blend weight on prophet (chosen on val): {W}')
for split in ('val', 'test'):
    print(f'\n== {split} ==')
    print(res[res.split == split].pivot_table(index='model', columns='h_min', values=['MASE', 'sMAPE', 'ramp_shortfall']).round(2).to_string())
print('\nn / n_ramp:', res[res.model == 'persistence'].set_index(['split', 'h_min'])[['n', 'n_ramp']].to_dict('index'))
