# CLOUD-03 · Predictive Autoscaling with Load Forecasting

KL University Capstone (CP1 + CP2) · Cloud Native Software Engineering

## Structure
- `o1-lag-measurement/` — O1: measuring Kubernetes pod start-up time
  - `measure_pod_lag.py` — scales pods up and records each start-up stage
  - `lag-test.yaml` — nginx test app (used to validate the tool)
  - `lag-test-java/` — Spring Boot worker app (real workload)
  - `results/` — raw CSV results

## O1 results (single-node kind cluster on WSL2)
| Workload | Runs | Median start-up time |
|---|---|---|
| nginx, cached image | 20 | 7 s |
| nginx, fresh image | 5 | 14 s |
| Java Spring Boot | 20 | 91 s |

Forecast horizon h = 91 s.

## Re-run the Java measurement
    cd o1-lag-measurement
    kubectl apply -f lag-test-java/lag-test-java.yaml
    python3 measure_pod_lag.py run --deployment lag-test-java --service lag-test-java-svc --csv results/lag_results_java.csv --runs 20
    python3 measure_pod_lag.py analyze --csv results/lag_results_java.csv
