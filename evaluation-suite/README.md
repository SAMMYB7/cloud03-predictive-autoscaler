# Evaluation Suite & Quality Assurance

A standalone, **read-only analysis and validation framework** for the CLOUD-03 Predictive Autoscaling System. It consolidates experiment results, checks model/config/Kubernetes consistency, and smoke-tests the live scaler API using only the Python 3 standard library.

## Purpose & Importance

In a predictive autoscaling system, experiment outputs live across multiple directories (`o1-lag-measurement/`, `results/`, `models/`, `deploy/`). This suite solves two practical problems:

1. **Preventing silent drift before deployment** — Detects stale ONNX model copies (via SHA-256), mismatched KEDA `ScaledObject` targets/routes/fields, mismatched replica bounds, and port misconfigurations.
2. **Unified visibility across stages** — Consolidates O1 (pod lag), O2 (forecasting accuracy & Diebold-Mariano tests), and O4/O5 (autoscaling replay timelines) into a single offline HTML report.

## Folder Structure

```text
evaluation-suite/
├── README.md                  # Documentation and usage
├── report_generator.py        # Experiment aggregation, 9 integrity checks, HTML report builder
├── integrity_validator.py     # Offline golden-fixture validator & live scaler API smoke test
├── test_suite.py              # Unit tests (unittest) covering all tools
└── report.html                # Generated standalone interactive dashboard
```

## Key Features

### 1. Automated Integrity Checks (9 Checks in `report_generator.py`)
1. **Model artifact sync (`lstm_meta.json`)** — SHA-256 match between `models/` and `scaler/src/main/resources/model/`.
2. **Model artifact sync (`lstm_final.onnx`)** — SHA-256 match between `models/` and `scaler/src/main/resources/model/`.
3. **Golden fixture alignment** — `models/golden_example.json` window length and horizons match `models/lstm_meta.json`.
4. **KEDA ↔ Worker target** — `deploy/scaledobject.yaml` `scaleTargetRef.name` matches `deploy/worker.yaml`.
5. **KEDA ↔ Scaler route** — Trigger URL service name and `/api/scale` path match `deploy/scaler.yaml` and `ScaleController.java`.
6. **KEDA ↔ API schema** — `valueLocation` (`desiredReplicas`) matches `ScaleDecider.Decision`.
7. **Replica bounds** — `minReplicaCount`/`maxReplicaCount` in `deploy/scaledobject.yaml` match `scaler/src/main/resources/application.properties`.
8. **Readiness probe** — `deploy/scaler.yaml` readiness probe path (`/api/model`) and port (`8080`) match `ForecastController.java` and `server.port`.
9. **Worker port mapping** — `containerPort` and Service `targetPort` match in `deploy/worker.yaml`.

### 2. Interactive Evaluation Dashboard (`report.html`)
- **Zero external dependencies**: Single-file HTML with inline SVG charts (no CDN).
- **5 interactive tabs**: Overview, O1 Pod Lag, O2 Forecasting, O4/O5 Autoscaling (with per-minute timeline explorer), and Integrity Checks.
- **Dark/light mode toggle** and hover tooltips on chart bars.

### 3. Golden Fixture & Live API Smoke Testing (`integrity_validator.py`)
- Validates `models/golden_example.json` offline (`--golden`).
- Queries a live scaler instance (`--url`) across `/api/model`, `/api/settings`, `/api/status`, `/api/horizon`, and `/api/scale`.
- Optionally posts the golden fixture to `POST /api/forecast` (`--test-forecast`) and checks error within `--tolerance` (default `0.05`).

## Usage

Run from the repository root (Python 3 standard library only — no `pip install` needed):

```powershell
# Generate evaluation-suite/report.html and print terminal summary
python evaluation-suite/report_generator.py

# Summary only, exit non-zero if any integrity check fails (CI-friendly)
python evaluation-suite/report_generator.py --summary --strict

# Validate models/golden_example.json offline
python evaluation-suite/integrity_validator.py --golden

# Smoke-test a live scaler (e.g., via kubectl port-forward)
python evaluation-suite/integrity_validator.py --url http://localhost:8080 --test-forecast

# Run unit tests
python -m unittest discover -s evaluation-suite -v
```

## Technical Notes
- **Read-only**: Does not modify any model, manifest, Java source file, or load-test output.
- **Zero external dependencies**: Uses only Python 3 stdlib (`argparse`, `csv`, `datetime`, `hashlib`, `html`, `json`, `math`, `pathlib`, `re`, `statistics`, `unittest`, `urllib`).
- **CI-ready**: `--strict` returns exit code `1` if any integrity check fails.
