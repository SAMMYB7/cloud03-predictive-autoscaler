#!/usr/bin/env bash
set -euo pipefail
RUN_ID=$1; START=$2; MINUTES=$3
TRACE=${TRACE:-loadtest/traces/nasa_aug24_31.csv}
OUT=${OUT:-results/o4}
mkdir -p "$OUT"
kubectl delete job replay --ignore-not-found --wait=true >/dev/null
kubectl delete configmap replay-files --ignore-not-found >/dev/null
kubectl create configmap replay-files --from-file=replayer.js=loadtest/replayer.js --from-file=trace.csv="$TRACE" >/dev/null
cat <<YAML | kubectl apply -f - >/dev/null
apiVersion: batch/v1
kind: Job
metadata:
  name: replay
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: replay
          image: node:22-alpine
          command: ["node", "/app/replayer.js"]
          env:
            - {name: RUN_ID, value: "$RUN_ID"}
            - {name: START, value: "$START"}
            - {name: MINUTES, value: "$MINUTES"}
            - {name: WARMUP, value: "${WARMUP:-120}"}
          resources:
            requests: {cpu: "100m", memory: "128Mi"}
          volumeMounts:
            - {name: files, mountPath: /app}
      volumes:
        - name: files
          configMap: {name: replay-files}
YAML
echo "replay $RUN_ID started: trace $START for $MINUTES min"
kubectl wait --for=condition=complete job/replay --timeout=$(( (MINUTES + 12) * 60 ))s || true
kubectl logs job/replay > "$OUT/$RUN_ID.log"
grep -E "^(START|TOTAL|ERROR)" "$OUT/$RUN_ID.log" || tail -5 "$OUT/$RUN_ID.log"
