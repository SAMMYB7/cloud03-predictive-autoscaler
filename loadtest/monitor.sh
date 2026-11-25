#!/usr/bin/env bash
MIN=${1:-20}; OUT=${2:-results/monitor.csv}; S=${SCALER:-localhost:8081/api}
mkdir -p "$(dirname "$OUT")"
echo "time_utc,spec,ready,desired,mode,horizon_s,load_now,forecast_at_h,reason" | tee "$OUT"
end=$(( $(date +%s) + MIN * 60 ))
while [ "$(date +%s)" -lt "$end" ]; do
  d=$(kubectl get deploy lag-test-java -o jsonpath='{.spec.replicas},{.status.readyReplicas}')
  s=$(curl -s "$S/status" | python3 -c "import json,sys; d=json.load(sys.stdin).get('lastDecision') or {}; f=lambda v: '' if v is None else (round(v,1) if isinstance(v,float) else v); print(','.join(str(f(d.get(k))) for k in ['desiredReplicas','mode','horizonSec','loadNow','forecastAtH']) + ',\"' + str(d.get('reason','')).replace('\"','') + '\"')")
  echo "$(date -u +%H:%M:%S),$d,$s" | tee -a "$OUT"
  sleep 15
done
