#!/usr/bin/env python3
"""
measure_pod_lag.py -- O1: measure Kubernetes pod-readiness latency, stage by stage.

WHAT THIS DOES
  1. Scales a deployment from 1 pod back up to N pods.
  2. Reads the exact timestamps Kubernetes already records for each pod
     (created, scheduled, image pulled, ready) -- no manual stopwatch needed.
  3. Waits until the pod's IP shows up in the Service's endpoint list
     (that's the "traffic can actually reach it" moment).
  4. Repeats this cycle many times and writes one row per pod to a CSV.
  5. A separate 'analyze' command turns that CSV into the lag-budget table.

USAGE
  python measure_pod_lag.py run --runs 20
  python measure_pod_lag.py analyze
"""
import argparse
import csv
import datetime
import json
import pathlib
import statistics
import subprocess
import time


def kubectl(*args):
    result = subprocess.run(["kubectl"] + list(args), capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)} failed:\n{result.stderr}")
    return result.stdout


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(ts):
    # Kubernetes timestamps look like 2026-08-01T12:00:01Z
    return datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=datetime.timezone.utc
    )


def list_pods(namespace, label_selector):
    out = kubectl("get", "pods", "-n", namespace, "-l", label_selector, "-o", "json")
    return json.loads(out)["items"]


def get_pod_json(namespace, pod_name):
    out = kubectl("get", "pod", pod_name, "-n", namespace, "-o", "json")
    return json.loads(out)


def condition_time(pod, cond_type):
    """Kubernetes already timestamps when each readiness condition became True."""
    for c in pod.get("status", {}).get("conditions", []):
        if c["type"] == cond_type and c.get("status") == "True":
            return c.get("lastTransitionTime")
    return None


def pull_times(namespace, pod_name):
    """The 'Pulling' / 'Pulled' events tell us when the image download started/ended."""
    out = kubectl(
        "get", "events", "-n", namespace,
        "--field-selector", f"involvedObject.name={pod_name}",
        "-o", "json",
    )
    pulling, pulled = None, None
    for e in json.loads(out)["items"]:
        ts = e.get("firstTimestamp") or e.get("eventTime")
        if e.get("reason") == "Pulling":
            pulling = ts
        elif e.get("reason") == "Pulled":
            pulled = ts
    return pulling, pulled


