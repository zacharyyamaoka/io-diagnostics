"""Two camera routes (lane camera-routes, 2026-12-10, hardware OFF):

1. **An OBSBOT on another computer, through its obsbot-net LAN door** (plugins.d/obsbot_door.toml). Zach (2026-12-07): moving the
   camera is "just change the host in the system description". Proved on a FAKE door: driver_obsbot's own gateway and camera node,
   unchanged, on the firmware twin, on loopback (tests/fixtures/plugins-obsbot-door/fake_door.py). The row, its checks and its
   Command tab ("Aim the picture") all go through the door; the declaration differs from the shipped one only in the address.
2. **Two RealSense cameras on one host**: each row's console opens exactly its own camera, by the RealSense serial the driver
   paired to that row (identity.serial_number; ``serial_from = "identity"``), never the USB serial (two twin D435s).

Nothing opens a device and nothing talks to the real box (192.168.1.67). Run behind the device-free sandbox:

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --project . pytest tests/test_camera_routes.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest
from test_host_support import FakeOs, standard_skeleton, usb_device

from io_diagnostics import ROOT
from io_diagnostics.host import Clock, Host
from io_diagnostics.plugins import PluginConfigError, load_plugin

DOOR_FIXTURE = ROOT / "tests" / "fixtures" / "plugins-obsbot-door"
PAIR_FIXTURE = ROOT / "tests" / "fixtures" / "plugins-two-realsense"
OBSBOT, REALSENSE = Path("/home/bam/driver_obsbot"), Path("/home/bam/driver_realsense")
THE_BOX = "192.168.1.67"
ROW = "host/obsbot-cell-3lf70284"
needs_obsbot = pytest.mark.skipif(not (OBSBOT / "pyproject.toml").exists() or shutil.which("uv") is None,
                                  reason="driver_obsbot's project (its gateway, node and firmware twin) or uv is not on this machine")
needs_realsense = pytest.mark.skipif(not (REALSENSE / "pyproject.toml").exists() or shutil.which("uv") is None,
                                     reason="driver_realsense's project (its firmware twin) or uv is not on this machine")


def load_file(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


door_plugin = load_file("obsbot_door_plugin", ROOT / "plugins" / "obsbot_door.py")


# ----- the declaration: where the camera is, is configuration ----------------------------------------------------------------
def test_the_shipped_door_declaration_names_the_box_and_nothing_else_differs_from_the_proved_one():
    shipped, notes = load_plugin(ROOT / "plugins.d" / "obsbot_door.toml")
    assert notes == [] and shipped.enabled is False  # NOT run against the box yet: the real check is parked (docs/remote-parts.md)
    assert shipped.env == {"OBSBOT_NET_TCP": f"{THE_BOX}:47911", "OBSBOT_DOOR_NAME": "cell-3lf70284"}
    assert [match.text() for match in shipped.matches] == ["host:*"] and shipped.period_s == door_plugin.PERIOD_S
    console = shipped.console
    assert (console.backend, console.panel, console.syntax, console.command[-1]) == ("real", "gimbal", "obsbot_agent", "--door")
    assert console.accepts("obsbot-cell-3lf70284") and not console.accepts("")  # the camera's row, never the Computer's
    fixture = tomllib.loads((DOOR_FIXTURE / "obsbot_door.toml").read_text())
    official = tomllib.loads((ROOT / "plugins.d" / "obsbot_door.toml").read_text())
    for key in ("command", "cwd", "matches", "timeout_s", "period_s", "console", "name"):
        assert fixture[key] == official[key], key
    assert fixture["env"]["OBSBOT_DOOR_NAME"] == official["env"]["OBSBOT_DOOR_NAME"]  # only the address differs


def test_serial_from_is_a_console_word_with_two_values(tmp_path):
    rs, _ = load_plugin(ROOT / "plugins.d" / "intel_rgbd.toml")
    obsbot, _ = load_plugin(ROOT / "plugins.d" / "obsbot_ptz_camera.toml")
    moteus, _ = load_plugin(ROOT / "tests" / "fixtures" / "plugins-component" / "moteus_twin.toml")  # the moteus console rides on the twin declaration (PEP 0016)
    assert (rs.console.serial_from, obsbot.console.serial_from, moteus.console.serial_from) == ("identity", "device", "device")
    base = 'name = "c"\ncommand = ["x"]\nmatches = ["usb:8086:*"]\n[console]\ncommand = ["y"]\nentities = ["."]\nbackend = "firmware_twin"\n'
    (tmp_path / "c.toml").write_text(base + 'serial_from = "usb"\n')
    with pytest.raises(PluginConfigError, match="serial_from"):
        load_plugin(tmp_path / "c.toml")


# ----- the door's row (pure) -------------------------------------------------------------------------------------------------
STATE = {"protocol": "obsbot-net/1", "wall": 100.0, "pan_deg": 12.0, "tilt_deg": -8.0, "zoom": 20, "pan_range_deg": [-130.0, 130.0],
         "tilt_range_deg": [-90.0, 90.0], "zoom_range": [0, 100], "moves_seq": 3, "device": "/dev/video0", "usb_port": "1-4",
         "hardware_id": "usb:3564:fef4@1-4", "last_move": {"op": "goto", "by": "zach@bam-GPU", "external": False}}
HEALTH = {"level": "ok", "message": "streaming 30 fps", "streaming": True, "fps": 29.8}


def test_the_door_row_hangs_under_this_computer_named_after_the_other(monkeypatch):
    monkeypatch.setenv("OBSBOT_NET_TCP", f"{THE_BOX}:47911")
    monkeypatch.setenv("OBSBOT_DOOR_NAME", "cell-3lf70284")
    records = door_plugin.records("", STATE, HEALTH, "", 1000.0, {"state": 999.5, "health": 999.0})
    entity, checks = records[0], {record["name"].split(": ", 1)[1]: record for record in records[1:]}
    assert (entity["path"], entity["via"], entity["name"]) == (ROW, "host", "OBSBOT Tiny 4K on cell-3lf70284")
    assert entity["hardware_id"] == f"obsbot-net:{THE_BOX}:47911"
    assert list(checks) == ["door", "health", "pan tilt zoom", "moves"] and all(check["level"] == "ok" for check in checks.values())
    assert checks["door"]["measurements"] == [{"key": "state_age", "value": 0.5, "unit": "s"}]
    assert {"key": "door", "value": f"{THE_BOX}:47911"} in checks["door"]["values"]
    assert [m["value"] for m in checks["pan tilt zoom"]["measurements"]] == [12.0, -8.0, 20]
    assert "3 moves" in checks["moves"]["message"] and "zach@bam-GPU" in checks["moves"]["message"]
    down = door_plugin.records("", None, None, "Connection refused", 1000.0, {})
    assert down[1]["level"] == "error" and down[1]["code"] == "DoorUnreachable" and len(down) == 2  # no made-up pose when it is down
    warn = door_plugin.records("", STATE, {"level": "warn", "code": "StreamHeld", "message": "held by obs"}, "", 1000.0, {"state": 999.0})
    assert [(r["level"], r.get("code")) for r in warn if r.get("name", "").endswith("health")] == [("warn", "StreamHeld")]


# ----- the RealSense selection, on the driver's own fake SDK ----------------------------------------------------------------
@needs_realsense
def test_the_real_console_selects_the_rows_own_camera_through_the_driver(tmp_path):
    """realsense_console.select_real -> driver_realsense.device.select_device (d4d98f4) over the driver's fake pyrealsense2 and
    fake sysfs with two D435s: each row gets its own camera, an unpaired row its port's, and a serial not attached is refused."""

    done = subprocess.run(["uv", "run", "--quiet", "--project", str(REALSENSE), "--group", "dev", "python",
                           str(PAIR_FIXTURE / "select_on_fake_sdk.py"), str(ROOT), str(tmp_path)], capture_output=True, text=True,
                          timeout=120, env={key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"})
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout.strip().splitlines()[-1])
    assert got["overhead by its RealSense serial"] == "042222070792" and got["side by its RealSense serial"] == "044322072026"
    assert got["unpaired row on 6-2 (by port)"] == "044322072026"
    assert got["a serial not attached"].startswith("refused: DeviceNotFoundError") and got["pipelines"] == 0


# ----- two D435s on one host, on twins ---------------------------------------------------------------------------------------
@pytest.fixture
def two_realsense(tmp_path):
    directory = tmp_path / "plugins.d"
    directory.mkdir()
    (directory / "two_realsense.toml").write_text((PAIR_FIXTURE / "two_realsense.toml").read_text().replace("{here}", str(PAIR_FIXTURE)))
    skeleton = standard_skeleton(usb_device("6-1", "8086", "0b07", "F1A00001", label="RealSense D435"),
                                 usb_device("6-2", "8086", "0b07", "F1A00002", label="RealSense D435"))
    host = Host(plugins_dir=directory, clock=Clock(), os_source=FakeOs(skeleton, {}), frames_dir=tmp_path / "frames")
    host.run_all_once()
    yield host
    host.stop()


@needs_realsense
def test_each_realsense_row_commands_exactly_its_own_camera(two_realsense):
    host = two_realsense
    paths = {serial: host.layer.device_paths[device] for device, serial in (("usb:6-1", "042222070792"), ("usb:6-2", "044322072026"))}
    for serial, path in paths.items():
        opened = host.commands.open(path, True)
        assert opened["ok"], opened
        console = host.commands.consoles[path]
        argv = console.argv
        assert argv[argv.index("--serial") + 1] == serial and not {"F1A00001", "F1A00002"} & set(argv)  # the RealSense serial only
        assert opened["info"]["serial"] == serial and opened["info"]["model"] == "D435"  # the console opened THAT camera
        assert host.commands.line(path, opened["token"], "cam.start()")["ok"]  # this row streams; the other stays as it was
        assert host.commands.stop(path, opened["token"])["ok"]
    a, b = (host.commands.consoles[path] for path in paths.values())
    assert a is not b and a.process.pid != b.process.pid  # two cameras, two processes


# ----- the door, end to end, on a fake door ----------------------------------------------------------------------------------
class FakeDoor:
    """fake_door.py in driver_obsbot's env: its gateway + node on the twin, on 127.0.0.1:<free port>."""

    def __init__(self, scratch: Path):
        self.process = subprocess.Popen(
            ["uv", "run", "--quiet", "--project", str(OBSBOT), "--extra", "hardware", "python", str(DOOR_FIXTURE / "fake_door.py"),
             "--scratch", str(scratch)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
            env={key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"})
        line = self.process.stdout.readline()
        assert line, "the fake door did not start"
        self.address = json.loads(line)["door"]
        assert self.address.startswith("127.0.0.1:")

    def client(self):
        """The box's view, from a second client (the door's own, in driver_obsbot's env): state as JSON."""

        code = ("import json; from driver_obsbot.net.client import CameraClient; c = CameraClient(sender='test', address=('tcp', "
                f"('127.0.0.1', {self.address.split(':')[1]}))); c.wait_status(4); print(json.dumps(c.state)); c.close()")
        done = subprocess.run(["uv", "run", "--quiet", "--project", str(OBSBOT), "python", "-c", code], capture_output=True, text=True,
                              timeout=60, env={key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"})
        return json.loads(done.stdout)

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.stdin.close()
            try:
                self.process.wait(10)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(5)


@pytest.fixture
def door(tmp_path):
    fake = FakeDoor(tmp_path)
    directory = tmp_path / "plugins.d"
    directory.mkdir()
    (directory / "obsbot_door.toml").write_text((DOOR_FIXTURE / "obsbot_door.toml").read_text().replace("@DOOR@", fake.address))
    host = Host(plugins_dir=directory, clock=Clock(), os_source=FakeOs(standard_skeleton(), {}), frames_dir=tmp_path / "frames")
    host.run_all_once()
    yield host, fake
    host.stop()
    fake.stop()


def until(host, path, token, check, timeout=60.0, what="the camera"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        polled = host.commands.poll(path, token, 0)
        assert polled["ok"], polled
        if check(polled):
            return polled
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


@needs_obsbot
def test_the_door_row_and_its_command_tab_go_through_the_door(door):
    host, fake = door
    node = host.node(ROW)
    assert node["entity"]["name"] == "OBSBOT Tiny 4K on cell-3lf70284"
    checks = {check["name"]: check for check in node["checks"]}
    assert checks["OBSBOT Tiny 4K: door"]["level"] == "ok" and fake.address in checks["OBSBOT Tiny 4K: door"]["message"]
    health = checks["OBSBOT Tiny 4K: health"]
    assert health["level"] == "ok" and "streaming" in health["message"], (health["message"], health.get("code"))
    assert checks["OBSBOT Tiny 4K: pan tilt zoom"]["level"] == "ok"
    assert node["command"]["supported"] and node["command"]["backend"] == "real" and node["command"]["panel"] == "gimbal"
    opened = host.commands.open(ROW, True)
    assert opened["ok"], opened
    token = opened["token"]
    assert opened["info"]["via"] == f"cell-3lf70284 through its obsbot-net door {fake.address}"
    assert opened["info"]["ranges"]["pan_deg"] == [-130.0, 130.0]
    until(host, ROW, token, lambda p: "image" in p.get("frames", {}), what="a picture through the door")
    before = fake.client()["moves_seq"]
    reply = json.loads(host.commands.line(ROW, token, "goto --pan 40 --tilt -20 --zoom 30")["reply"][0])
    assert (reply["pan_deg"], reply["tilt_deg"], reply["zoom"]) == (40.0, -20.0, 30)
    seen = fake.client()  # the box's own view: the camera there moved, once, and it says who moved it
    assert (seen["pan_deg"], seen["tilt_deg"], seen["zoom"], seen["moves_seq"]) == (40.0, -20.0, 30, before + 1)
    assert seen["last_move"]["by"].startswith("robotdx@")
    clamped = host.commands.line(ROW, token, "goto --pan 999")
    assert json.loads(clamped["reply"][0])["pan_deg"] == 130.0 and "held at its stop" in clamped["reply"][1]
    assert json.loads(host.commands.line(ROW, token, "look left")["reply"][0])["pan_deg"] == 110.0
    assert json.loads(host.commands.line(ROW, token, "center")["reply"][0])["pan_deg"] == 0.0
    snap = json.loads(host.commands.line(ROW, token, "snapshot")["reply"][0])
    assert snap["ok"] and snap["width"] == 960  # the twin box's capture size (the real one: 1920)
    assert host.commands.frame(ROW, token, "snapshot")[1][:2] == b"\xff\xd8"
    assert host.commands.line(ROW, token, "goto --pan abc")["refused"] == "BadArgument"  # refused here, never sent over the LAN
    assert host.commands.stop(ROW, token)["ok"]
    host.commands.close(ROW, token)
    fake.stop()  # the box goes away: the row says so, with no made-up pose
    host.run_all_once()
    gone = {check["name"]: check for check in host.node(ROW)["checks"]}
    assert gone["OBSBOT Tiny 4K: door"]["level"] == "error" and gone["OBSBOT Tiny 4K: door"]["code"] == "DoorUnreachable"
