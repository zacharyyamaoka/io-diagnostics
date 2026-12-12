"""RobotDx's headline acceptance test: a live device looks like it does in a Foxglove viewer.

    env -u VIRTUAL_ENV /usr/bin/python3 -m pytest -q /home/bam/bam_ws/src/core/io-monitor/tests/test_acceptance_foxglove_latency.py

Zach, 2026-12-11: "it takes a really long time for the stream to basically show up ... when I go on the RealSense 405 depth
camera, the performance is also terrible. I'm expecting the performance here to basically be like looking inside of a Foxglove
viewer"; "we're expecting it to be able to show the state and achieve Foxglove level latency."

Against the REAL running app (``io_diagnostics/cli.py serve`` of this checkout, the shipped plugins.d, on a free port) and the
REAL plugged-in hardware, in headless Chrome (bench/streams_driver.js; never a visible window). Read-only: a camera streams on
a viewer's ask, a board's state is read; nothing is commanded. A device that is not plugged in is SKIPPED, never passed.

The thresholds are Zach's, fixed (2026-12-11). Never loosen one to make this pass; a line that cannot be met fails with the
measured number and the bottleneck in its message:

1. first picture / first state value after clicking the device's row: <= 500 ms;
2. camera frames (D405 colour AND depth, every other camera present): capture-to-paint latency p95 <= 100 ms, painted fps >=
   90 % of the sensor's;
3. device state (CAN board / servo telemetry): visible and updating at >= 10 Hz, capture-to-paint p95 <= 100 ms.

Latency needs the app's own paint log (``window.IOLatencyLog``: the sensor's stamp beside the paint time, both host clock);
an app without it measures nothing, and nothing measured FAILS. Painted fps and first paint are measured independently of the
app (the driver hashes the pictures on screen every animation frame).
"""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "bench" / "streams_driver.js"
NODE = "/usr/bin/node" if Path("/usr/bin/node").exists() else "node"
PLAYWRIGHT = Path(os.environ.get("IO_DIAG_PLAYWRIGHT", "/home/bam/aruco-studio/web/node_modules/playwright"))

FIRST_MS = 500.0
LATENCY_P95_MS = 100.0
FPS_FRACTION = 0.90
STATE_HZ = 10.0
WINDOW_S = 10.0

# The cameras RobotDx streams, by USB id: (what it is, its sensor's frame rate at the profile the driver opens).
# WHY nominal rates: each opens at its default profile, 30 frames a second (D405 848x480@30, both UVC cameras 1080p30).
CAMERAS = {("8086", "0b5b"): ("Intel RealSense D405", 30.0), ("3564", "fef4"): ("OBSBOT Tiny 4K", 30.0),
           ("328f", "00c0"): ("EMEET PIXY", 30.0)}
CAMERA_STREAMS = {("8086", "0b5b"): ("color", "depth")}  # the rest: one colour stream, "image"
CAN_ADAPTERS = {("1209", "2323"), ("0483", "5740")}  # fdcanusb


def plugged() -> list[tuple[tuple[str, str], str]]:
    """(vid, pid), bus port ("6-2") of every USB device plugged in now, from sysfs."""

    found = []
    for folder in Path("/sys/bus/usb/devices").glob("*"):
        try:
            ids = ((folder / "idVendor").read_text().strip(), (folder / "idProduct").read_text().strip())
        except OSError:
            continue
        if ":" not in folder.name:
            found.append((ids, folder.name))
    return found


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(0.95 * len(ordered) + 0.999999) - 1)]


@pytest.fixture(scope="module")
def host():
    if not PLAYWRIGHT.exists():
        pytest.fail(f"no Playwright at {PLAYWRIGHT}: the browser half cannot run (IO_DIAG_PLAYWRIGHT names another)")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    process = subprocess.Popen([sys.executable, str(ROOT / "io_diagnostics" / "cli.py"), "serve", "--port", str(port)], cwd=ROOT,
                               env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"{base}/api/v1/health", timeout=2) as response:
                    if json.load(response).get("ok"):
                        break
            except OSError:
                time.sleep(0.3)
        else:
            pytest.fail("the host did not answer /api/v1/health in 60 s")
        yield base
    finally:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)


def tree_paths(base: str) -> list[str]:
    with urllib.request.urlopen(f"{base}/api/v1/state", timeout=10) as response:
        tree = json.load(response)["tree"]
    paths: list[str] = []

    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
        elif isinstance(node, dict):
            if node.get("path"):
                paths.append(node["path"])
            walk(node.get("children") or [])

    walk(tree)
    return paths


