import json, subprocess, sys, time, os, datetime, copy, csv, io
CHECK = '--check' in sys.argv
RUNS = [a for a in sys.argv[1:] if not a.startswith('--')] or ['P', 'P0', 'R']
START, MINUTES = '1995-08-31T08:00', 45
BURSTS = {'08:05': 2.5, '08:12': 3.0, '08:20': 2.5, '08:27': 3.0, '08:35': 2.8, '08:41': 2.6}
OUT = 'results/o5'; os.makedirs(OUT, exist_ok=True)
def sh(*a, inp=None, check=True):
    r = subprocess.run(a, input=inp, capture_output=True, text=True)
    if check and r.returncode: sys.exit(f'FAILED: {" ".join(a)}\n{r.stderr}')
    return r.stdout
def log(msg):
    line = f'{datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")} {msg}'
    print(line, flush=True); open(f'{OUT}/o5.log', 'a').write(line + '\n')
job = json.loads(sh('kubectl', 'get', 'job', 'replay', '-o', 'json'))
pod = job['spec']['template']['spec']; c = pod['containers'][0]
image, ipp = c['image'], c.get('imagePullPolicy', 'IfNotPresent')
env = {e['name']: e.get('value') for e in c.get('env', [])}
scaler = env.get('SCALER') or 'http://predictive-scaler-svc/api'
cmvols = [v for v in pod.get('volumes', []) if 'configMap' in v]
if len(cmvols) != 1: sys.exit(f'expected one configMap volume, found {[v["name"] for v in cmvols]}')
cmname = cmvols[0]['configMap']['name']
cm = json.loads(sh('kubectl', 'get', 'configmap', cmname, '-o', 'json'))
csvkeys = [k for k, v in cm['data'].items() if k.endswith('.csv')]
if len(csvkeys) != 1: sys.exit(f'expected one .csv key in configmap {cmname}, found {list(cm["data"])}')
tkey = csvkeys[0]
hit = {}
for t, k in BURSTS.items():
    h, m = map(int, t.split(':'))
    for d in (0, 1): hit[f'1995-08-31T{h:02d}:{m + d:02d}'] = k
rows = list(csv.reader(io.StringIO(cm['data'][tkey].strip())))
changed = []
for r in rows[1:]:
    t = r[0].replace(' ', 'T')[:16]
    if t in hit and r[1] not in ('', None):
        old = float(r[1]); r[1] = str(round(old * hit[t])); changed.append((t[11:], round(old), int(r[1])))
if len(changed) != len(hit): sys.exit(f'burst minutes found {len(changed)} of {len(hit)}')
buf = io.StringIO(); csv.writer(buf, lineterminator='\n').writerows(rows)
open(f'{OUT}/trace_o5.csv', 'w').write(buf.getvalue())
newcm = {'apiVersion': 'v1', 'kind': 'ConfigMap', 'metadata': {'name': 'trace-o5'}, 'data': dict(cm['data'])}
newcm['data'][tkey] = buf.getvalue()
sh('kubectl', 'delete', 'configmap', 'trace-o5', '--ignore-not-found')
sh('kubectl', 'create', '-f', '-', inp=json.dumps(newcm))
def api(method, path, body=None):
    js = (f"fetch('{scaler}{path}',{{method:'{method}',headers:{{'Content-Type':'application/json'}}"
          + (f",body:JSON.stringify({json.dumps(body)})" if body is not None else '') + "}).then(r=>r.text()).then(t=>console.log(t))")
    name = f'o5ctl-{int(time.time()*1000) % 10**8}'
    out = sh('kubectl', 'run', name, '--rm', '-i', '--quiet', '--restart=Never', f'--image={image}', f'--image-pull-policy={ipp}', '--command', '--', 'node', '-e', js)
    js_lines = [l for l in out.splitlines() if l.strip().startswith('{')]
    if not js_lines: sys.exit(f'no JSON from {method} {path}: {out!r}')
    return json.loads(js_lines[-1])
cur = api('GET', '/settings'); hz = api('GET', '/horizon')
print(f'image={image} pullPolicy={ipp} configmap={cmname} key={tkey} scaler={scaler}')
print(f'settings now: predictive={cur.get("predictive")} g1Enabled={cur.get("g1Enabled")} capacity={cur.get("capacityPerPod")}')
print(f'horizon: {hz}')
print('burst minutes (minute: original -> new):', ', '.join(f'{t}: {a}->{b}' for t, a, b in changed))
if CHECK: print('CHECK OK'); sys.exit()
log(f'O5 start: burst trace, {START}, {MINUTES} min per run, runs {RUNS}')
for s in RUNS:
    mode, g1 = {'R': ('reactive', True), 'P': ('predictive', True), 'P0': ('predictive', False)}[s]
    api('POST', '/settings', {'mode': mode, 'g1': g1}); got = api('GET', '/settings')
    if got.get('predictive') != (mode == 'predictive') or got.get('g1Enabled') != g1: sys.exit(f'settings not applied: {got}')
    run = f'burst_{s}'; name = f'replay-o5-{s.lower()}'
    j = copy.deepcopy(job)
    j['metadata'] = {'name': name}; j.pop('status', None); j['spec'].pop('selector', None); j['spec'].pop('manualSelector', None)
    lab = j['spec']['template'].setdefault('metadata', {}).setdefault('labels', {})
    for k in list(lab):
        if 'controller-uid' in k or 'job-name' in k: lab.pop(k)
    jc = j['spec']['template']['spec']['containers'][0]
    over = {'RUN_ID': run, 'START': START, 'MINUTES': str(MINUTES)}
    jc['env'] = [e for e in jc.get('env', []) if e['name'] not in over] + [{'name': k, 'value': v} for k, v in over.items()]
    for v in j['spec']['template']['spec']['volumes']:
        if 'configMap' in v: v['configMap']['name'] = 'trace-o5'
    sh('kubectl', 'delete', 'job', name, '--ignore-not-found')
    sh('kubectl', 'create', '-f', '-', inp=json.dumps(j))
    log(f'-- run {run}: mode={mode} g1={g1}')
    t0 = time.time()
    while time.time() - t0 < 80 * 60:
        time.sleep(30)
        st = json.loads(sh('kubectl', 'get', 'job', name, '-o', 'json'))['status']
        if st.get('succeeded') or st.get('failed'): break
    open(f'{OUT}/{run}.log', 'w').write(sh('kubectl', 'logs', f'job/{name}', check=False))
    tot = [l for l in open(f'{OUT}/{run}.log') if l.startswith('TOTAL')]
    log(f'   {tot[0].strip() if tot else "NO TOTAL LINE"}')
api('POST', '/settings', {'mode': 'predictive', 'g1': True})
log('O5 complete')