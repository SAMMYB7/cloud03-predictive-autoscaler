import http from 'k6/http';

const RATES = [20, 30, 40, 50, 60, 70];
const STAGE_S = 120;
const scenarios = {};
const thresholds = {};
RATES.forEach((r, i) => {
  const name = `r${r}`;
  scenarios[name] = {
    executor: 'constant-arrival-rate', rate: r, timeUnit: '1m',
    duration: `${STAGE_S}s`, startTime: `${i * STAGE_S}s`,
    preAllocatedVUs: 20, maxVUs: 150,
  };
  thresholds[`http_req_duration{scenario:${name}}`] = ['p(95)<600000'];
  thresholds[`http_reqs{scenario:${name}}`] = ['count>=0'];
  thresholds[`http_req_failed{scenario:${name}}`] = ['rate<=1'];
  thresholds[`dropped_iterations{scenario:${name}}`] = ['count>=0'];
});

export const options = { scenarios, thresholds, summaryTrendStats: ['med', 'p(95)', 'max'] };

export default function () {
  http.get('http://lag-test-java-svc/work', { timeout: '10s' });
}

export function handleSummary(data) {
  const m = (k, v) => (data.metrics[k] ? data.metrics[k].values[v] : 0);
  let out = 'rate/min\tsent\tdropped\tfailed%\tmed_ms\tp95_ms\tmax_ms\n';
  RATES.forEach((r) => {
    const s = `{scenario:r${r}}`;
    out += [r, m(`http_reqs${s}`, 'count'), m(`dropped_iterations${s}`, 'count'),
      (100 * m(`http_req_failed${s}`, 'rate')).toFixed(1),
      m(`http_req_duration${s}`, 'med').toFixed(0), m(`http_req_duration${s}`, 'p(95)').toFixed(0),
      m(`http_req_duration${s}`, 'max').toFixed(0)].join('\t') + '\n';
  });
  return { stdout: out };
}
