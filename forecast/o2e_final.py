import json, os, sys, time
from pathlib import Path
import numpy as np, pandas as pd, torch, torch.nn as nn
from scipy import stats
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt

SRC = sys.argv[1] if len(sys.argv) > 1 else 'data/processed/nasa_per_minute.csv'
RES, FIG, MOD = Path('results'), Path('results/figures'), Path('models')
for p in (RES, FIG, MOD): p.mkdir(parents=True, exist_ok=True)
SPLITS = {'train': ('1995-07-01', '1995-07-24 23:59'),
          'val':   ('1995-07-25', '1995-07-31 23:59'),
          'test':  ('1995-08-01', '1995-08-31 23:59')}
H, DAY, RAMP = [1, 2, 5, 10], 1440, 0.20
GRID = [(l, u) for l in (30, 60, 120) for u in (16, 32, 64)]
SEEDS = [1, 2, 3, 4, 5]
torch.set_num_threads(os.cpu_count())

y = pd.read_csv(SRC, index_col='timestamp', parse_dates=True)['requests'].astype(float)
T = y.index
scale = y[SPLITS['train'][0]:SPLITS['train'][1]].diff().abs().mean()
lx = np.log1p(y.to_numpy())
tr = (T >= SPLITS['train'][0]) & (T <= SPLITS['train'][1])
MU, SD = float(np.nanmean(lx[tr])), float(np.nanstd(lx[tr]))
xn = (lx - MU) / SD
tod = 2 * np.pi * (T.hour * 60 + T.minute) / DAY
feat = np.stack([xn, np.sin(tod), np.cos(tod)], 1).astype(np.float32)

class Net(nn.Module):
    def __init__(s, hidden):
        super().__init__(); s.lstm = nn.LSTM(3, hidden, batch_first=True); s.out = nn.Linear(hidden, len(H))
    def forward(s, x):
        return s.out(s.lstm(x)[0][:, -1])

def windows(look):
    win = np.lib.stride_tricks.sliding_window_view(feat, look, axis=0).transpose(0, 2, 1)
    origin = np.arange(look - 1, len(T))
    ok = ~np.isnan(win[:, :, 0]).any(1)
    tgt = np.full((len(origin), len(H)), np.nan, np.float32)
    for j, h in enumerate(H):
        m = origin + h < len(T); tgt[m, j] = xn[origin[m] + h]
    def sel(split):
        s, e = pd.Timestamp(SPLITS[split][0]), pd.Timestamp(SPLITS[split][1])
        first, last = T[origin], T[np.minimum(origin + max(H), len(T) - 1)]
        m = ok & ~np.isnan(tgt).any(1) & (first >= s - pd.Timedelta(minutes=max(H))) & (last <= e)
        if split == 'train': m &= first >= s
        return torch.tensor(win[m]), torch.tensor(tgt[m])
    return win, origin, ok, sel

def train(look, hidden, seed):
    torch.manual_seed(seed); np.random.seed(seed)
    win, origin, ok, sel = windows(look)
    Xtr, Ytr = sel('train'); Xva, Yva = sel('val')
    net, lf = Net(hidden), nn.L1Loss()
    opt = torch.optim.Adam(net.parameters(), lr=1e-3)
    best, bad, state = np.inf, 0, None
    for ep in range(30):
        net.train(); perm = torch.randperm(len(Xtr))
        for i in range(0, len(perm), 256):
            b = perm[i:i + 256]; opt.zero_grad(); lf(net(Xtr[b]), Ytr[b]).backward(); opt.step()
        net.eval()
        with torch.no_grad(): vl = lf(net(Xva), Yva).item()
        if vl < best - 1e-4: best, bad, state = vl, 0, {k: v.clone() for k, v in net.state_dict().items()}
        else:
            bad += 1
            if bad == 3: break
    net.load_state_dict(state); net.eval()
    pred = np.full((len(T), len(H)), np.nan)
    with torch.no_grad():
        idx = np.where(ok)[0]
        for i in range(0, len(idx), 4096):
            b = idx[i:i + 4096]; pred[origin[b]] = net(torch.tensor(win[b])).numpy()
    return best, np.clip(np.expm1(pred * SD + MU), 0, None), net, ep + 1

