#!/usr/bin/env python3
"""
CLOUD-03 Evaluation Report Generator (read-only over repo data).

Pure Python 3 standard library — no external packages or CDN assets required.
Reads actual experiment CSVs, logs, model metadata, and Kubernetes manifests
from the repository root and produces a standalone interactive HTML report at
evaluation-suite/report.html alongside a terminal summary.

Usage:
    python evaluation-suite/report_generator.py
    python evaluation-suite/report_generator.py --summary
    python evaluation-suite/report_generator.py --output custom_report.html --strict
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import html
import json
import math
import pathlib
import re
import statistics
import sys
from typing import Any


REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

O1_STAGES = [
    ("scale_issued", "created", "Scale issued -> created"),
    ("created", "scheduled", "Created -> scheduled"),
    ("pulling_start", "pulled_end", "Image pull"),
    ("scheduled", "initialized", "Scheduled -> initialized"),
    ("initialized", "containers_ready", "Initialized -> containers ready"),
    ("containers_ready", "ready", "Containers ready -> pod ready"),
    ("ready", "endpoint_registered", "Pod ready -> endpoint registered"),
    ("scale_issued", "endpoint_registered", "TOTAL (scale -> serving traffic)"),
]


def parse_iso_utc(value: str) -> dt.datetime | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ"):
        try:
            return dt.datetime.strptime(value, fmt).replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
    return None


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    idx = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (idx - lo)


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip()
    if s in ("", "null", "None", "undefined"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def load_o1_lag(root: pathlib.Path) -> list[dict[str, Any]]:
    lag_dir = root / "o1-lag-measurement" / "results"
    datasets: list[dict[str, Any]] = []
    if not lag_dir.is_dir():
        return datasets

    for csv_path in sorted(lag_dir.glob("*.csv")):
        with csv_path.open(encoding="utf-8", errors="ignore", newline="") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            continue
        stage_stats = []
        total_stats = None
        for start_col, end_col, label in O1_STAGES:
            vals = []
            for row in rows:
                t0 = parse_iso_utc(row.get(start_col, ""))
                t1 = parse_iso_utc(row.get(end_col, ""))
                if t0 is not None and t1 is not None:
                    vals.append((t1 - t0).total_seconds())
            if not vals:
                continue
            stat = {
                "label": label,
                "start": start_col,
                "end": end_col,
                "n": len(vals),
                "median": round(statistics.median(vals), 2),
                "p95": round(percentile(vals, 95), 2),
                "min": round(min(vals), 2),
                "max": round(max(vals), 2),
            }
            stage_stats.append(stat)
            if start_col == "scale_issued" and end_col == "endpoint_registered":
                total_stats = stat
        datasets.append({
            "file": csv_path.name,
            "rows": len(rows),
            "stages": stage_stats,
            "total": total_stats,
        })
    return datasets


def load_o2_metrics(root: pathlib.Path) -> dict[str, Any]:
    meta_path = root / "models" / "lstm_meta.json"
    metrics_path = root / "results" / "o2e_final_metrics.csv"
    dm_path = root / "results" / "o2e_dm_test.csv"

    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    grouped: dict[tuple[str, int, str], list[dict[str, float]]] = {}
    if metrics_path.is_file():
        with metrics_path.open(encoding="utf-8", errors="ignore", newline="") as f:
            for row in csv.DictReader(f):
                key = (row["split"], int(row["h_min"]), row["model"])
                grouped.setdefault(key, []).append({
                    "MAE": float(row["MAE"]),
                    "MASE": float(row["MASE"]),
                    "sMAPE": float(row["sMAPE"]),
                    "ramp_shortfall": float(row["ramp_shortfall"]),
                    "over": float(row["over"]),
                })

    summary_rows = []
    for (split, h_min, model), items in sorted(grouped.items(), key=lambda x: (x[0][0], x[0][1], x[0][2])):
        entry: dict[str, Any] = {
            "split": split,
            "h_min": h_min,
            "model": model,
            "seeds": len(items),
        }
        for col in ("MAE", "MASE", "sMAPE", "ramp_shortfall", "over"):
            vals = [i[col] for i in items]
            entry[f"{col}_mean"] = round(statistics.mean(vals), 4)
            entry[f"{col}_std"] = round(statistics.stdev(vals), 4) if len(vals) > 1 else 0.0
        summary_rows.append(entry)

    dm_rows = []
    if dm_path.is_file():
        with dm_path.open(encoding="utf-8", errors="ignore", newline="") as f:
            for row in csv.DictReader(f):
                dm_rows.append({
                    "h_min": int(row["h_min"]),
                    "comparison": row["comparison"],
                    "n": int(row["n"]),
                    "DM": round(float(row["DM"]), 3),
                    "p_value": row["p_value"],
                })

    return {
        "meta": meta,
        "summary": summary_rows,
        "dm_tests": dm_rows,
    }


def load_summary_csv(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows = []
    with path.open(encoding="utf-8", errors="ignore", newline="") as f:
        for row in csv.DictReader(f):
            parsed = dict(row)
            for k in ("sent", "ok", "slow", "failed", "max_pods", "scale_ups", "scale_downs", "needed_pod_minutes", "minutes"):
                if k in parsed and parsed[k] != "":
                    parsed[k] = int(float(parsed[k]))
            for k in ("violation_pct", "p95_ms", "pod_minutes", "avg_pods", "predictive_pct", "g1_pct"):
                if k in parsed and parsed[k] != "":
                    parsed[k] = float(parsed[k])
            rows.append(parsed)
    return rows


def load_timelines(log_dir: pathlib.Path) -> dict[str, dict[str, Any]]:
    """Extract per-minute series from experiment .log files for interactive charts."""
    timelines: dict[str, dict[str, Any]] = {}
    if not log_dir.is_dir():
        return timelines

    for log_path in sorted(log_dir.glob("*.log")):
        if log_path.name in ("o4.log", "o5.log", "settings.log"):
            continue
        mins: list[dict[str, Any]] = []
        ready_by_min: dict[str, list[float]] = {}
        desired_by_min: dict[str, list[float]] = {}
        g1_by_min: dict[str, int] = {}
        run_name = None

        with log_path.open(encoding="utf-8", errors="ignore") as f:
            for line in f:
                idx = min((line.find(k) for k in ("TICK,", "MIN,") if k in line), default=-1)
                if idx < 0:
                    continue
                row = next(csv.reader([line[idx:].strip()]))
                if len(row) < 4 or row[1] == "run" or row[3] == "ERR":
                    continue
                if row[0] == "TICK" and len(row) >= 12:
                    run_name = row[1]
                    tmin = row[3]
                    rdy = parse_float(row[5])
                    des = parse_float(row[6])
                    if rdy is not None:
                        ready_by_min.setdefault(tmin, []).append(rdy)
                    if des is not None:
                        desired_by_min.setdefault(tmin, []).append(des)
                    if "G1" in row[11]:
                        g1_by_min[tmin] = g1_by_min.get(tmin, 0) + 1
                elif row[0] == "MIN" and len(row) >= 9:
                    run_name = row[1]
                    tmin = row[2]
                    planned = int(parse_float(row[3]) or 0)
                    slow = int(parse_float(row[6]) or 0)
                    failed = int(parse_float(row[7]) or 0)
                    p95 = int(parse_float(row[8]) or 0)
                    mins.append({
                        "t": tmin,
                        "load": planned,
                        "violations": slow + failed,
                        "slow": slow,
                        "failed": failed,
                        "p95_ms": p95,
                    })

        if run_name and mins:
            for item in mins:
                tmin = item["t"]
                rlist = ready_by_min.get(tmin, [])
                dlist = desired_by_min.get(tmin, [])
                item["ready_pods"] = round(statistics.mean(rlist), 2) if rlist else 0.0
                item["desired_pods"] = round(statistics.mean(dlist), 2) if dlist else 0.0
                item["g1_ticks"] = g1_by_min.get(tmin, 0)
            timelines[run_name] = {
                "run": run_name,
                "minutes": mins,
            }
    return timelines


def extract_yaml_value(text: str, key: str) -> str | None:
    pattern = re.compile(rf"^\s*{re.escape(key)}\s*:\s*['\"]?([^'\"#\r\n]+?)['\"]?\s*$", re.MULTILINE)
    m = pattern.search(text)
    return m.group(1).strip() if m else None


def parse_properties(path: pathlib.Path) -> dict[str, str]:
    props: dict[str, str] = {}
    if not path.is_file():
        return props
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        props[k.strip()] = v.strip()
    return props


def run_integrity_checks(root: pathlib.Path) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, detail: str, category: str) -> None:
        checks.append({
            "name": name,
            "status": "PASS" if passed else "FAIL",
            "detail": detail,
            "category": category,
        })

    # 1-2: Model artifact drift checks (models/ vs scaler/src/main/resources/model/)
    for fname in ("lstm_meta.json", "lstm_final.onnx"):
        src = root / "models" / fname
        dst = root / "scaler" / "src" / "main" / "resources" / "model" / fname
        if src.is_file() and dst.is_file():
            h1, h2 = sha256_file(src), sha256_file(dst)
            add(
                f"Model artifact sync: {fname}",
                h1 == h2,
                f"SHA-256 matches ({h1[:12]}...)" if h1 == h2 else f"Mismatch: models={h1[:12]} vs scaler={h2[:12]}",
                "Model",
            )
        else:
            add(f"Model artifact sync: {fname}", False, f"Missing file: src={src.is_file()}, dst={dst.is_file()}", "Model")

    # 3: Golden example alignment with lstm_meta.json
    meta_path = root / "models" / "lstm_meta.json"
    golden_path = root / "models" / "golden_example.json"
    if meta_path.is_file() and golden_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        golden = json.loads(golden_path.read_text(encoding="utf-8"))
        exp_lb = meta.get("look_back_min")
        got_lb = len(golden.get("requests_per_min", []))
        exp_h = [str(h) for h in meta.get("horizons_min", [])]
        got_h = list(golden.get("expected_forecast_req_per_min", {}).keys())
        ok = (exp_lb == got_lb) and (exp_h == got_h)
        add(
            "Golden example matches model metadata",
            ok,
            f"look_back={got_lb}/{exp_lb}, horizons={got_h} vs {exp_h}",
            "Model",
        )
    else:
        add("Golden example matches model metadata", False, "Missing lstm_meta.json or golden_example.json", "Model")

    # Read deploy manifests and properties
    scaled_txt = (root / "deploy" / "scaledobject.yaml").read_text(encoding="utf-8") if (root / "deploy" / "scaledobject.yaml").is_file() else ""
    worker_txt = (root / "deploy" / "worker.yaml").read_text(encoding="utf-8") if (root / "deploy" / "worker.yaml").is_file() else ""
    scaler_txt = (root / "deploy" / "scaler.yaml").read_text(encoding="utf-8") if (root / "deploy" / "scaler.yaml").is_file() else ""
    props = parse_properties(root / "scaler" / "src" / "main" / "resources" / "application.properties")
    scale_ctrl = (root / "scaler" / "src" / "main" / "java" / "edu" / "klu" / "cloud03" / "scaler" / "ScaleController.java").read_text(encoding="utf-8") if (root / "scaler" / "src" / "main" / "java" / "edu" / "klu" / "cloud03" / "scaler" / "ScaleController.java").is_file() else ""
    forecast_ctrl = (root / "scaler" / "src" / "main" / "java" / "edu" / "klu" / "cloud03" / "scaler" / "ForecastController.java").read_text(encoding="utf-8") if (root / "scaler" / "src" / "main" / "java" / "edu" / "klu" / "cloud03" / "scaler" / "ForecastController.java").is_file() else ""
    decider_txt = (root / "scaler" / "src" / "main" / "java" / "edu" / "klu" / "cloud03" / "scaler" / "ScaleDecider.java").read_text(encoding="utf-8") if (root / "scaler" / "src" / "main" / "java" / "edu" / "klu" / "cloud03" / "scaler" / "ScaleDecider.java").is_file() else ""

    # 4: KEDA scaleTargetRef matches worker Deployment name
    m_target = re.search(r"scaleTargetRef:\s*\r?\n\s*name:\s*(\S+)", scaled_txt)
    m_worker = re.search(r"kind:\s*Deployment[\s\S]*?metadata:\s*\r?\n\s*name:\s*(\S+)", worker_txt)
    t_val = m_target.group(1) if m_target else None
    w_val = m_worker.group(1) if m_worker else None
    add(
        "KEDA scaleTargetRef matches worker Deployment",
        bool(t_val and w_val and t_val == w_val),
        f"scaledobject={t_val}, worker={w_val}",
        "Kubernetes",
    )

    # 5: KEDA trigger URL service & endpoint match scaler Service & ScaleController
    m_url = re.search(r'url:\s*"?(http://([^./:\s]+)[^"\s]*?(/api/[^"\s]+))"?', scaled_txt)
    m_svc = re.search(r"^kind:\s*Service\s*$\r?\nmetadata:\s*\r?\n\s*name:\s*(\S+)", scaler_txt, re.MULTILINE)
    url_svc = m_url.group(2) if m_url else None
    url_path = m_url.group(3) if m_url else None
    svc_name = m_svc.group(1) if m_svc else None
    has_scale_route = bool(url_path == "/api/scale" and '@GetMapping("/scale")' in scale_ctrl)
    add(
        "KEDA trigger URL matches scaler Service & route",
        bool(url_svc and svc_name and url_svc == svc_name and has_scale_route),
        f"service={url_svc} vs {svc_name}, path={url_path}",
        "Kubernetes",
    )

    # 6: KEDA valueLocation matches ScaleDecider.Decision field
    val_loc = extract_yaml_value(scaled_txt, "valueLocation")
    has_field = bool(val_loc and re.search(rf"record\s+Decision\([^)]*\b{re.escape(val_loc)}\b", decider_txt))
    add(
        "KEDA valueLocation matches Decision record",
        has_field,
        f"valueLocation={val_loc}",
        "API",
    )

    # 7: Replica bounds consistent between KEDA ScaledObject and application.properties
    k_min = extract_yaml_value(scaled_txt, "minReplicaCount")
    k_max = extract_yaml_value(scaled_txt, "maxReplicaCount")
    p_min = props.get("scaler.replicas.min")
    p_max = props.get("scaler.replicas.max")
    add(
        "Replica bounds match (KEDA vs application.properties)",
        bool(k_min and k_max and k_min == p_min and k_max == p_max),
        f"min={k_min}/{p_min}, max={k_max}/{p_max}",
        "Config",
    )

    # 8: Readiness probe path & port match ForecastController & server.port
    m_probe_path = re.search(r"readinessProbe:[\s\S]*?path:\s*(\S+)", scaler_txt)
    m_probe_port = re.search(r"readinessProbe:[\s\S]*?port:\s*(\d+)", scaler_txt)
    probe_path = m_probe_path.group(1) if m_probe_path else None
    probe_port = m_probe_port.group(1) if m_probe_port else None
    srv_port = props.get("server.port")
    probe_route_ok = bool(probe_path == "/api/model" and '@GetMapping("/model")' in forecast_ctrl)
    add(
        "Scaler readinessProbe matches server port & /api/model",
        bool(probe_route_ok and probe_port and probe_port == srv_port),
        f"path={probe_path}, port={probe_port}/{srv_port}",
        "Kubernetes",
    )

    # 9: Worker Service targetPort matches containerPort
    m_w_cport = re.search(r"containerPort:\s*(\d+)", worker_txt)
    m_w_tport = re.search(r"targetPort:\s*(\d+)", worker_txt)
    wc = m_w_cport.group(1) if m_w_cport else None
    wt = m_w_tport.group(1) if m_w_tport else None
    add(
        "Worker Service targetPort matches containerPort",
        bool(wc and wt and wc == wt),
        f"containerPort={wc}, targetPort={wt}",
        "Kubernetes",
    )

    return checks


def compute_insights(
    o1: list[dict[str, Any]],
    o2: dict[str, Any],
    o4_summary: list[dict[str, Any]],
    o5_summary: list[dict[str, Any]],
) -> list[dict[str, str]]:
    """Derive concise engineering takeaways directly from loaded repo metrics."""
    insights: list[dict[str, str]] = []

    java = next((d for d in o1 if d["file"] == "lag_results_java.csv" and d.get("total")), None)
    nginx = next((d for d in o1 if d["file"] == "lag_results.csv" and d.get("total")), None)
    if java and nginx and nginx["total"]["median"] > 0:
        jm = java["total"]["median"]
        nm = nginx["total"]["median"]
        insights.append({
            "stage": "O1 · Start-up Lag",
            "headline": f"Java pods start {jm / nm:.1f}x slower than cached nginx ({jm:.0f} s vs {nm:.0f} s median)",
            "significance": "Reactive scaling reacts only after load arrives, leaving pods unavailable for ~90 s; this motivates look-ahead forecasting.",
        })

    test_rows = [r for r in o2.get("summary", []) if r["split"] == "test" and r["h_min"] == 2]
    lstm = next((r for r in test_rows if r["model"] == "lstm"), None)
    pers = next((r for r in test_rows if r["model"] == "persistence"), None)
    dm_h2_p = next((r for r in o2.get("dm_tests", []) if r["h_min"] == 2 and "persistence" in r["comparison"]), None)
    if lstm and pers and pers["MAE_mean"] > 0:
        pct_gain = (pers["MAE_mean"] - lstm["MAE_mean"]) / pers["MAE_mean"] * 100.0
        dm_note = f", DM={dm_h2_p['DM']:.2f}" if dm_h2_p else ""
        insights.append({
            "stage": "O2 · Forecast Accuracy",
            "headline": f"LSTM cuts h=2 min MAE by {pct_gain:.1f}% vs persistence ({lstm['MAE_mean']:.2f} vs {pers['MAE_mean']:.2f}{dm_note})",
            "significance": "Lower forecast error reduces both under-provisioning on ramps and unnecessary scale-ups during calm periods.",
        })

    by_run = {r["run"]: r for r in o4_summary}
    if {"fast_P", "fast_P0", "slow_P", "slow_P0", "slow_R"}.issubset(by_run):
        fp, fp0 = by_run["fast_P"], by_run["fast_P0"]
        sp, sp0, sr = by_run["slow_P"], by_run["slow_P0"], by_run["slow_R"]
        insights.append({
            "stage": "O4 · Guard G1 Impact",
            "headline": f"G1 cuts violations from {fp0['violation_pct']:.2f}% -> {fp['violation_pct']:.2f}% (fast) and {sp0['violation_pct']:.2f}% -> {sp['violation_pct']:.2f}% (slow)",
            "significance": (
                f"Without G1, under-forecasts leave pods starved. With G1, slow-startup p95 improves "
                f"({sr['p95_ms']:.0f} -> {sp['p95_ms']:.0f} ms) with fewer scale actions "
                f"({sp['scale_ups']}/{sp['scale_downs']} vs {sr['scale_ups']}/{sr['scale_downs']})."
            ),
        })

    o5_map = {r["run"]: r for r in o5_summary}
    if {"burst_P", "burst_P0", "burst_R"}.issubset(o5_map):
        bp, bp0, br = o5_map["burst_P"], o5_map["burst_P0"], o5_map["burst_R"]
        insights.append({
            "stage": "O5 · Burst Limitation",
            "headline": f"Burst violations: P={bp['violation_pct']:.2f}%, P0={bp0['violation_pct']:.2f}%, R={br['violation_pct']:.2f}%",
            "significance": "Smoothed forecasting struggles on extreme sudden spikes, showing why reactive safety guards remain necessary alongside ML.",
        })

    return insights


def collect_report_data(root: pathlib.Path) -> dict[str, Any]:
    o1 = load_o1_lag(root)
    o2 = load_o2_metrics(root)
    o4_summary = load_summary_csv(root / "results" / "o4" / "analysis" / "o4_summary.csv")
    o5_summary = load_summary_csv(root / "results" / "o5" / "analysis" / "o4_summary.csv")
    o4_timelines = load_timelines(root / "results" / "o4" / "20261125_2136")
    o5_timelines = load_timelines(root / "results" / "o5")
    checks = run_integrity_checks(root)
    insights = compute_insights(o1, o2, o4_summary, o5_summary)
    return {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "repo_name": root.name,
        "o1": o1,
        "o2": o2,
        "o4_summary": o4_summary,
        "o5_summary": o5_summary,
        "timelines": {**o4_timelines, **o5_timelines},
        "checks": checks,
        "insights": insights,
    }


def render_html(data: dict[str, Any]) -> str:
    payload = json.dumps(data).replace("</", "<\\/")
    passed = sum(1 for c in data["checks"] if c["status"] == "PASS")
    total_checks = len(data["checks"])
    meta = data["o2"].get("meta", {})
    h2_mae = meta.get("test_h2_MAE_mean_5seeds")
    h2_std = meta.get("test_h2_MAE_std_5seeds")
    java_main = next((d for d in data["o1"] if d["file"] == "lag_results_java.csv"), None)
    java_med = f"{java_main['total']['median']:.0f} s" if java_main and java_main.get("total") else "N/A"
    o4_best = min(data["o4_summary"], key=lambda r: r["violation_pct"]) if data["o4_summary"] else None
    o5_best = min(data["o5_summary"], key=lambda r: r["violation_pct"]) if data["o5_summary"] else None

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CLOUD-03 · Predictive Autoscaler Evaluation Dashboard</title>
<style>
  :root {{
    --bg: #f6f8fb;
    --surface: #ffffff;
    --surface-2: #eef2f7;
    --text: #152033;
    --muted: #5a6b84;
    --border: #d8e0eb;
    --accent: #1f6fb4;
    --reactive: #6b7280;
    --p0: #d97706;
    --pass: #15803d;
    --pass-bg: #dcfce7;
    --fail: #b91c1c;
    --fail-bg: #fee2e2;
    --shadow: 0 2px 10px rgba(15, 23, 42, 0.06);
  }}
  [data-theme="dark"] {{
    --bg: #0f172a;
    --surface: #1e293b;
    --surface-2: #273449;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --border: #334155;
    --accent: #38bdf8;
    --reactive: #94a3b8;
    --p0: #fbbf24;
    --pass: #4ade80;
    --pass-bg: rgba(22, 163, 74, 0.2);
    --fail: #f87171;
    --fail-bg: rgba(220, 38, 38, 0.2);
    --shadow: 0 4px 16px rgba(0, 0, 0, 0.35);
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
  }}
  .wrap {{ max-width: 1180px; margin: 0 auto; padding: 24px 20px 48px; }}
  header {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px;
    padding-bottom: 18px; border-bottom: 1px solid var(--border); margin-bottom: 20px;
  }}
  h1 {{ margin: 0; font-size: 1.45rem; letter-spacing: -0.02em; }}
  .sub {{ color: var(--muted); font-size: 0.88rem; margin-top: 3px; }}
  .btn {{
    background: var(--surface); color: var(--text); border: 1px solid var(--border);
    padding: 7px 14px; border-radius: 8px; cursor: pointer; font-size: 0.85rem; font-weight: 500;
  }}
  .btn:hover {{ background: var(--surface-2); }}
  .kpis {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 14px; margin-bottom: 22px;
  }}
  .card {{
    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
    padding: 16px 18px; box-shadow: var(--shadow);
  }}
  .kpi-label {{ font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }}
  .kpi-value {{ font-size: 1.55rem; font-weight: 700; margin: 4px 0 2px; }}
  .kpi-note {{ font-size: 0.8rem; color: var(--muted); }}
  .tabs {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }}
  .tab {{
    padding: 8px 15px; border-radius: 8px; border: 1px solid var(--border);
    background: var(--surface); color: var(--muted); cursor: pointer; font-weight: 500; font-size: 0.88rem;
  }}
  .tab.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
  [data-theme="dark"] .tab.active {{ color: #0f172a; font-weight: 700; }}
  .panel {{ display: none; }}
  .panel.active {{ display: block; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 16px; }}
  h2 {{ margin: 0 0 12px; font-size: 1.08rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.86rem; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid var(--border); text-align: left; }}
  th {{ color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.03em; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  .badge {{
    display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 0.74rem; font-weight: 700;
  }}
  .badge.PASS {{ background: var(--pass-bg); color: var(--pass); }}
  .badge.FAIL {{ background: var(--fail-bg); color: var(--fail); }}
  .controls {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px; }}
  select {{
    background: var(--surface); color: var(--text); border: 1px solid var(--border);
    padding: 6px 10px; border-radius: 8px; font-size: 0.86rem;
  }}
  .chart-box {{ width: 100%; overflow-x: auto; }}
  svg {{ display: block; width: 100%; height: auto; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 16px; font-size: 0.8rem; color: var(--muted); margin-top: 8px; }}
  .swatch {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }}
  .mt {{ margin-top: 16px; }}
  footer {{ margin-top: 30px; font-size: 0.78rem; color: var(--muted); text-align: center; }}
  .pill {{
    display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 0.76rem;
    background: var(--surface-2); color: var(--text); margin-right: 4px;
  }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>CLOUD-03 · Predictive Autoscaler Evaluation Dashboard</h1>
      <div class="sub">Generated {html.escape(data["generated_at_utc"])} · Read-only analysis of existing repository artifacts (zero external dependencies)</div>
    </div>
    <button class="btn" id="themeBtn" type="button">Toggle Theme</button>
  </header>

  <section class="kpis">
    <div class="card">
      <div class="kpi-label">O1 Java Pod Start-up Lag</div>
      <div class="kpi-value">{html.escape(java_med)}</div>
      <div class="kpi-note">Median scale → endpoint (lag_results_java.csv)</div>
    </div>
    <div class="card">
      <div class="kpi-label">O2 LSTM Test MAE (h = 2 min)</div>
      <div class="kpi-value">{f"{h2_mae:.2f}" if isinstance(h2_mae, (int, float)) else "N/A"}</div>
      <div class="kpi-note">5-seed mean ± {f"{h2_std:.3f}" if isinstance(h2_std, (int, float)) else "N/A"} req/min</div>
    </div>
    <div class="card">
      <div class="kpi-label">O4 Best SLO Violation Rate</div>
      <div class="kpi-value">{f"{o4_best['violation_pct']:.2f}%" if o4_best else "N/A"}</div>
      <div class="kpi-note">{html.escape(o4_best['run']) if o4_best else "No O4 summary"}</div>
    </div>
    <div class="card">
      <div class="kpi-label">O5 Burst Best Violation Rate</div>
      <div class="kpi-value">{f"{o5_best['violation_pct']:.2f}%" if o5_best else "N/A"}</div>
      <div class="kpi-note">{html.escape(o5_best['run']) if o5_best else "No O5 summary"}</div>
    </div>
    <div class="card">
      <div class="kpi-label">Integrity Checks</div>
      <div class="kpi-value">{passed}/{total_checks}</div>
      <div class="kpi-note">Config, K8s manifest & model SHA-256 sync</div>
    </div>
  </section>

  <nav class="tabs">
    <button class="tab active" data-tab="overview">Overview</button>
    <button class="tab" data-tab="o1">O1 · Pod Lag</button>
    <button class="tab" data-tab="o2">O2 · Forecasting</button>
    <button class="tab" data-tab="o45">O4 / O5 · Autoscaling</button>
    <button class="tab" data-tab="checks">Integrity Checks</button>
  </nav>

  <section class="panel active" id="tab-overview">
    <div class="grid-2">
      <div class="card">
        <h2>End-to-End Architecture Summary</h2>
        <p style="margin:0 0 10px;color:var(--muted);font-size:0.88rem;">
          This dashboard consolidates all four stages of <strong>CLOUD-03</strong> directly from repository CSVs, experiment logs, model metadata, and Kubernetes manifests.
        </p>
        <table>
          <thead><tr><th>Stage</th><th>Folder</th><th>Role</th></tr></thead>
          <tbody>
            <tr><td>O1</td><td><code>o1-lag-measurement/</code></td><td>Measures pod start-up lag from scale command to endpoint registration</td></tr>
            <tr><td>O2</td><td><code>forecast/</code>, <code>models/</code></td><td>Trains & freezes LSTM (ONNX) forecaster for horizons {html.escape(str(meta.get("horizons_min", [])))} min</td></tr>
            <tr><td>O3</td><td><code>scaler/</code>, <code>worker/</code>, <code>deploy/</code></td><td>Spring Boot ONNX scaler + KEDA ScaledObject + guards G1/G2/G3</td></tr>
            <tr><td>O4 / O5</td><td><code>loadtest/</code>, <code>results/</code></td><td>k6 NASA trace replays comparing R (reactive), P (predictive+G1), P0 (no G1)</td></tr>
          </tbody>
        </table>
      </div>
      <div class="card">
        <h2>O4 / O5 Violation Rate Snapshot</h2>
        <div class="chart-box" id="overviewChart"></div>
        <div class="legend">
          <span><span class="swatch" style="background:var(--reactive)"></span>R (Reactive)</span>
          <span><span class="swatch" style="background:var(--accent)"></span>P (Predictive + G1)</span>
          <span><span class="swatch" style="background:var(--p0)"></span>P0 (Predictive, no G1)</span>
        </div>
      </div>
    </div>
    <div class="card mt">
      <h2>Key Findings & Significance (Computed from Repo Data)</h2>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Stage</th><th>Key Finding</th><th>Why It Matters</th></tr></thead>
          <tbody id="insightsBody"></tbody>
        </table>
      </div>
    </div>
    <div class="card mt">
      <h2>Model Metadata (<code>models/lstm_meta.json</code>)</h2>
      <div id="metaPills"></div>
    </div>
  </section>

  <section class="panel" id="tab-o1">
    <div class="card">
      <div class="controls">
        <h2 style="margin:0;">O1 Pod Start-up Lag Breakdown</h2>
        <select id="o1Select"></select>
      </div>
      <div class="chart-box" id="o1Chart"></div>
      <div class="mt" style="overflow-x:auto;">
        <table>
          <thead><tr><th>Stage</th><th class="num">Median (s)</th><th class="num">P95 (s)</th><th class="num">Min (s)</th><th class="num">Max (s)</th><th class="num">n</th></tr></thead>
          <tbody id="o1Body"></tbody>
        </table>
      </div>
    </div>
    <div class="card mt">
      <h2>All O1 Datasets Compared</h2>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>CSV File</th><th class="num">Rows</th><th class="num">Total Median (s)</th><th class="num">Total P95 (s)</th><th class="num">Min (s)</th><th class="num">Max (s)</th></tr></thead>
          <tbody id="o1AllBody"></tbody>
        </table>
      </div>
    </div>
  </section>

  <section class="panel" id="tab-o2">
    <div class="grid-2">
      <div class="card">
        <div class="controls">
          <h2 style="margin:0;">MAE by Forecast Horizon</h2>
          <select id="o2Split">
            <option value="test">Test split</option>
            <option value="val">Validation split</option>
          </select>
        </div>
        <div class="chart-box" id="o2Chart"></div>
        <div class="legend">
          <span><span class="swatch" style="background:var(--accent)"></span>LSTM (5-seed mean)</span>
          <span><span class="swatch" style="background:var(--reactive)"></span>Persistence baseline</span>
        </div>
      </div>
      <div class="card">
        <h2>Diebold-Mariano Significance Tests (<code>o2e_dm_test.csv</code>)</h2>
        <div style="overflow-x:auto;">
          <table>
            <thead><tr><th>h (min)</th><th>Comparison</th><th class="num">n</th><th class="num">DM stat</th><th class="num">p-value</th></tr></thead>
            <tbody id="dmBody"></tbody>
          </table>
        </div>
        <p style="font-size:0.78rem;color:var(--muted);margin-top:10px;">Negative DM values indicate the first model (LSTM) achieved lower forecast error than the baseline.</p>
      </div>
    </div>
    <div class="card mt">
      <h2>Detailed O2 Metrics</h2>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Split</th><th class="num">h (min)</th><th>Model</th><th class="num">Seeds</th><th class="num">MAE</th><th class="num">MASE</th><th class="num">sMAPE (%)</th><th class="num">Ramp Shortfall</th><th class="num">Over</th></tr></thead>
          <tbody id="o2Body"></tbody>
        </table>
      </div>
    </div>
  </section>

  <section class="panel" id="tab-o45">
    <div class="grid-2">
      <div class="card">
        <h2>O4 Replay · Violations (%)</h2>
        <div class="chart-box" id="o4ViolChart"></div>
      </div>
      <div class="card">
        <h2>O4 Replay · Pod-Minutes</h2>
        <div class="chart-box" id="o4CostChart"></div>
      </div>
    </div>
    <div class="card mt">
      <div class="controls">
        <h2 style="margin:0;">Per-Minute Timeline Explorer</h2>
        <select id="timelineSelect"></select>
      </div>
      <div class="chart-box" id="timelineChart"></div>
      <div class="legend">
        <span><span class="swatch" style="background:#dc2626"></span>Violations / min (left axis)</span>
        <span><span class="swatch" style="background:var(--accent)"></span>Ready pods (right axis)</span>
        <span><span class="swatch" style="background:#9ca3af"></span>Planned load ÷ 40 (ref pods)</span>
      </div>
    </div>
    <div class="card mt">
      <h2>O4 & O5 Summary Table</h2>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Suite</th><th>Run</th><th class="num">Sent</th><th class="num">Violation %</th><th class="num">p95 (ms)</th><th class="num">Pod-Min</th><th class="num">Max Pods</th><th class="num">Scale Ups/Downs</th><th class="num">G1 %</th><th>Worst Minute</th></tr></thead>
          <tbody id="o45Body"></tbody>
        </table>
      </div>
    </div>
  </section>

  <section class="panel" id="tab-checks">
    <div class="card">
      <h2>Automated Repository & Manifest Consistency Checks</h2>
      <p style="margin:0 0 12px;color:var(--muted);font-size:0.86rem;">
        Cross-checks <code>models/</code> vs bundled scaler model SHA-256 hashes, <code>deploy/*.yaml</code>, <code>application.properties</code>, and Spring Boot controller/record definitions.
      </p>
      <div style="overflow-x:auto;">
        <table>
          <thead><tr><th>Status</th><th>Category</th><th>Check</th><th>Details</th></tr></thead>
          <tbody id="checksBody"></tbody>
        </table>
      </div>
    </div>
  </section>

  <footer>CLOUD-03 · Generated by <code>evaluation-suite/report_generator.py</code> · No source files were modified.</footer>
</div>

<script id="reportData" type="application/json">{payload}</script>
<script>
(() => {{
  const data = JSON.parse(document.getElementById("reportData").textContent);
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[c]));
  const colorForRun = r => r.endsWith("_P0") ? "var(--p0)" : r.endsWith("_P") ? "var(--accent)" : "var(--reactive)";

  // Theme toggle
  const btn = document.getElementById("themeBtn");
  const saved = localStorage.getItem("cloud03-theme");
  if (saved) document.documentElement.dataset.theme = saved;
  btn.addEventListener("click", () => {{
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("cloud03-theme", next);
  }});

  // Tabs
  document.querySelectorAll(".tab").forEach(tab => {{
    tab.addEventListener("click", () => {{
      document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
      document.querySelectorAll(".panel").forEach(p => p.classList.remove("active"));
      tab.classList.add("active");
      document.getElementById("tab-" + tab.dataset.tab).classList.add("active");
    }});
  }});

  // Generic bar chart SVG
  function barChartSVG(items, opts = {{}}) {{
    const rotate = items.length > 6 || items.some(i => String(i.label).length > 12);
    const W = opts.width || 560, H = opts.height || (rotate ? 260 : 230);
    const padL = 48, padR = 16, padT = 20, padB = rotate ? 76 : 44;
    const iw = W - padL - padR, ih = H - padT - padB;
    const maxV = Math.max(opts.minMax || 0.001, ...items.map(i => i.value)) * 1.12;
    const bw = Math.max(12, iw / Math.max(1, items.length) * 0.62);
    const step = iw / Math.max(1, items.length);
    let out = `<svg viewBox="0 0 ${{W}} ${{H}}">`;
    for (let g = 0; g <= 4; g++) {{
      const val = maxV * (g / 4);
      const y = padT + ih - (val / maxV) * ih;
      out += `<line x1="${{padL}}" y1="${{y}}" x2="${{W - padR}}" y2="${{y}}" stroke="var(--border)" stroke-dasharray="3 3"/>`;
      out += `<text x="${{padL - 6}}" y="${{y + 4}}" text-anchor="end" font-size="10" fill="var(--muted)">${{val.toFixed(opts.digits ?? 0)}}</text>`;
    }}
    items.forEach((it, idx) => {{
      const x = padL + idx * step + (step - bw) / 2;
      const h = (it.value / maxV) * ih;
      const y = padT + ih - h;
      const cx = x + bw / 2;
      out += `<rect x="${{x}}" y="${{y}}" width="${{bw}}" height="${{h}}" rx="4" fill="${{it.color || 'var(--accent)'}}"><title>${{esc(it.label)}}: ${{it.value}}${{esc(opts.unit || '')}}</title></rect>`;
      out += `<text x="${{cx}}" y="${{y - 5}}" text-anchor="middle" font-size="10" fill="var(--text)">${{it.value.toFixed(opts.valDigits ?? 1)}}</text>`;
      if (rotate) {{
        out += `<text x="${{cx}}" y="${{padT + ih + 14}}" text-anchor="end" transform="rotate(-30 ${{cx}} ${{padT + ih + 14}})" font-size="10" fill="var(--muted)">${{esc(it.label)}}</text>`;
      }} else {{
        out += `<text x="${{cx}}" y="${{padT + ih + 16}}" text-anchor="middle" font-size="10" fill="var(--muted)">${{esc(it.label)}}</text>`;
      }}
    }});
    if (opts.yLabel) {{
      out += `<text x="12" y="${{padT + ih / 2}}" transform="rotate(-90 12 ${{padT + ih / 2}})" text-anchor="middle" font-size="10" fill="var(--muted)">${{esc(opts.yLabel)}}</text>`;
    }}
    return out + "</svg>";
  }}

  // Key findings & significance
  document.getElementById("insightsBody").innerHTML = (data.insights || []).map(item =>
    `<tr><td><span class="pill">${{esc(item.stage)}}</span></td><td><strong>${{esc(item.headline)}}</strong></td><td style="color:var(--muted)">${{esc(item.significance)}}</td></tr>`
  ).join("");

  // Metadata pills
  const meta = data.o2.meta || {{}};
  const pills = [
    `look_back_min: ${{meta.look_back_min}}`,
    `hidden: ${{meta.hidden}}`,
    `horizons: [${{(meta.horizons_min || []).join(", ")}}] min`,
    `features: ${{(meta.features || []).join(", ")}}`,
    `seed: ${{meta.seed}}`,
    `train: ${{(meta.splits?.train || []).join(" → ")}}`,
    `test: ${{(meta.splits?.test || []).join(" → ")}}`,
  ];
  document.getElementById("metaPills").innerHTML = pills.map(p => `<span class="pill">${{esc(p)}}</span>`).join(" ");

  // Overview chart
  const combined = [...data.o4_summary, ...data.o5_summary];
  document.getElementById("overviewChart").innerHTML = barChartSVG(
    combined.map(r => ({{ label: r.run, value: r.violation_pct, color: colorForRun(r.run) }})),
    {{ unit: "%", yLabel: "Violations (%)", height: 240 }}
  );

  // O1 tab
  const o1Sel = document.getElementById("o1Select");
  data.o1.forEach((d, idx) => {{
    const opt = document.createElement("option");
    opt.value = idx;
    opt.textContent = `${{d.file}} (${{d.rows}} rows)`;
    o1Sel.appendChild(opt);
  }});
  const defaultJava = data.o1.findIndex(d => d.file === "lag_results_java.csv");
  if (defaultJava >= 0) o1Sel.value = defaultJava;

  function renderO1() {{
    const d = data.o1[Number(o1Sel.value)];
    if (!d) return;
    const stages = d.stages.filter(s => !s.label.startsWith("TOTAL"));
    document.getElementById("o1Chart").innerHTML = barChartSVG(
      stages.map(s => ({{ label: s.end, value: s.median, color: s.end === "containers_ready" ? "var(--p0)" : "var(--accent)" }})),
      {{ width: 920, height: 240, unit: " s", yLabel: "Median (s)" }}
    );
    document.getElementById("o1Body").innerHTML = d.stages.map(s =>
      `<tr${{s.label.startsWith("TOTAL") ? ' style="font-weight:700;background:var(--surface-2)"' : ''}}><td>${{esc(s.label)}}</td><td class="num">${{s.median.toFixed(2)}}</td><td class="num">${{s.p95.toFixed(2)}}</td><td class="num">${{s.min.toFixed(2)}}</td><td class="num">${{s.max.toFixed(2)}}</td><td class="num">${{s.n}}</td></tr>`
    ).join("");
  }}
  o1Sel.addEventListener("change", renderO1);
  renderO1();

  document.getElementById("o1AllBody").innerHTML = data.o1.map(d => {{
    const t = d.total || {{}};
    return `<tr><td><code>${{esc(d.file)}}</code></td><td class="num">${{d.rows}}</td><td class="num">${{t.median != null ? t.median.toFixed(2) : "—"}}</td><td class="num">${{t.p95 != null ? t.p95.toFixed(2) : "—"}}</td><td class="num">${{t.min != null ? t.min.toFixed(2) : "—"}}</td><td class="num">${{t.max != null ? t.max.toFixed(2) : "—"}}</td></tr>`;
  }}).join("");

  // O2 tab
  const o2Split = document.getElementById("o2Split");
  function renderO2Chart() {{
    const sp = o2Split.value;
    const rows = data.o2.summary.filter(r => r.split === sp);
    const horizons = [...new Set(rows.map(r => r.h_min))].sort((a, b) => a - b);
    const W = 520, H = 230, padL = 44, padR = 16, padT = 20, padB = 38;
    const iw = W - padL - padR, ih = H - padT - padB;
    const maxV = Math.max(1, ...rows.map(r => r.MAE_mean)) * 1.15;
    const groupW = iw / Math.max(1, horizons.length);
    const bw = groupW * 0.3;
    let svg = `<svg viewBox="0 0 ${{W}} ${{H}}">`;
    for (let g = 0; g <= 4; g++) {{
      const v = maxV * g / 4, y = padT + ih - (v / maxV) * ih;
      svg += `<line x1="${{padL}}" y1="${{y}}" x2="${{W - padR}}" y2="${{y}}" stroke="var(--border)" stroke-dasharray="3 3"/>`;
      svg += `<text x="${{padL - 6}}" y="${{y + 4}}" text-anchor="end" font-size="10" fill="var(--muted)">${{v.toFixed(1)}}</text>`;
    }}
    horizons.forEach((h, i) => {{
      const cx = padL + i * groupW + groupW / 2;
      const lstm = rows.find(r => r.h_min === h && r.model === "lstm");
      const pers = rows.find(r => r.h_min === h && r.model === "persistence");
      if (lstm) {{
        const bh = (lstm.MAE_mean / maxV) * ih, y = padT + ih - bh;
        svg += `<rect x="${{cx - bw - 2}}" y="${{y}}" width="${{bw}}" height="${{bh}}" rx="3" fill="var(--accent)"><title>LSTM h=${{h}}: ${{lstm.MAE_mean.toFixed(2)}}</title></rect>`;
        svg += `<text x="${{cx - bw / 2 - 2}}" y="${{y - 4}}" text-anchor="middle" font-size="9" fill="var(--text)">${{lstm.MAE_mean.toFixed(1)}}</text>`;
      }}
      if (pers) {{
        const bh = (pers.MAE_mean / maxV) * ih, y = padT + ih - bh;
        svg += `<rect x="${{cx + 2}}" y="${{y}}" width="${{bw}}" height="${{bh}}" rx="3" fill="var(--reactive)"><title>Persistence h=${{h}}: ${{pers.MAE_mean.toFixed(2)}}</title></rect>`;
        svg += `<text x="${{cx + bw / 2 + 2}}" y="${{y - 4}}" text-anchor="middle" font-size="9" fill="var(--text)">${{pers.MAE_mean.toFixed(1)}}</text>`;
      }}
      svg += `<text x="${{cx}}" y="${{padT + ih + 18}}" text-anchor="middle" font-size="10" fill="var(--muted)">h=${{h}}m</text>`;
    }});
    svg += `</svg>`;
    document.getElementById("o2Chart").innerHTML = svg;
  }}
  o2Split.addEventListener("change", renderO2Chart);
  renderO2Chart();

  document.getElementById("dmBody").innerHTML = data.o2.dm_tests.map(r =>
    `<tr><td class="num">${{r.h_min}}</td><td>${{esc(r.comparison)}}</td><td class="num">${{r.n}}</td><td class="num">${{r.DM.toFixed(2)}}</td><td class="num"><code>${{esc(r.p_value)}}</code></td></tr>`
  ).join("");
  document.getElementById("o2Body").innerHTML = data.o2.summary.map(r =>
    `<tr><td>${{esc(r.split)}}</td><td class="num">${{r.h_min}}</td><td><strong>${{esc(r.model)}}</strong></td><td class="num">${{r.seeds}}</td><td class="num">${{r.MAE_mean.toFixed(2)}} ± ${{r.MAE_std.toFixed(3)}}</td><td class="num">${{r.MASE_mean.toFixed(3)}}</td><td class="num">${{r.sMAPE_mean.toFixed(2)}}</td><td class="num">${{r.ramp_shortfall_mean.toFixed(2)}}</td><td class="num">${{r.over_mean.toFixed(2)}}</td></tr>`
  ).join("");

  // O4 / O5 tab
  document.getElementById("o4ViolChart").innerHTML = barChartSVG(
    data.o4_summary.map(r => ({{ label: r.run, value: r.violation_pct, color: colorForRun(r.run) }})),
    {{ unit: "%", yLabel: "Violations (%)" }}
  );
  document.getElementById("o4CostChart").innerHTML = barChartSVG(
    data.o4_summary.map(r => ({{ label: r.run, value: r.pod_minutes, color: colorForRun(r.run) }})),
    {{ unit: " pod-min", yLabel: "Pod-Minutes" }}
  );

  const tlSel = document.getElementById("timelineSelect");
  Object.keys(data.timelines).sort().forEach(k => {{
    const opt = document.createElement("option");
    opt.value = k;
    opt.textContent = k;
    tlSel.appendChild(opt);
  }});

  function renderTimeline() {{
    const tl = data.timelines[tlSel.value];
    if (!tl || !tl.minutes.length) return;
    const m = tl.minutes;
    const W = 940, H = 260, padL = 48, padR = 46, padT = 18, padB = 34;
    const iw = W - padL - padR, ih = H - padT - padB;
    const maxV = Math.max(10, ...m.map(x => x.violations)) * 1.1;
    const maxP = Math.max(4, ...m.map(x => Math.max(x.ready_pods, x.load / 40))) * 1.1;
    const px = i => padL + (i / Math.max(1, m.length - 1)) * iw;
    const pyV = v => padT + ih - (v / maxV) * ih;
    const pyP = p => padT + ih - (p / maxP) * ih;
    const pathV = m.map((x, i) => `${{i ? "L" : "M"}}${{px(i).toFixed(1)}},${{pyV(x.violations).toFixed(1)}}`).join(" ");
    const pathP = m.map((x, i) => `${{i ? "L" : "M"}}${{px(i).toFixed(1)}},${{pyP(x.ready_pods).toFixed(1)}}`).join(" ");
    const pathL = m.map((x, i) => `${{i ? "L" : "M"}}${{px(i).toFixed(1)}},${{pyP(x.load / 40).toFixed(1)}}`).join(" ");
    let svg = `<svg viewBox="0 0 ${{W}} ${{H}}">`;
    for (let g = 0; g <= 4; g++) {{
      const y = padT + ih * (1 - g / 4);
      svg += `<line x1="${{padL}}" y1="${{y}}" x2="${{W - padR}}" y2="${{y}}" stroke="var(--border)" stroke-dasharray="3 3"/>`;
      svg += `<text x="${{padL - 6}}" y="${{y + 4}}" text-anchor="end" font-size="10" fill="#dc2626">${{(maxV * g / 4).toFixed(0)}}</text>`;
      svg += `<text x="${{W - padR + 6}}" y="${{y + 4}}" text-anchor="start" font-size="10" fill="var(--accent)">${{(maxP * g / 4).toFixed(1)}}</text>`;
    }}
    svg += `<path d="${{pathL}}" fill="none" stroke="#9ca3af" stroke-width="1.3" stroke-dasharray="4 3"/>`;
    svg += `<path d="${{pathP}}" fill="none" stroke="var(--accent)" stroke-width="2"/>`;
    svg += `<path d="${{pathV}}" fill="none" stroke="#dc2626" stroke-width="1.8"/>`;
    const step = Math.max(1, Math.floor(m.length / 8));
    for (let i = 0; i < m.length; i += step) {{
      svg += `<text x="${{px(i)}}" y="${{H - 10}}" text-anchor="middle" font-size="10" fill="var(--muted)">m${{i}}</text>`;
    }}
    svg += `</svg>`;
    document.getElementById("timelineChart").innerHTML = svg;
  }}
  tlSel.addEventListener("change", renderTimeline);
  renderTimeline();

  const allRuns = [
    ...data.o4_summary.map(r => ({{ ...r, suite: "O4" }})),
    ...data.o5_summary.map(r => ({{ ...r, suite: "O5" }})),
  ];
  document.getElementById("o45Body").innerHTML = allRuns.map(r =>
    `<tr><td>${{r.suite}}</td><td><strong>${{esc(r.run)}}</strong></td><td class="num">${{r.sent}}</td><td class="num">${{r.violation_pct.toFixed(2)}}%</td><td class="num">${{r.p95_ms.toFixed(0)}}</td><td class="num">${{r.pod_minutes.toFixed(1)}}</td><td class="num">${{r.max_pods}}</td><td class="num">${{r.scale_ups}} / ${{r.scale_downs}}</td><td class="num">${{r.g1_pct.toFixed(1)}}%</td><td><code>${{esc(r.worst_minute)}}</code></td></tr>`
  ).join("");

  // Checks tab
  document.getElementById("checksBody").innerHTML = data.checks.map(c =>
    `<tr><td><span class="badge ${{c.status}}">${{c.status}}</span></td><td>${{esc(c.category)}}</td><td><strong>${{esc(c.name)}}</strong></td><td>${{esc(c.detail)}}</td></tr>`
  ).join("");
}})();
</script>
</body>
</html>
"""


