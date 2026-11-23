import gzip, re, sys
import pandas as pd

TS = re.compile(r'\[(\d{2}/\w{3}/\d{4}:\d{2}:\d{2}:\d{2})')
GAP_MIN = 60

def minutes(path):
    with gzip.open(path, 'rt', encoding='latin-1', errors='ignore') as f:
        for line in f:
            m = TS.search(line)
            if m:
                yield m.group(1)[:-3]

def main(files, out):
    stamps = [s for p in files for s in minutes(p)]
    ts = pd.to_datetime(pd.Series(stamps), format='%d/%b/%Y:%H:%M', errors='coerce')
    bad = int(ts.isna().sum())
    counts = ts.dropna().value_counts().sort_index()
    idx = pd.date_range(counts.index.min().floor('D'), counts.index.max().ceil('D') - pd.Timedelta(minutes=1), freq='min')
    df = pd.DataFrame({'requests': counts.reindex(idx, fill_value=0)})
    zero = df.requests.eq(0)
    run_id = (zero != zero.shift()).cumsum()
    run_len = zero.groupby(run_id).transform('size')
    df['missing'] = (zero & (run_len >= GAP_MIN)).astype(int)
    df['requests'] = df.requests.astype('Int64')
    df.loc[df.missing == 1, 'requests'] = pd.NA
    df.index.name = 'timestamp'
    df.to_csv(out)

    print(f'lines parsed     : {len(stamps)}  (unparsable: {bad})')
    print(f'minutes (rows)   : {len(df)}')
    print(f'missing minutes  : {int(df.missing.sum())}')
    for _, g in df[df.missing == 1].groupby(run_id[df.missing == 1]):
        print(f'  gap {g.index[0]} -> {g.index[-1]}  ({len(g)} min)')
    r = df.requests.dropna()
    print(f'req/min  min {r.min():.0f}  median {r.median():.0f}  mean {r.mean():.1f}  max {r.max():.0f}')
    print(df.head(3).to_string()); print(df.tail(3).to_string())

if __name__ == '__main__':
    main(sys.argv[1:-1], sys.argv[-1])