def smape(a, f):
    d = np.abs(a) + np.abs(f)
    return 100 * np.mean(np.where(d == 0, 0, 2 * np.abs(a - f) / np.where(d == 0, 1, d)))

def aligned(split, h, f_origin):
    tg = y[SPLITS[split][0]:SPLITS[split][1]].index
    a, now = y.reindex(tg).to_numpy(), y.shift(h).reindex(tg).to_numpy()
    sn = y.shift(DAY).reindex(tg).to_numpy()
    f = pd.Series(f_origin, index=T).shift(h).reindex(tg).to_numpy()
    ok = ~np.isnan(a) & ~np.isnan(now) & ~np.isnan(sn) & ~np.isnan(f)
    return tg[ok], a[ok], now[ok], f[ok]

def score(a, f, now):
    err, ramp = a - f, a >= (1 + RAMP) * now
    return {'MAE': np.mean(np.abs(err)), 'MASE': np.mean(np.abs(err)) / scale, 'sMAPE': smape(a, f),
            'ramp_shortfall': np.mean(np.maximum(a[ramp] - f[ramp], 0)), 'over': np.mean(np.maximum(-err, 0))}

def dm_test(e1, e2, h):
    d = np.abs(e1) - np.abs(e2); n = len(d); dc = d - d.mean()
    lag = max(h - 1, int(np.ceil(n ** (1 / 3))))
    v = dc @ dc / n + 2 * sum((1 - k / (lag + 1)) * (dc[k:] @ dc[:-k]) / n for k in range(1, lag + 1))
    stat = d.mean() / np.sqrt(v / n) * np.sqrt((n + 1 - 2 * h + h * (h - 1) / n) / n)
    return stat, 2 * stats.t.sf(abs(stat), n - 1)

print('== 1. tuning on validation (seed 42) ==')
grid = []
for look, hidden in GRID:
    t = time.time(); vl, _, _, ep = train(look, hidden, 42)
    grid.append({'look': look, 'hidden': hidden, 'val_L1': vl, 'epochs': ep})
    print(f'  look {look:3d}  hidden {hidden:2d}  val L1 {vl:.4f}  ({ep} ep, {time.time()-t:.0f}s)', flush=True)
grid = pd.DataFrame(grid).sort_values('val_L1'); grid.to_csv(RES / 'o2e_tuning.csv', index=False)
LOOK, HID = int(grid.iloc[0].look), int(grid.iloc[0].hidden)
print(f'  -> chosen: look {LOOK}, hidden {HID}')

print(f'\n== 2. final model, {len(SEEDS)} seeds ==')
runs, rows = {}, []
for s in SEEDS:
    vl, pred, net, ep = train(LOOK, HID, s); runs[s] = (vl, pred, net)
    for split in ('val', 'test'):
        for j, h in enumerate(H):
            _, a, now, f = aligned(split, h, pred[:, j])
            rows.append({'seed': s, 'split': split, 'h_min': h, 'model': 'lstm', **score(a, f, now)})
            if s == SEEDS[0]: rows.append({'seed': 0, 'split': split, 'h_min': h, 'model': 'persistence', **score(a, now, now)})
    print(f'  seed {s}: val L1 {vl:.4f} ({ep} ep)', flush=True)
fin = pd.DataFrame(rows); fin.to_csv(RES / 'o2e_final_metrics.csv', index=False)
pd.set_option('display.width', 160)
for split in ('val', 'test'):
    g = fin[fin.split == split].groupby(['model', 'h_min'])[['MAE', 'MASE', 'sMAPE', 'ramp_shortfall', 'over']].agg(['mean', 'std']).round(2)
    print(f'\n-- {split} (persistence is deterministic, std 0) --\n{g.fillna(0).to_string()}')

