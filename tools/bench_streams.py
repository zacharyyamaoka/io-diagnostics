#!/usr/bin/env python3
"""Live-stream benchmark on the REAL plugged-in cameras: first picture after the click, capture-to-paint latency, painted fps,
and the CPU it costs, per camera, as one JSON file. The ruler is tests/test_acceptance_foxglove_latency.py's (the same browser
driver, bench/streams_driver.js); this adds CPU and keeps the numbers.

    /usr/bin/python3 /home/bam/bam_ws/src/core/io-monitor/tools/bench_streams.py --label after

``--checkout DIR`` benchmarks another tree with the same ruler (origin/main's, for a before); ``--base URL`` uses a host that is
already running instead of starting one. The JSON goes to bench/streams/<date>-<sha>-<label>.json. Read-only on the hardware:
a camera streams only while its page looks (its viewer window), nothing is commanded.

CPU: the host's process group (the host and every watch it started) and each camera's like_keras deployment (``lk status``),
in percent of one core, over the measuring window.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "tests"))
from test_acceptance_foxglove_latency import CAMERA_STREAMS, CAMERAS, p95, plugged  # noqa: E402

LK = "/home/bam/robot_drivers/.venv/bin/lk"
TICK = os.sysconf("SC_CLK_TCK")


def cpu_s(pids: set[int], group: int | None) -> float:
    ticks = 0
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            fields = Path(f"/proc/{name}/stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        if int(name) in pids or (group is not None and int(fields[2]) == group):
            ticks += int(fields[11]) + int(fields[12])
    return ticks / TICK


def deployment_pids() -> dict[str, int]:
    try:
        rows = json.loads(subprocess.run([LK, "status", "--json"], capture_output=True, text=True, timeout=30).stdout.splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return {}
    return {row["device"]: row["pid"] for row in rows if row.get("state") == "running" and row.get("pid")}


def tree_path(base: str, port: str) -> str | None:
    with urllib.request.urlopen(f"{base}/api/v1/state", timeout=10) as response:
        tree = json.load(response)["tree"]
    stack = list(tree) if isinstance(tree, list) else [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if str(node.get("path", "")).endswith(f"/usb-{port}"):
                return node["path"]
            stack.extend(node.get("children") or [])
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", default="run")
    parser.add_argument("--checkout", type=Path, default=HERE)
    parser.add_argument("--base", help="a running host's URL (default: start one from --checkout on a free port)")
    parser.add_argument("--seconds", type=float, default=10.0)
    args = parser.parse_args()
    process, base = None, args.base
    if base is None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
        process = subprocess.Popen([sys.executable, str(args.checkout / "io_diagnostics" / "cli.py"), "serve", "--port", str(port)],
                                   cwd=args.checkout, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        base = f"http://127.0.0.1:{port}"
        for _ in range(200):
            try:
                urllib.request.urlopen(f"{base}/api/v1/health", timeout=2).close()
                break
            except OSError:
                time.sleep(0.3)
        time.sleep(15)  # the first diagnose pass lists every device
    results = []
    try:
        for ids, port in plugged():
            if ids not in CAMERAS:
                continue
            name, sensor_fps = CAMERAS[ids]
            path = tree_path(base, port)
            if path is None:
                results.append({"camera": name, "error": "no row"})
                continue
            time.sleep(12)  # the last look's watch ends: a cold first picture
            deployments = {pid for key, pid in deployment_pids().items() if key.startswith(f"usb:{ids[0]}:{ids[1]}")}
            box: dict = {}
            driver = threading.Thread(target=lambda: box.update(json.loads(subprocess.run(
                ["node", str(HERE / "bench" / "streams_driver.js"),
                 json.dumps({"base": base, "path": path, "kind": "camera", "seconds": args.seconds, "timeoutS": 30})],
                capture_output=True, text=True, timeout=180).stdout.splitlines()[-1])))
            driver.start()
            time.sleep(5)  # past the first picture: CPU of the steady stream
            group = process.pid if process else None
            before, began = cpu_s(deployments, group), time.monotonic()
            time.sleep(min(args.seconds, 8.0))
            cpu = round(100 * (cpu_s(deployments, group) - before) / (time.monotonic() - began), 1)
            driver.join()
            streams = {}
            for stream in CAMERA_STREAMS.get(ids, ("image",)):
                painted = box.get("streams", {}).get(stream) or {}
                samples = (box.get("latency", {}).get(stream) or {}).get("samples") or []
                ordered = sorted(samples)
                streams[stream] = {"first_paint_ms": painted.get("first_paint_ms"), "painted_fps": painted.get("painted_fps"),
                                   "sensor_fps": sensor_fps, "latency_p50_ms": ordered[len(ordered) // 2] if ordered else None,
                                   "latency_p95_ms": p95(samples) if samples else None, "frames_measured": len(samples)}
            results.append({"camera": name, "path": path, "streams": streams,
                            "cpu_pct_one_core": cpu, "cpu_counts": "host + its watches" + (" + the deployment" if deployments else ""),
                            "error": box.get("error")})
            print(json.dumps(results[-1]), flush=True)
    finally:
        if process is not None:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(10)
    sha = subprocess.run(["git", "-C", str(args.checkout), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    load = os.getloadavg()
    out = HERE / "bench" / "streams" / f"{datetime.date.today()}-{sha}-{args.label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"label": args.label, "checkout": str(args.checkout), "sha": sha, "load_average": load,
                               "cpu_count": os.cpu_count(), "cameras": results}, indent=2) + "\n")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
