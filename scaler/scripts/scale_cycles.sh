#!/usr/bin/env bash
set -e
D=${DEPLOY:-lag-test-java}; L=${LABEL:-app=lag-test-java}; N=${CYCLES:-5}; MAX=${MAX:-5}
for i in $(seq 1 "$N"); do
  kubectl scale deploy/"$D" --replicas=1 >/dev/null
  until [ "$(kubectl get pods -l "$L" --no-headers 2>/dev/null | wc -l)" -eq 1 ]; do sleep 2; done
  kubectl scale deploy/"$D" --replicas="$MAX" >/dev/null
  kubectl rollout status deploy/"$D" --timeout=300s >/dev/null
  sleep 20
  echo "cycle $i: $(curl -s ${SCALER:-localhost:8080}/api/horizon | grep -o '"samples".*"medianSeconds":[^,]*')"
done
