import glob, pandas as pd
d = pd.concat(pd.read_csv(f).assign(seed=f.split('_s')[-1][:-4]) for f in glob.glob('results/o2c_lstm_metrics_s*.csv'))
d.to_csv('results/o2d_seeds_all.csv', index=False)
for split in ('val', 'test'):
    g = d[(d.split == split) & (d.model == 'lstm')].groupby('h_min')[['MAE', 'MASE', 'sMAPE', 'ramp_shortfall', 'over']].agg(['mean', 'std']).round(2)
    print(f'\n== LSTM {split}, seeds {sorted(d.seed.unique())} ==\n{g.to_string()}')