def row_of(base: str, port: str, seconds: float = 40.0) -> str | None:
    """The tree path of the USB device on bus port ``port`` (".../usb-6-2"), once the host lists it."""

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = [path for path in tree_paths(base) if path.endswith(f"/usb-{port}")]
        if found:
            return found[0]
        time.sleep(1)
    return None


def drive(base: str, path: str, kind: str) -> dict:
    # WHY the watch's grace first: a page that looked at this device in an earlier test keeps its watch ~10 s, and a cold
    # first picture is the one a person waits for
    time.sleep(12)
    options = {"base": base, "path": path, "kind": kind, "seconds": WINDOW_S, "timeoutS": 30}
    done = subprocess.run([NODE, str(DRIVER), json.dumps(options)], capture_output=True, text=True, timeout=180,
                          env={**os.environ, "IO_DIAG_PLAYWRIGHT": str(PLAYWRIGHT)})
    lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
    assert lines, f"the browser driver printed nothing: {done.stderr[-800:]}"
    result = json.loads(lines[-1])
    assert "error" not in result, result["error"]
    print(json.dumps(result))
    return result


@pytest.mark.parametrize("ids", list(CAMERAS), ids=[CAMERAS[ids][0].replace(" ", "_") for ids in CAMERAS])
def test_a_camera_streams_like_foxglove(host, ids):
    ports = [port for found, port in plugged() if found == ids]
    if not ports:
        pytest.skip(f"{CAMERAS[ids][0]} ({ids[0]}:{ids[1]}) is not plugged in")
    name, sensor_fps = CAMERAS[ids]
    path = row_of(host, ports[0])
    assert path, f"{name} on USB {ports[0]} is plugged but the app lists no row for it"
    result = drive(host, path, "camera")
    failures = []
    for stream in CAMERA_STREAMS.get(ids, ("image",)):
        painted = result["streams"].get(stream)
        if painted is None:
            failures.append(f"{stream}: no picture panel painted anything")
            continue
        first = painted["first_paint_ms"]
        if first is None or first > FIRST_MS:
            failures.append(f"{stream}: first picture {first} ms after the click (<= {FIRST_MS:g} ms)")
        if painted["painted_fps"] < FPS_FRACTION * sensor_fps:
            failures.append(f"{stream}: {painted['painted_fps']} fps painted (>= {FPS_FRACTION * sensor_fps:g}, 90 % of {sensor_fps:g})")
        samples = (result["latency"].get(stream) or {}).get("samples") or []
        if not samples:
            failures.append(f"{stream}: no capture-to-paint latency measured (the page keeps no IOLatencyLog entry for it)")
        elif p95(samples) > LATENCY_P95_MS:
            failures.append(f"{stream}: capture-to-paint p95 {p95(samples):.1f} ms over {len(samples)} frames (<= {LATENCY_P95_MS:g} ms)")
    assert not failures, f"{name} ({path}): " + "; ".join(failures)


def test_a_can_boards_state_updates_like_foxglove(host):
    adapters = [port for ids, port in plugged() if ids in CAN_ADAPTERS]
    if not adapters:
        pytest.skip("no fdcanusb is plugged in")
    boards: list[str] = []
    deadline = time.monotonic() + 40
    while not boards and time.monotonic() < deadline:
        boards = [path for path in tree_paths(host) for port in adapters
                  if re.search(rf"/usb-{re.escape(port)}/can\d+$", path)]
        if not boards:
            time.sleep(1)
    if not boards:
        pytest.fail(f"an fdcanusb is plugged ({', '.join(adapters)}) but the app lists no CAN board row under it: no state is visible")
    path = sorted(boards)[0]
    result = drive(host, path, "state")
    samples = (result["latency"].get("state") or {}).get("samples") or []
    first = (result["latency"].get("state") or {}).get("first_ms")
    failures = []
    if first is None or first > FIRST_MS:
        failures.append(f"first state value painted {first} ms after the click (<= {FIRST_MS:g} ms)")
    if len(samples) / WINDOW_S < STATE_HZ:
        failures.append(f"{len(samples) / WINDOW_S:.1f} state updates painted per second (>= {STATE_HZ:g}; "
                        f"the State panel changed {result['state_mutations_per_s']} times a second)")
    if not samples:
        failures.append("no capture-to-paint latency measured (the page keeps no IOLatencyLog entry for its state)")
    elif p95(samples) > LATENCY_P95_MS:
        failures.append(f"capture-to-paint p95 {p95(samples):.1f} ms over {len(samples)} updates (<= {LATENCY_P95_MS:g} ms)")
    assert not failures, f"{path}: " + "; ".join(failures)