def print_summary(data: dict[str, Any]) -> None:
    print(f"CLOUD-03 Evaluation Summary ({data['generated_at_utc']})")
    print("=" * 68)
    print(f"O1 datasets loaded: {len(data['o1'])}")
    for d in data["o1"]:
        if d.get("total"):
            t = d["total"]
            print(f"  - {d['file']:30s} n={t['n']:2d}  median={t['median']:6.2f}s  p95={t['p95']:6.2f}s")
    print(f"O2 summary rows: {len(data['o2']['summary'])}, DM tests: {len(data['o2']['dm_tests'])}")
    print(f"O4 runs: {len(data['o4_summary'])}, O5 runs: {len(data['o5_summary'])}, timelines: {len(data['timelines'])}")
    if data.get("insights"):
        print("\nKey Findings:")
        for item in data["insights"]:
            print(f"  - [{item['stage']}] {item['headline']}")
    print("\nIntegrity Checks:")
    for c in data["checks"]:
        print(f"  [{c['status']}] ({c['category']}) {c['name']} -- {c['detail']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate standalone CLOUD-03 evaluation report.")
    parser.add_argument("--root", type=pathlib.Path, default=REPO_ROOT, help="Repository root path")
    parser.add_argument("--output", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parent / "report.html")
    parser.add_argument("--summary", action="store_true", help="Print terminal summary only (do not write HTML)")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any integrity check fails")
    args = parser.parse_args(argv)

    data = collect_report_data(args.root.resolve())
    print_summary(data)

    if not args.summary:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(render_html(data), encoding="utf-8")
        print(f"\nWrote interactive HTML report: {args.output}")

    if args.strict and any(c["status"] != "PASS" for c in data["checks"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
