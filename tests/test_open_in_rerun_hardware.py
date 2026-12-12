"""Open in Rerun on the devices plugged in now: for each kind present, a press yields a recording of that device's streams, live.

    IO_DIAGNOSTICS_HARDWARE=1 uv run --project /home/bam/bam_ws/src/core/io-monitor --group dev pytest -q tests/test_open_in_rerun_hardware.py

Opt-in (IO_DIAGNOSTICS_HARDWARE=1): it attaches to the running like_keras deployments, asks an idle camera for snapshots (the camera
contract's query-only "identify") and turns a plug-in RealSense's stream on for the view and back off after it (driver_realsense
PEP 0005). It never writes to a CAN board: a bus's view only reads. Nothing is kept per rig: the kinds come from each running
deployment's own exposed ports (``lk ls``): a picture with depth, a picture, a CAN bus's boards.

What is asserted is on the Rerun side, from the view's own .rrd read back with ``rerun rrd print`` (an oracle outside RobotDx and
like_keras): the entity paths carry the device's streams with live data (rows that grow while it runs), and the blueprint has the
standard view's panels at those paths. The press itself is ``rerun_open.open_row`` with the real ``launcher.ensure`` and the real
view process; ``IO_DIAGNOSTICS_RERUN_OPEN=none`` opens no window.
"""

from __future__ import annotations

import collections
import json
import os
import re
import subprocess
import time
from pathlib import Path

import pytest

from io_diagnostics import launcher, rerun_open

pytestmark = pytest.mark.skipif(os.environ.get("IO_DIAGNOSTICS_HARDWARE") != "1",
                                reason="real devices: set IO_DIAGNOSTICS_HARDWARE=1")
RUN_S = 15.0
FIELDS = ("position_deg", "velocity_deg_s", "effort", "temperature", "voltage", "fault")


def running() -> list[dict]:
    done = subprocess.run([str(launcher.launcher_bin()), "status", "--json"], capture_output=True, text=True, timeout=30)
    rows = json.loads(done.stdout.strip().splitlines()[-1])
    return [row for row in rows if row.get("state") == "running" and str(row.get("device", "")).startswith("usb:")]


def kind_of(address: str) -> tuple[str, str | None]:
    """("rgbd" | "rgb" | "bus" | "", a board's part for a bus) from the deployment's exposed ports."""

    listing = subprocess.run([str(launcher.launcher_bin()), "ls", address], capture_output=True, text=True, timeout=30).stdout
    outs = dict(re.findall(r"^\s+(\S+)\s+out\s+(\S+)", listing, re.MULTILINE))
    boards = sorted({name.split("__")[0] for name, kind in outs.items() if kind == "control/ServoState" and "__" in name})
    if outs.get("depth") == "sensor/Image" and outs.get("current_state") == "sensor/Image":
        return "rgbd", None
    if outs.get("current_state") == "sensor/Image":
        return "rgb", None
    if boards:
        return "bus", boards[-1]
    return "", None


class Host:
    """The row a press names -> the device key (the real host's owner_device, for these rows)."""

    def __init__(self):
        self.rows: dict[str, str] = {}

    def owner_device(self, path):
        device = self.rows.get(path.rsplit("/can/", 1)[0])
        return {"device": device, "device_path": path, "device_id": "1", "attached": True} if device else None


def rrd_rows(rrd: Path) -> collections.Counter:
    printed = subprocess.run([str(rerun_open.rerun_bin()), "rrd", "print", str(rrd)], capture_output=True, text=True, timeout=120)
    rows = collections.Counter()
    for match in re.finditer(r"with (\d+) rows .*? - (/\S+) - data columns", printed.stdout + printed.stderr):
        rows[match.group(2)] += int(match.group(1))
    return rows


