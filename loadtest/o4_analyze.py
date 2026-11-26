import sys, glob, os, re, csv, collections
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
root = sys.argv[1] if len(sys.argv) > 1 else 'results/o4'
out = os.path.join(root, 'analysis'); os.makedirs(out, exist_ok=True)
tick, mins, tot = collections.defaultdict(list), collections.defaultdict(list), {}
for fn in sorted(glob.glob(os.path.join(root, '**', '*.log'), recursive=True)):
    for line in open(fn, errors='ignore'):
        i = min([line.find(k) for k in ('TICK,', 'MIN,', 'TOTAL,') if k in line] or [-1])
        if i < 0: continue
        row = next(csv.reader([line[i:].strip()]))
        if row[1] == 'run' or (len(row) > 3 and row[3] == 'ERR'): continue
        if row[0] == 'TICK' and len(row) >= 12: tick[row[1]].append(row)
        elif row[0] == 'MIN' and len(row) >= 9: mins[row[1]].append(row)
        elif row[0] == 'TOTAL': tot[row[1]] = dict(kv.split('=') for kv in row[2:])
tot = {k: v for k, v in tot.items() if not k.startswith("smoke")}
num = lambda x: float(x) if x not in ('', 'null', 'None', 'undefined') else None
res = []
for run in sorted(tot):
    t = tick[run]; pods = [num(r[4]) or 0 for r in t]; des = [num(r[6]) for r in t]
    ups = sum(1 for a, b in zip(des, des[1:]) if a is not None and b is not None and b > a)
    downs = sum(1 for a, b in zip(des, des[1:]) if a is not None and b is not None and b < a)
    pred = sum(1 for r in t if r[7] == 'predictive'); g1 = sum(1 for r in t if 'G1' in r[11])
    m = mins[run]; need = [max(1, -(-int(r[3]) // 40)) for r in m]
    T = tot[run]
    res.append(dict(run=run, sent=T['sent'], ok=T['ok'], slow=T['slow'], failed=T['failed'], violation_pct=T['violation_pct'], p95_ms=T['p95_ms'],
        pod_minutes=round(sum(pods) * 0.25, 1), avg_pods=round(sum(pods) / max(1, len(pods)), 2), max_pods=int(max(pods or [0])),
        scale_ups=ups, scale_downs=downs, predictive_pct=round(100 * pred / max(1, len(t)), 1), g1_pct=round(100 * g1 / max(1, len(t)), 1),
        needed_pod_minutes=sum(need), minutes=len(m), worst_minute=max(m, key=lambda r: int(r[6]) + int(r[7]))[2] if m else ''))
with open(os.path.join(out, 'o4_summary.csv'), 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=list(res[0])); w.writeheader(); w.writerows(res)
for r in res: print(' '.join(f'{k}={v}' for k, v in r.items()))
col = {'R': '#777777', 'P': '#1f6fb4', 'P0': '#e08a1e'}
for cond in sorted({r.split('_')[0] for r in tot}):
    runs = [r for r in sorted(tot) if r.startswith(cond + '_')]
    fig, ax = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    for run in runs:
        k = run.split('_', 1)[1]; m = mins[run]
        ax[0].plot(range(len(m)), [int(r[6]) + int(r[7]) for r in m], label=k, color=col.get(k), lw=1)
        ax[1].plot([i / 4 for i in range(len(tick[run]))], [num(r[5]) or 0 for r in tick[run]], label=k, color=col.get(k), lw=1)
    if runs:
        m = mins[runs[0]]; a2 = ax[1].twinx(); a2.plot(range(len(m)), [int(r[3]) for r in m], color='#bbbbbb', lw=0.8); a2.set_ylabel('trace load (req/min)')
    ax[0].set_ylabel('violations / min'); ax[1].set_ylabel('ready pods'); ax[1].set_xlabel('minutes since start'); ax[0].legend(); ax[0].set_title(f'O4 {cond} start-up')
    fig.tight_layout(); fig.savefig(os.path.join(out, f'o4_{cond}_timeline.png'), dpi=150); plt.close(fig)
fig, ax = plt.subplots(1, 2, figsize=(10, 3.6))
names = [r['run'] for r in res]; c = [col.get(n.split('_', 1)[1]) for n in names]
ax[0].bar(names, [float(r['violation_pct']) for r in res], color=c); ax[0].set_ylabel('SLO violations (%)')
ax[1].bar(names, [r['pod_minutes'] for r in res], color=c); ax[1].set_ylabel('pod-minutes')
for a in ax: a.tick_params(axis='x', rotation=30)
fig.tight_layout(); fig.savefig(os.path.join(out, 'o4_comparison.png'), dpi=150)
print('written', out)