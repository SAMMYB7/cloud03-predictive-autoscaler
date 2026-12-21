#!/usr/bin/env python3
"""
Integrity Validator for CLOUD-03 model artifacts and scaler API.

Pure Python 3 standard library — works offline (--golden) or against a running
scaler instance (--url http://localhost:8080).

This tool validates:
- Golden fixture alignment with model metadata (offline via --golden)
- Live scaler API endpoint availability and response format (via --url)
- Live ONNX forecast output against models/golden_example.json (via --test-forecast)

(Note: SHA-256 model-artifact sync and Kubernetes manifest checks run in report_generator.py.)

Usage:
    python evaluation-suite/integrity_validator.py --golden
    python evaluation-suite/integrity_validator.py --url http://localhost:8080 --test-forecast
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import urllib.error
import urllib.request
from typing import Any


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def validate_golden_fixture(root: pathlib.Path) -> tuple[bool, list[str]]:
    messages: list[str] = []
    meta_path = root / "models" / "lstm_meta.json"
    golden_path = root / "models" / "golden_example.json"

    if not meta_path.is_file():
        return False, [f"Missing {meta_path}"]
    if not golden_path.is_file():
        return False, [f"Missing {golden_path}"]

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    golden = json.loads(golden_path.read_text(encoding="utf-8"))

    ok = True
    expected_lb = meta.get("look_back_min")
    series = golden.get("requests_per_min", [])
    if len(series) != expected_lb:
        ok = False
        messages.append(f"FAIL: golden requests_per_min length {len(series)} != look_back_min {expected_lb}")
    else:
        messages.append(f"PASS: requests_per_min length = {len(series)}")

    if any(not isinstance(v, (int, float)) or v < 0 for v in series):
        ok = False
        messages.append("FAIL: requests_per_min contains invalid or negative values")
    else:
        messages.append(f"PASS: values numeric & non-negative (min={min(series)}, max={max(series)})")

    expected_h = [str(h) for h in meta.get("horizons_min", [])]
    got_map = golden.get("expected_forecast_req_per_min", {})
    if list(got_map.keys()) != expected_h:
        ok = False
        messages.append(f"FAIL: expected horizons {list(got_map.keys())} != meta {expected_h}")
    else:
        messages.append(f"PASS: expected forecast horizons = {expected_h}")

    if not golden.get("window_end"):
        ok = False
        messages.append("FAIL: window_end missing")
    else:
        messages.append(f"PASS: window_end = {golden['window_end']}")

    return ok, messages


def http_json(url: str, payload: dict[str, Any] | None = None, timeout: float = 5.0) -> Any:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_live_scaler(base_url: str, root: pathlib.Path, test_forecast: bool, tolerance: float) -> tuple[bool, list[str]]:
    base = base_url.rstrip("/")
    messages: list[str] = []
    ok = True

    checks = [
        ("/api/model", ["horizons_min", "look_back_min"]),
        ("/api/settings", ["minReplicas", "maxReplicas", "capacityPerPod"]),
        ("/api/status", []),
        ("/api/horizon", []),
        ("/api/scale", ["desiredReplicas", "mode", "reason"]),
    ]

    for path, required_keys in checks:
        try:
            body = http_json(base + path)
            missing = [k for k in required_keys if k not in body]
            if missing:
                ok = False
                messages.append(f"FAIL: {path} missing keys: {missing}")
            else:
                messages.append(f"PASS: GET {path} OK")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            ok = False
            messages.append(f"FAIL: GET {path} -> {exc}")

    if test_forecast:
        golden_path = root / "models" / "golden_example.json"
        golden = json.loads(golden_path.read_text(encoding="utf-8"))
        # Convert "YYYY-MM-DD HH:MM:SS" to ISO-8601 LocalDateTime format expected by Spring Boot
        window_end = golden["window_end"].replace(" ", "T")
        payload = {"windowEnd": window_end, "requestsPerMin": golden["requests_per_min"]}
        try:
            resp = http_json(base + "/api/forecast", payload=payload)
            got = resp.get("forecastReqPerMin", [])
            exp = [golden["expected_forecast_req_per_min"][str(h)] for h in resp.get("horizonsMin", [])]
            if len(got) != len(exp) or not got:
                ok = False
                messages.append(f"FAIL: POST /api/forecast length mismatch got={len(got)} exp={len(exp)}")
            else:
                max_diff = max(abs(a - b) for a, b in zip(got, exp))
                if max_diff <= tolerance:
                    messages.append(f"PASS: POST /api/forecast matches golden (max_diff={max_diff:.4f}, latency={resp.get('latencyMs', 0):.2f} ms)")
                else:
                    ok = False
                    messages.append(f"FAIL: POST /api/forecast max_diff={max_diff:.4f} > tolerance {tolerance}")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as exc:
            ok = False
            messages.append(f"FAIL: POST /api/forecast -> {exc}")

    return ok, messages


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate CLOUD-03 golden fixture and/or live scaler API.")
    parser.add_argument("--root", type=pathlib.Path, default=REPO_ROOT)
    parser.add_argument("--golden", action="store_true", help="Validate models/golden_example.json offline")
    parser.add_argument("--url", help="Base URL of a running predictive-scaler (e.g. http://localhost:8080)")
    parser.add_argument("--test-forecast", action="store_true", help="POST golden_example.json to /api/forecast")
    parser.add_argument("--tolerance", type=float, default=0.05, help="Allowed abs diff vs golden forecast")
    args = parser.parse_args(argv)

    if not args.golden and not args.url:
        args.golden = True

    overall = True
    if args.golden:
        print("Offline golden fixture validation:")
        ok, msgs = validate_golden_fixture(args.root.resolve())
        overall = overall and ok
        for m in msgs:
            print(" ", m)

    if args.url:
        print(f"\nLive scaler API validation ({args.url}):")
        ok, msgs = check_live_scaler(args.url, args.root.resolve(), args.test_forecast, args.tolerance)
        overall = overall and ok
        for m in msgs:
            print(" ", m)

    return 0 if overall else 1


if __name__ == "__main__":
    raise SystemExit(main())
