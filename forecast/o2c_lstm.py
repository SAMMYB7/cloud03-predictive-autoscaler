import os, sys, time
from pathlib import Path
import numpy as np, pandas as pd, torch, torch.nn as nn

SRC = sys.argv[1] if len(sys.argv) > 1 else 'data/processed/nasa_per_minute.csv'
PROPHET = Path('results/o2b_test_preds_h2.csv')
OUT = Path('results'); OUT.mkdir(exist_ok=True)
SPLITS = {'train': ('1995-07-01', '1995-07-24 23:59'),
          'val':   ('1995-07-25', '1995-07-31 23:59'),
          'test':  ('1995-08-01', '1995-08-31 23:59')}
H, LOOK, DAY, RAMP = [1, 2, 5, 10], 60, 1440, 0.20
SEED = int(os.environ.get('SEED', 42)); torch.manual_seed(SEED); np.random.seed(SEED); torch.set_num_threads(os.cpu_count())

y = pd.read_csv(SRC, index_col='timestamp', parse_dates=True)['requests'].astype(float)
T = y.index
scale = y[SPLITS['train'][0]:SPLITS['train'][1]].diff().abs().mean()
lx = np.log1p(y.to_numpy())
tr_mask = (T >= SPLITS['train'][0]) & (T <= SPLITS['train'][1])
mu, sd = np.nanmean(lx[tr_mask]), np.nanstd(lx[tr_mask])
xn = (lx - mu) / sd
tod = 2 * np.pi * (T.hour * 60 + T.minute) / DAY
feat = np.stack([xn, np.sin(tod), np.cos(tod)], 1).astype(np.float32)

win = np.lib.stride_tricks.sliding_window_view(feat, LOOK, axis=0).transpose(0, 2, 1)
origin = np.arange(LOOK - 1, len(T))
win_ok = ~np.isnan(win[:, :, 0]).any(1)
tgt = np.full((len(origin), len(H)), np.nan, np.float32)
for j, h in enumerate(H):
    ok = origin + h < len(T)
    tgt[ok, j] = xn[origin[ok] + h]

def sel(split):
    s, e = pd.Timestamp(SPLITS[split][0]), pd.Timestamp(SPLITS[split][1])
    first, last = T[origin], T[np.minimum(origin + max(H), len(T) - 1)]
    m = win_ok & ~np.isnan(tgt).any(1) & (first >= s - pd.Timedelta(minutes=max(H))) & (last <= e)
    if split == 'train':
        m &= first >= s
    return torch.tensor(win[m]), torch.tensor(tgt[m])

Xtr, Ytr = sel('train'); Xva, Yva = sel('val')
print(f'train windows {len(Xtr)}  val windows {len(Xva)}')

class Net(nn.Module):
    def __init__(s):
        super().__init__(); s.lstm = nn.LSTM(3, 32, batch_first=True); s.out = nn.Linear(32, len(H))
    def forward(s, x):
        return s.out(s.lstm(x)[0][:, -1])

net, loss_fn = Net(), nn.L1Loss()
opt = torch.optim.Adam(net.parameters(), lr=1e-3)
best, bad, state = np.inf, 0, None
for ep in range(30):
    t = time.time(); net.train()
    perm = torch.randperm(len(Xtr))
    for i in range(0, len(perm), 256):
        b = perm[i:i + 256]
        opt.zero_grad(); loss = loss_fn(net(Xtr[b]), Ytr[b]); loss.backward(); opt.step()
    net.eval()
    with torch.no_grad():
        vl = loss_fn(net(Xva), Yva).item()
    print(f'  epoch {ep+1:2d}  val L1 {vl:.4f}  {time.time()-t:.0f}s', flush=True)
    if vl < best - 1e-4:
        best, bad, state = vl, 0, {k: v.clone() for k, v in net.state_dict().items()}
    else:
        bad += 1
        if bad == 3:
            break
net.load_state_dict(state); net.eval()

pred = np.full((len(T), len(H)), np.nan)
with torch.no_grad():
    idx = np.where(win_ok)[0]
    for i in range(0, len(idx), 4096):
        b = idx[i:i + 4096]
        pred[origin[b]] = net(torch.tensor(win[b])).numpy()
pred = np.clip(np.expm1(pred * sd + mu), 0, None)

def smape(a, f):
    d = np.abs(a) + np.abs(f)
    return 100 * np.mean(np.where(d == 0, 0, 2 * np.abs(a - f) / np.where(d == 0, 1, d)))

def score(a, f, now, ramp):
    err = a - f
    return {'MAE': np.mean(np.abs(err)), 'MASE': np.mean(np.abs(err)) / scale, 'sMAPE': smape(a, f),
            'under_rate': np.mean(err > 0) * 100, 'ramp_shortfall': np.mean(np.maximum(a[ramp] - f[ramp], 0)),
            'over': np.mean(np.maximum(-err, 0))}

rows = []
for split in ('val', 'test'):
    tg = y[SPLITS[split][0]:SPLITS[split][1]].index
    for j, h in enumerate(H):
        a = y.reindex(tg).to_numpy(); now = y.shift(h).reindex(tg).to_numpy()
        sn = y.shift(DAY).reindex(tg).to_numpy()
        l = pd.Series(pred[:, j], index=T).shift(h).reindex(tg).to_numpy()
        ok = ~np.isnan(a) & ~np.isnan(now) & ~np.isnan(sn) & ~np.isnan(l)
        ramp = a[ok] >= (1 + RAMP) * now[ok]
        for name, f in {'persistence': now, 'lstm': l}.items():
            rows.append({'split': split, 'h_min': h, 'model': name, 'n': int(ok.sum()), **score(a[ok], f[ok], now[ok], ramp)})
        if split == 'test' and h == 2:
            cmp = pd.DataFrame({'actual': a, 'persistence': now, 'lstm': l}, index=tg)[ok]
res = pd.DataFrame(rows); res.to_csv(OUT / f'o2c_lstm_metrics_s{SEED}.csv', index=False)
pd.set_option('display.width', 160)
print(f'\nMASE scale: {scale:.2f}')
for split in ('val', 'test'):
    print(f'\n== {split} ==')
    print(res[res.split == split].pivot_table(index='model', columns='h_min', values=['MASE', 'sMAPE', 'ramp_shortfall']).round(2).to_string())

if PROPHET.exists():
    p = pd.read_csv(PROPHET, index_col='timestamp', parse_dates=True)
    cmp['prophet'], cmp['blend'] = p['prophet'], p['blend']
    cmp = cmp.dropna()
    for m in ('prophet', 'blend', 'lstm'):
        cmp[f'guard_max({m})'] = np.maximum(cmp[m], cmp['persistence'])
    a, now = cmp['actual'].to_numpy(), cmp['persistence'].to_numpy()
    ramp = a >= (1 + RAMP) * now
    tab = pd.DataFrame({m: score(a, cmp[m].to_numpy(), now, ramp) for m in cmp.columns if m != 'actual'}).T
    cmp.to_csv(OUT / f'o2c_test_compare_h2_s{SEED}.csv', index_label='timestamp')
    print(f'\n== test, h=2, all models + G1 guard  (n={len(cmp)}, ramp minutes={int(ramp.sum())}) ==')
    print(tab.round(2).to_string())
