#!/usr/bin/env python3
"""Live streams straight from each running device deployment's Foxglove WebSocket (its data recorder, like_keras A82/A87),
in headless Chrome, with no RobotDx and no Python relay between the deployment and the page: first picture, capture-to-paint
latency, painted fps per camera stream, a CAN board's state rate and latency, and the CPU the deployment spends, as one JSON.

    /usr/bin/python3 /home/bam/bam_ws/src/core/io-monitor/tools/bench_foxglove_ws.py --label dora --runs 3

Read-only: it subscribes to channels, nothing is published or commanded. The thresholds are the acceptance test's
(tests/test_acceptance_foxglove_latency.py: first picture <= 500 ms, p95 <= 100 ms, >= 90 % of the sensor's fps; state
>= 10 Hz, p95 <= 100 ms); the browser half is bench/foxglove_ws_driver.js. Which backend a deployment runs (inproc or dora)
is read from `lk ls`, never assumed. The JSON goes to bench/streams/<date>-<sha>-foxglove-<label>.json.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / "tests"))
from test_acceptance_foxglove_latency import (  # noqa: E402
    CAMERA_STREAMS,
    CAMERAS,
    CAN_ADAPTERS,
    FIRST_MS,
    FPS_FRACTION,
    LATENCY_P95_MS,
    STATE_HZ,
    WINDOW_S,
    p95,
    plugged,
)

LK = os.environ.get("LK", "/home/bam/robot_drivers/.venv/bin/lk")
DRIVER = HERE / "bench" / "foxglove_ws_driver.js"
NODE = "/usr/bin/node" if Path("/usr/bin/node").exists() else "node"
TICK = os.sysconf("SC_CLK_TCK")


def running() -> dict[str, dict]:
    """Every running like_keras deployment by name: {pid, address}."""
    done = subprocess.run([LK, "status", "--json"], capture_output=True, text=True, timeout=60, check=False)
    rows = json.loads(done.stdout.splitlines()[-1])
    return {row["name"]: row for row in rows if row.get("state") == "running"}


def listing(address: str) -> tuple[str, str | None]:
    """(backend, Foxglove ws) of a running deployment, from `lk ls ADDRESS`."""
    text = subprocess.run([LK, "ls", address], capture_output=True, text=True, timeout=30, check=False).stdout
    backend = re.search(r"backend (\w+)", text)
    ws = re.search(r"recorder .*?(ws://[0-9.:]+)", text)
    return (backend.group(1) if backend else "?"), (ws.group(1) if ws else None)


def descendants(pid: int) -> set[int]:
    children: dict[int, list[int]] = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                parent = int(Path(f"/proc/{name}/stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                continue
            children.setdefault(parent, []).append(int(name))
    found, todo = set(), [pid]
    while todo:
        current = todo.pop()
        if current not in found:
            found.add(current)
            todo += children.get(current, [])
    return found


def cpu_s(pids: set[int]) -> float:
    ticks = 0
    for pid in pids:
        try:
            fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        ticks += int(fields[11]) + int(fields[12])
    return ticks / TICK


def devices() -> list[dict]:
    """What is plugged and which deployment name and channels measure it."""
    found = []
    for ids, port in plugged():
        if ids in CAMERAS:
            name, fps = CAMERAS[ids]
            streams = CAMERA_STREAMS.get(ids, ("image",))
            found.append({"what": name, "ids": ids, "port": port, "kind": "camera", "fps": fps, "streams": streams})
        elif ids in CAN_ADAPTERS:
            found.append({"what": "CAN board", "ids": ids, "port": port, "kind": "state", "streams": ("state",)})
    return found


def topics_for(device: dict, channels: dict[str, str]) -> dict[str, str]:
    """stream -> channel: a camera's own JPEG when it sends one (the OBSBOT's MJPEG), else its raw picture; the D405's colour
    and depth; a CAN adapter's lowest board's state."""
    if device["kind"] == "state":
        boards = sorted((t for t in channels if re.search(r"\.can\d+\.current_state$", t)),
                        key=lambda t: int(re.search(r"\.can(\d+)\.", t).group(1)))
        return {"state": boards[0]} if boards else {}
    def shown(topic: str) -> str:  # like_keras A92: the lazy JPEG sibling of a raw picture, when the recorder has one
        return f"{topic}/compressed" if f"{topic}/compressed" in channels else topic

    if device["streams"] == ("color", "depth"):
        return {"color": shown(next(t for t in channels if t.endswith(".current_state"))),
                "depth": shown(next(t for t in channels if t.endswith(".depth")))}
    own = [t for t in channels if t.endswith(".compressed")]  # the camera's own JPEG (the OBSBOT's MJPEG), sent as is
    return {"image": own[0] if own else shown(next(t for t in channels if t.endswith(".current_state")))}


def channels_of(ws: str) -> dict[str, str]:
    """{topic: schema name} the server advertises (the browser driver's list mode)."""
    done = subprocess.run([NODE, str(DRIVER), json.dumps({"ws": ws, "topics": {}, "list": True})], capture_output=True,
                          text=True, timeout=60, check=False)
    lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
    return json.loads(lines[-1]).get("channels", {}) if lines else {}


def measure(device: dict, deployment: dict, run: int, label: str) -> dict:
    backend, ws = listing(deployment["address"])
    row = {"what": device["what"], "name": deployment["name"], "backend": backend, "ws": ws, "run": run, "label": label}
    if ws is None:
        return {**row, "error": "the deployment advertises no Foxglove recorder (start it with --record foxglove)"}
    topics = topics_for(device, channels_of(ws))
    row["topics"] = topics
    time.sleep(3)  # WHY: the previous run's client unsubscribes; a fresh viewer opening the device is what is timed
    pids = descendants(deployment["pid"])
    before, load = cpu_s(pids), os.getloadavg()[0]
    options = {"ws": ws, "topics": topics, "seconds": WINDOW_S, "timeoutS": 15,
               "monotonic_offset_ms": (time.time() - time.monotonic()) * 1000}
    done = subprocess.run([NODE, str(DRIVER), json.dumps(options)], capture_output=True, text=True, timeout=120, check=False)
    span = WINDOW_S + 2.0
    lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
    result = json.loads(lines[-1]) if lines else {"error": done.stderr[-600:]}
    row["cpu_percent"] = round(100 * (cpu_s(descendants(deployment["pid"])) - before) / span, 1)
    row["load_average"] = round(load, 1)
    row["processes"] = len(pids)
    if "error" in result:
        return {**row, "error": result["error"]}
    row["streams"] = {}
    for stream, got in result["streams"].items():
        samples = got.pop("samples")
        got["p50_ms"] = round(sorted(samples)[len(samples) // 2], 1) if samples else None
        got["p95_ms"] = round(p95(samples), 1) if samples else None
        got["frames"] = len(samples)
        rate_ok = got["painted_fps"] >= (STATE_HZ if device["kind"] == "state" else FPS_FRACTION * device["fps"])
        got["pass"] = bool(got["first_paint_ms"] is not None and got["first_paint_ms"] <= FIRST_MS and rate_ok
                           and got["p95_ms"] is not None and got["p95_ms"] <= LATENCY_P95_MS)
        row["streams"][stream] = got
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--label", required=True, help="what is being measured (inproc, dora)")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--only", default="", help="measure only devices whose name contains this (D405, OBSBOT...)")
    parser.add_argument("--out", help="the JSON file (default bench/streams/<date>-<sha>-foxglove-<label>.json)")
    arguments = parser.parse_args()
    live = running()
    notes = {"load_average_start": os.getloadavg()}
    rows = []
    for run in range(1, arguments.runs + 1):
        for device in [d for d in devices() if arguments.only.lower() in d["what"].lower()]:
            key = next((name for name in live if device["ids"][0] in name.lower() and device["ids"][1] in name.lower()), None)
            if key is None:
                rows.append({"what": device["what"], "run": run, "error": "no running deployment for it"})
                continue
            row = measure(device, live[key], run, arguments.label)
            rows.append(row)
            print(json.dumps(row), flush=True)
    sha = subprocess.run(["git", "-C", str(HERE), "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                         check=False).stdout.strip()
    out = Path(arguments.out or HERE / "bench" / "streams" /
               f"{datetime.date.today()}-{sha}-foxglove-{arguments.label}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"label": arguments.label, "at": time.time(), "rows": rows}, indent=1))
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
