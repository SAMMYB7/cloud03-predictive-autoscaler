import json, sys, time
from pathlib import Path
import numpy as np, pandas as pd, torch, torch.nn as nn
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt

SRC = sys.argv[1] if len(sys.argv) > 1 else 'data/processed/nasa_per_minute.csv'
M = json.loads(Path('models/lstm_meta.json').read_text())
LOOK, HID, H = M['look_back_min'], M['hidden'], M['horizons_min']
FIG = Path('results/figures')

class Net(nn.Module):
    def __init__(s):
        super().__init__(); s.lstm = nn.LSTM(3, HID, batch_first=True); s.out = nn.Linear(HID, len(H))
    def forward(s, x):
        return s.out(s.lstm(x)[0][:, -1])

net = Net(); net.load_state_dict(torch.load('models/lstm_final.pt')); net.eval()
y = pd.read_csv(SRC, index_col='timestamp', parse_dates=True)['requests'].astype(float)
T = y.index
xn = (np.log1p(y.to_numpy()) - M['log1p_mean']) / M['log1p_std']
tod = 2 * np.pi * (T.hour * 60 + T.minute) / 1440
feat = np.stack([xn, np.sin(tod), np.cos(tod)], 1).astype(np.float32)
win = np.lib.stride_tricks.sliding_window_view(feat, LOOK, axis=0).transpose(0, 2, 1)
origin = np.arange(LOOK - 1, len(T)); ok = ~np.isnan(win[:, :, 0]).any(1)
pred = np.full((len(T), len(H)), np.nan)
with torch.no_grad():
    idx = np.where(ok)[0]
    for i in range(0, len(idx), 4096):
        b = idx[i:i + 4096]; pred[origin[b]] = net(torch.tensor(win[b])).numpy()
pred = np.clip(np.expm1(pred * M['log1p_std'] + M['log1p_mean']), 0, None)

j, h = H.index(2), 2
s, e = M['splits']['test']
tg = y[s:e].index
df = pd.DataFrame({'actual': y.reindex(tg), 'persistence': y.shift(h).reindex(tg),
                   'snaive': y.shift(1440).reindex(tg),
                   'lstm': pd.Series(pred[:, j], index=T).shift(h).reindex(tg)}).dropna().drop(columns='snaive')
mae = (df.actual - df.lstm).abs().mean()
df.to_csv('results/o2f_test_preds_h2_frozen.csv', index_label='timestamp')
print(f'frozen model (seed {M["seed"]}, look {LOOK}, hidden {HID}): test h=2 MAE {mae:.4f}  n={len(df)}')

with torch.no_grad():
    x = torch.tensor(win[idx[-1:]]); t = time.perf_counter()
    for _ in range(200): net(x)
    print(f'single-forecast latency: {(time.perf_counter()-t)/200*1000:.2f} ms')

day = df.actual.resample('D').sum().idxmax()
z = df[day + pd.Timedelta(hours=6):day + pd.Timedelta(hours=11)]
fig, ax = plt.subplots(figsize=(7, 3))
ax.plot(z.index, z.actual, lw=0.9, color='k', label='Actual')
ax.plot(z.index, z.persistence, lw=0.8, ls='--', color='tab:orange', label='Persistence (same as 2 min ago)')
ax.plot(z.index, z.lstm, lw=1.6, color='tab:blue', label='LSTM, 2 min ahead')
ax.set_ylabel('Requests / min'); ax.set_title(f'Morning ramp on the busiest test day ({day.date()}, 06:00-11:00)', fontsize=9)
ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter('%H:%M')); ax.legend(fontsize=7, frameon=False, loc='upper left'); fig.tight_layout()
for ext in ('png', 'pdf'): fig.savefig(FIG / f'forecast_morning_ramp.{ext}', dpi=200)
print(f'saved {FIG}/forecast_morning_ramp.(png|pdf)')