def rrd_views(rrd: Path) -> set[tuple[str, str]]:
    """(view class, origin) of every view the file's blueprints hold (Rerun's class ids: 2D, 3D, TimeSeries, TextLog, Graph)."""

    printed = subprocess.run([str(rerun_open.rerun_bin()), "rrd", "print", "-vvv", str(rrd)], capture_output=True, text=True,
                             timeout=300).stdout
    return set(re.findall(r"\[(2D|3D|TimeSeries|TextLog|Graph)\][^│┆]*┆[^│┆]*┆ \[([^\]]*)\]", printed))


@pytest.fixture(scope="module")
def recordings(tmp_path_factory):
    """One press per kind present (the first device of each), the views run RUN_S, then let go; {kind: (rrd, focus, device)}."""

    folder = tmp_path_factory.mktemp("rerun-views")
    os.environ[rerun_open.SAVE_ENV], os.environ[rerun_open.OPEN_ENV] = str(folder), "none"
    host, registry, pressed = Host(), rerun_open.Views(), {}
    try:
        for row in running():
            kind, board = kind_of(row["address"])
            if not kind or kind in pressed:
                continue
            path = f"host/{row['device']}"
            host.rows[path] = row["device"]
            answer, code = rerun_open.open_row(host, path + (f"/can/{board.removeprefix('can')}" if board else ""),
                                               ensure=launcher.ensure, registry=registry)
            assert code == 200 and answer.get("state") == "opened", answer
            pressed[kind] = (folder / f"{rerun_open.view_name(row['device'], answer['focus'])}.rrd", answer["focus"], row["device"])
        time.sleep(RUN_S)
    finally:
        registry.stop_all()
        os.environ.pop(rerun_open.SAVE_ENV, None)
        os.environ.pop(rerun_open.OPEN_ENV, None)
    return pressed


def of_part(path: str, part: str) -> bool:
    """The port at the end of a values path (``can15.current_state``, or an attach proxy's ``can15__current_state``) is the part's."""

    return part in path.rsplit("/", 1)[-1].replace("__", ".").split(".")


def need(recordings, kind):
    if kind not in recordings:
        pytest.skip(f"no running deployment of a {kind} device plugged in")
    return recordings[kind]


def test_an_rgbd_camera_shows_colour_and_depth_live(recordings):
    rrd, _, device = need(recordings, "rgbd")
    rows = rrd_rows(rrd)
    colour = sum(n for path, n in rows.items() if path.startswith("/images/") and path.endswith("current_state"))
    depth = sum(n for path, n in rows.items() if path.startswith("/images/") and path.endswith("depth"))
    assert colour >= 30 and depth >= 30, (device, rows)  # streaming: tens of new frames in RUN_S, not one snapshot
    views = rrd_views(rrd)
    assert any(kind == "2D" and origin.endswith("current_state") for kind, origin in views), views
    assert any(kind == "2D" and origin.endswith("depth") for kind, origin in views), views


def test_a_colour_camera_shows_its_picture_live(recordings):
    rrd, _, device = need(recordings, "rgb")
    rows = rrd_rows(rrd)
    colour = sum(n for path, n in rows.items() if path.startswith("/images/") and path.endswith("current_state"))
    assert colour >= 10, (device, rows)  # new pictures kept coming (one row per new frame)
    assert any(kind == "2D" and origin.endswith("current_state") for kind, origin in rrd_views(rrd))


def test_a_can_board_shows_its_telemetry_and_only_its_own(recordings):
    rrd, focus, device = need(recordings, "bus")
    rows = rrd_rows(rrd)
    for field in FIELDS:
        mine = sum(n for path, n in rows.items() if path.startswith(f"/values/{field}/") and of_part(path, focus))
        assert mine >= 100, (field, focus, sorted(path for path in rows if path.startswith("/values/")))
    others = [path for path in rows if path.startswith("/values/") and not of_part(path, focus)]
    assert not others, others
    plots = {origin for kind, origin in rrd_views(rrd) if kind == "TimeSeries"}
    assert {f"/values/{field}" for field in FIELDS} <= plots, plots
