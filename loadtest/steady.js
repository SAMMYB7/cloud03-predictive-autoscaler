import http from 'k6/http';

export const options = {
  scenarios: {
    steady: {
      executor: 'constant-arrival-rate', rate: Number(__ENV.RATE || 30), timeUnit: '1m',
      duration: __ENV.DURATION || '240s', preAllocatedVUs: 10, maxVUs: 100,
    },
  },
};

export default function () {
  http.get('http://lag-test-java-svc/work', { timeout: '10s' });
}