def wait_for_endpoint(namespace, service, pod_ip, timeout=120, poll=0.5):
    """Poll until this pod's IP appears in the Service's live endpoint list."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = json.loads(kubectl("get", "endpoints", service, "-n", namespace, "-o", "json"))
        for subset in data.get("subsets", []):
            for addr in subset.get("addresses", []):
                if addr.get("ip") == pod_ip:
                    return now_iso()
        time.sleep(poll)
    return None  # didn't show up in time -- worth investigating if this happens often


FIELDNAMES = [
    "pod_name", "scale_issued", "created", "scheduled",
    "pulling_start", "pulled_end", "initialized",
    "containers_ready", "ready", "endpoint_registered",
]


def run_one_cycle(namespace, deployment, service, label_selector, scale_to, writer):
    # Reset to 1 pod and let things settle before timing the next cycle.
    kubectl("scale", "deployment", deployment, "-n", namespace, "--replicas=1")
    kubectl("wait", "--for=condition=Available", f"deployment/{deployment}",
            "-n", namespace, "--timeout=120s")
    time.sleep(5)

    existing = {p["metadata"]["name"] for p in list_pods(namespace, label_selector)}

    t_scale_issued = now_iso()
    kubectl("scale", "deployment", deployment, "-n", namespace, f"--replicas={scale_to}")

    # Wait until the new pods exist and are all Ready.
    new_pod_names = set()
    deadline = time.time() + 180
    while time.time() < deadline:
        pods = list_pods(namespace, label_selector)
        new_pod_names = {p["metadata"]["name"] for p in pods} - existing
        if len(new_pod_names) >= (scale_to - 1):
            ready = [p for p in pods if p["metadata"]["name"] in new_pod_names
                     and condition_time(p, "Ready")]
            if len(ready) == len(new_pod_names):
                break
        time.sleep(1)

    for pod_name in sorted(new_pod_names):
        pod = get_pod_json(namespace, pod_name)
        pulling, pulled = pull_times(namespace, pod_name)
        pod_ip = pod["status"].get("podIP")
        endpoint_time = wait_for_endpoint(namespace, service, pod_ip) if pod_ip else None

        writer.writerow({
            "pod_name": pod_name,
            "scale_issued": t_scale_issued,
            "created": pod["metadata"]["creationTimestamp"],
            "scheduled": condition_time(pod, "PodScheduled"),
            "pulling_start": pulling,
            "pulled_end": pulled,
            "initialized": condition_time(pod, "Initialized"),
            "containers_ready": condition_time(pod, "ContainersReady"),
            "ready": condition_time(pod, "Ready"),
            "endpoint_registered": endpoint_time,
        })
    print(f"  measured {len(new_pod_names)} pods this cycle")


def cmd_run(args):
    label_selector = f"app={args.deployment}"
    path = pathlib.Path(args.csv)
    write_header = not path.exists()
    with open(path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        if write_header:
            writer.writeheader()
        for i in range(1, args.runs + 1):
            print(f"Run {i}/{args.runs} ...")
            run_one_cycle(args.namespace, args.deployment, args.service,
                          label_selector, args.scale_to, writer)
            f.flush()
            time.sleep(10)  # cool-down so runs don't overlap
    print(f"\nDone. {args.runs} runs written to {path}")
    print("Now run:  python measure_pod_lag.py analyze")


def stage_seconds(row, a, b):
    if not row.get(a) or not row.get(b):
        return None
    return (parse_ts(row[b]) - parse_ts(row[a])).total_seconds()


def cmd_analyze(args):
    stages = [
        ("scale_issued", "created", "1. Scale command -> pod object created"),
        ("created", "scheduled", "2. Created -> scheduled to a node"),
        ("pulling_start", "pulled_end", "3. Image pull"),
        ("scheduled", "initialized", "4. Scheduled -> initialized"),
        ("initialized", "containers_ready", "5. Initialized -> containers ready"),
        ("containers_ready", "ready", "6. Containers ready -> pod ready"),
        ("ready", "endpoint_registered", "7. Pod ready -> traffic routed"),
        ("scale_issued", "endpoint_registered", "TOTAL  (scale command -> serving traffic)"),
    ]
    with open(args.csv) as f:
        rows = list(csv.DictReader(f))

    print(f"{len(rows)} pod measurements loaded from {args.csv}\n")
    print(f"{'Stage':48s} {'median':>8s} {'min':>8s} {'max':>8s} {'n':>4s}")
    print("-" * 82)
    for a, b, label in stages:
        vals = [v for v in (stage_seconds(r, a, b) for r in rows) if v is not None]
        if not vals:
            print(f"{label:48s}  (no data for this stage yet)")
            continue
        med = statistics.median(vals)
        marker = " <-- forecast horizon" if label.startswith("TOTAL") else ""
        print(f"{label:48s} {med:8.2f} {min(vals):8.2f} {max(vals):8.2f} {len(vals):4d}{marker}")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                      formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="scale up/down repeatedly and record timings")
    r.add_argument("--namespace", default="default")
    r.add_argument("--deployment", default="lag-test")
    r.add_argument("--service", default="lag-test-svc")
    r.add_argument("--scale-to", type=int, default=5, help="replicas to scale up to each cycle")
    r.add_argument("--runs", type=int, default=20)
    r.add_argument("--csv", default="lag_results.csv")
    r.set_defaults(func=cmd_run)

    a = sub.add_parser("analyze", help="turn the CSV into the lag-budget table")
    a.add_argument("--csv", default="lag_results.csv")
    a.set_defaults(func=cmd_analyze)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()