const http = require('http');
const fs = require('fs');

const E = process.env;
const TRACE = E.TRACE_FILE || '/app/trace.csv';
const START = E.START;
const MINUTES = Number(E.MINUTES || 60);
const WARMUP = Number(E.WARMUP || 120);
const TARGET = E.TARGET || 'http://lag-test-java-svc/work';
const SCALER = E.SCALER || 'http://predictive-scaler-svc/api';
const TIMEOUT_MS = Number(E.TIMEOUT_MS || 10000);
const SLO_MS = Number(E.SLO_MS || 2000);
const RUN = E.RUN_ID || 'run';
const PREROLL = Number(E.PREROLL_S || 360);

if (!START) throw new Error('START is required, e.g. 1995-08-31T07:00');
const trace = new Map();
for (const line of fs.readFileSync(TRACE, 'utf8').trim().split('\n').slice(1)) {
  const [t, v] = line.split(',');
  trace.set(t.replace(' ', 'T').slice(0, 16), v === '' || v === undefined ? null : Number(v));
}
const start = new Date(START + ':00Z');
const at = (i) => new Date(start.getTime() + i * 60000);
const key = (d) => d.toISOString().slice(0, 16);
const sleep = (ms) => new Promise((r) => setTimeout(r, Math.max(0, ms)));

async function post(path, body) {
  const r = await fetch(SCALER + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`${path} -> HTTP ${r.status}: ${await r.text()}`);
  return r.json();
}

const stats = Array.from({ length: MINUTES }, () => []);
let inFlight = 0;

function fire(i) {
  const t0 = Date.now();
  let finished = false;
  inFlight++;
  const done = (status) => {
    if (finished) return;
    finished = true;
    inFlight--;
    stats[i].push([Date.now() - t0, status]);
  };
  const req = http.get(TARGET, { agent: false, timeout: TIMEOUT_MS }, (res) => {
    res.resume();
    res.on('end', () => done(res.statusCode));
    res.on('error', () => done(0));
  });
  req.on('timeout', () => req.destroy(new Error('timeout')));
  req.on('error', () => done(0));
}

function summary(rs) {
  const ms = rs.map((r) => r[0]).sort((a, b) => a - b);
  const ok = rs.filter((r) => r[1] === 200 && r[0] <= SLO_MS).length;
  const slow = rs.filter((r) => r[1] === 200 && r[0] > SLO_MS).length;
  const failed = rs.filter((r) => r[1] !== 200).length;
  const p95 = ms.length ? ms[Math.min(ms.length - 1, Math.ceil(0.95 * ms.length) - 1)] : 0;
  return { sent: rs.length, ok, slow, failed, p95 };
}

(async () => {
  const warm = [];
  for (let i = -WARMUP; i < 0; i++) {
    const v = trace.get(key(at(i)));
    if (v === null || v === undefined) throw new Error(`warm-up minute ${key(at(i))} missing in trace`);
    warm.push(v);
  }
  if (SCALER !== 'none') {
    await post('/reset', {});
    await post('/load/bulk', { start: key(at(-WARMUP)) + ':00', requestsPerMin: warm });
    console.log(`PREROLL,${RUN},${PREROLL}s`);
    await sleep(PREROLL * 1000);
  }
  let t0 = Math.ceil(Date.now() / 60000) * 60000;
  if (t0 - Date.now() < 3000) t0 += 60000;
  await sleep(t0 - Date.now());
  if (SCALER !== 'none') await post('/clock', { traceStart: key(start) + ':00', realStart: new Date(t0).toISOString().slice(0, 19) });
  console.log(`START,${RUN},trace=${key(start)},minutes=${MINUTES},realStartUtc=${new Date(t0).toISOString()}`);

  for (let i = 0; i < MINUTES; i++) {
    const minuteStart = t0 + i * 60000;
    await sleep(minuteStart - Date.now());
    const v = trace.get(key(at(i)));
    const n = v === null || v === undefined ? 0 : Math.round(v);
    const gap = 60000 / Math.max(n, 1);
    for (let j = 0; j < n; j++) setTimeout(() => fire(i), minuteStart + (j + 0.5) * gap - Date.now());
    if (i > 0) {
      const s = summary(stats[i - 1]);
      console.log(`PROGRESS,${key(at(i - 1))},planned=${Math.round(trace.get(key(at(i - 1))) ?? 0)},done=${s.sent},ok=${s.ok},slow=${s.slow},failed=${s.failed},inFlight=${inFlight}`);
    }
  }
  await sleep(t0 + MINUTES * 60000 + TIMEOUT_MS + 2000 - Date.now());

  console.log('MIN,run,trace_minute,planned,sent,ok,slow,failed,p95_ms');
  const all = [];
  stats.forEach((rs, i) => {
    const s = summary(rs);
    all.push(...rs);
    console.log(`MIN,${RUN},${key(at(i))},${Math.round(trace.get(key(at(i))) ?? 0)},${s.sent},${s.ok},${s.slow},${s.failed},${s.p95}`);
  });
  const s = summary(all);
  const pct = (x) => (s.sent ? ((100 * x) / s.sent).toFixed(2) : '0');
  if (SCALER !== 'none') await post('/reset', {}).catch(() => {});
  console.log(`TOTAL,${RUN},sent=${s.sent},ok=${s.ok},slow=${s.slow},failed=${s.failed},slo_ok_pct=${pct(s.ok)},violation_pct=${pct(s.slow + s.failed)},p95_ms=${s.p95}`);
})().catch((e) => {
  console.error('ERROR', e.message);
  process.exit(1);
});