rep = sorted(SEEDS, key=lambda s: runs[s][0])[len(SEEDS) // 2]
print(f'\n== 3. Diebold-Mariano test, test set, model = seed {rep} (median val loss) ==')
p = pd.read_csv(RES / 'o2b_test_preds_h2.csv', index_col='timestamp', parse_dates=True)
dm = []
for j, h in enumerate(H):
    tg, a, now, f = aligned('test', h, runs[rep][1][:, j])
    st, pv = dm_test(a - f, a - now, h)
    dm.append({'h_min': h, 'comparison': 'lstm vs persistence', 'n': len(a), 'DM': st, 'p_value': pv})
    if h == 2:
        pp = p['prophet'].reindex(tg).to_numpy(); m = ~np.isnan(pp)
        st, pv = dm_test((a - f)[m], (a - pp)[m], h)
        dm.append({'h_min': h, 'comparison': 'lstm vs prophet', 'n': int(m.sum()), 'DM': st, 'p_value': pv})
dm = pd.DataFrame(dm); dm.to_csv(RES / 'o2e_dm_test.csv', index=False)
print(dm.to_string(index=False, formatters={'DM': '{:.2f}'.format, 'p_value': '{:.2e}'.format}))
print('  (negative DM = LSTM has lower absolute error)')

print('\n== 4. figures ==')
j2 = H.index(2)
tg, a, now, f = aligned('test', 2, runs[rep][1][:, j2])
s = pd.DataFrame({'actual': a, 'persistence': now, 'lstm': f}, index=tg)
day = s['actual'].resample('D').sum().idxmax()
d = s[day:day + pd.Timedelta(hours=23, minutes=59)]
fig, ax = plt.subplots(figsize=(7, 3))
ax.plot(d.index, d.actual, lw=0.6, color='0.6', label='Actual')
ax.plot(d.index, d.persistence, lw=0.8, color='tab:orange', label='Persistence')
ax.plot(d.index, d.lstm, lw=0.9, color='tab:blue', label='LSTM')
ax.set_ylabel('Requests / min'); ax.set_title(f'2-min-ahead forecasts, busiest test day ({day.date()})', fontsize=9)
ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter('%H:%M')); ax.legend(fontsize=7, frameon=False); fig.tight_layout()
for ext in ('png', 'pdf'): fig.savefig(FIG / f'forecast_busiest_day.{ext}', dpi=200)
b = pd.read_csv(RES / 'o2b_metrics.csv'); b = b[b.split == 'test']
lm = fin[(fin.split == 'test') & (fin.model == 'lstm')].groupby('h_min').MASE.agg(['mean', 'std'])
fig, ax = plt.subplots(figsize=(4.5, 3))
for m, c in (('persistence', 'tab:orange'), ('seasonal_naive_1d', 'tab:gray'), ('prophet', 'tab:green'), ('blend', 'tab:purple')):
    r = b[b.model == m]; ax.plot(r.h_min, r.MASE, 'o-', color=c, ms=3, label=m.replace('_', ' '))
ax.errorbar(lm.index, lm['mean'], yerr=lm['std'], fmt='o-', color='tab:blue', ms=3, capsize=2, label='LSTM (5 seeds)')
ax.axhline(1, ls=':', color='k', lw=0.6); ax.set_xticks(H); ax.set_xlabel('Forecast horizon (min)'); ax.set_ylabel('MASE (test)')
ax.legend(fontsize=6, frameon=False); fig.tight_layout()
for ext in ('png', 'pdf'): fig.savefig(FIG / f'mase_vs_horizon.{ext}', dpi=200)
print(f'  saved {FIG}/forecast_busiest_day.(png|pdf), mase_vs_horizon.(png|pdf)')

print('\n== 5. freeze ==')
torch.save(runs[rep][2].state_dict(), MOD / 'lstm_final.pt')
t2 = fin[(fin.split == 'test') & (fin.model == 'lstm') & (fin.h_min == 2)]
meta = {'look_back_min': LOOK, 'hidden': HID, 'horizons_min': H, 'features': ['log1p_norm', 'sin_tod', 'cos_tod'],
        'log1p_mean': MU, 'log1p_std': SD, 'seed': rep, 'splits': SPLITS, 'source': SRC,
        'test_h2_MAE_mean_5seeds': float(t2.MAE.mean()), 'test_h2_MAE_std_5seeds': float(t2.MAE.std())}
(MOD / 'lstm_meta.json').write_text(json.dumps(meta, indent=2))
print(f'  saved {MOD}/lstm_final.pt and lstm_meta.json')
