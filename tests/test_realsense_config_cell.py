"""The pilot cell's two D435s in RobotDx's Configuration tab, end to end, with hardware OFF (lane rs-config, 2026-12-10).

What runs is what ships: ``plugins.d/intel_rgbd.toml``'s command (``uv run --project /home/bam/driver_realsense --extra real python
-m driver_realsense.diagnostics``, driver main d4d98f4: config records at record 0.2, set_config / reset_config) and its Command-tab
console (io_diagnostics/consoles/realsense_console.py, backend "real"), started by the real host. What is fake is below them:
driver_realsense's OWN fake SDK and fake sysfs (its tests/_fake_rs.py and test_diagnostics_plugin.FakeHost), made one world that
several processes share by tests/fixtures/realsense-fake-sdk (the seam: PYTHONPATH + IO_DIAGNOSTICS_FAKE_REALSENSE, no driver
edit). The overhead D435 042222070792 sits on 6-1, the side D435 044322072026 on 6-2 (tests/fixtures/plugins-two-realsense).

The one step left for the rig: the same thing with the cameras plugged in (pyrealsense2 against a real D435).

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --project . pytest tests/test_realsense_config_cell.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import threading
import time
import tomllib
from pathlib import Path

import pytest
from test_host_support import tripwire_refuses

from contract.record import Config, Entity
from io_diagnostics import ROOT
from io_diagnostics.host import Clock, Host, MachineOs
from io_diagnostics.plugins import load_plugin
from io_diagnostics.runner import _records

SEAM = ROOT / "tests" / "fixtures" / "realsense-fake-sdk"
REALSENSE = Path("/home/bam/driver_realsense")
OVERHEAD, SIDE = "042222070792", "044322072026"
needs_realsense = pytest.mark.skipif(not (REALSENSE / "pyproject.toml").exists() or shutil.which("uv") is None,
                                     reason="driver_realsense's project (its fake SDK) or uv is not on this machine")


def load_file(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fake_cell = load_file("fake_cell", SEAM / "fake_cell.py")


# ----- the host side, pure -------------------------------------------------------------------------------------------------
def test_a_write_s_read_back_lands_on_the_row_its_diagnose_rerooted():
    """A plugin that builds its own paths (``host/usb-6-1/d435-F1A00001``) is re-rooted by the entity carrying the row's
    hardware_id. An ``act``'s read-back prints ``config`` records only, no entity: they must land on the same row, not on a stray
    ``host/usb-6-1/...`` key the page never shows (found 2026-12-10: every RealSense set read "the board kept 64 (asked 40)")."""

    spec, _ = load_plugin(ROOT / "plugins.d" / "intel_rgbd.toml")
    row, hardware_id, alias = "host/usb6/port-6-1/usb-6-1", "usb:8086:0b07:F1A00001", "host/usb-6-1/d435-F1A00001"
    stamp = 1_796_966_000.0
    diagnose = "\n".join(json.dumps(line) for line in [
        {"schema": "diagnostics-record/0", "record": "entity", "path": alias, "name": "RealSense D435 042222070792", "kind": "camera",
         "hardware_id": hardware_id},
        {"schema": "diagnostics-record/0", "record": "config", "path": alias, "key": "color.gain", "value": 64.0, "stamp": stamp}])
    parsed, problems = _records(spec, diagnose, row, hardware_id)
    assert problems == [] and {(record.path, type(record)) for record in parsed.records} == {("", Entity), ("", Config)}
    read_back = json.dumps({"schema": "diagnostics-record/0", "record": "config", "path": alias, "key": "color.gain", "value": 40.0,
                            "stamp": stamp + 5})
    parsed, problems = _records(spec, read_back, row, hardware_id)
    assert problems == [] and [(record.path, record.value) for record in parsed.records] == [("", 40.0)]
    # another camera's hardware id never borrows this one's alias
    parsed, _ = _records(spec, read_back, "host/usb6/port-6-2/usb-6-2", "usb:8086:0b07:F1A00002")
    assert parsed.records[0].path != ""


def test_the_tripwire_guards_the_moved_driver_and_lets_only_the_fake_world_through(tmp_path):
    argv = ["uv", "run", "--project", str(REALSENSE), "python", "-m", "driver_realsense.diagnostics", "diagnose", "--device", "usb:6-1"]
    assert "real driver module" in tripwire_refuses(argv, {})
    world = tmp_path / "world"
    world.mkdir()
    (world / "ports.json").write_text("{}")
    fake = {"PYTHONPATH": str(SEAM), "IO_DIAGNOSTICS_FAKE_REALSENSE": str(world)}
    assert tripwire_refuses(argv, fake) == ""
    assert "real driver module" in tripwire_refuses(argv, {**fake, "PYTHONPATH": ""})  # the world named, the seam not loaded
    assert "real driver module" in tripwire_refuses(argv, {**fake, "IO_DIAGNOSTICS_FAKE_REALSENSE": str(tmp_path)})  # not a world


def test_the_cell_runs_the_shipped_declaration_less_only_its_rack_queue_pause():
    shipped = tomllib.loads((ROOT / "plugins.d" / "intel_rgbd.toml").read_text())
    used = tomllib.loads(fake_cell.declaration_without_pause((ROOT / "plugins.d" / "intel_rgbd.toml").read_text()))
    assert set(shipped) - set(used) == {"pause_while", "pause_while_json", "pause_tail_s", "pause_tail_dirs"}
    assert all(used[key] == shipped[key] for key in used)  # command, cwd, console (backend "real"), periods: byte-for-byte


# ----- the cell: the shipped plugin and console through a real host, on the driver's fake SDK ------------------------------------
class Cell:
    def __init__(self, tmp: Path):
        self.world = fake_cell.build_world(tmp / "world")
        self.saved = {name: os.environ.get(name) for name in ("PYTHONPATH", fake_cell.WORLD_ENV)}
        # WHY os.environ, not Host(plugin_env=): the host's console starter passes its own environment on, not plugin_env
        os.environ.update({name: fake_cell.environment(self.world)[name] for name in self.saved})
        self.host = Host(plugins_dir=self.world / "plugins.d", clock=Clock(), os_source=MachineOs(fake_cell.MACHINE),
                         frames_dir=tmp / "frames")
        self.overhead, self.side = None, None
        # WHY up to three polls: driver_realsense d4d98f4's diagnose takes the rack bus lock EXCLUSIVE (rack_bus_lock), so the two
        # cameras' diagnoses, run at once, sometimes refuse each other ("the rack bus lock is held"). The next poll recovers, as
        # on the rig; the gap itself is pinned by test_two_cameras_diagnosed_at_once_both_read_the_sdk (xfail, a driver fix).
        for _ in range(3):
            self.host.run_all_once()
            self.overhead, self.side = self.host.layer.device_paths["usb:6-1"], self.host.layer.device_paths["usb:6-2"]
            if all(self.host.node(path)["config"] for path in (self.overhead, self.side)):
                break
        self.editor, self.commands = self.host.config_editor, self.host.commands

    def config(self, path: str) -> dict:
        return {row["key"]: row for row in self.host.node(path)["config"]}

    def held(self) -> dict:
        """What each fake camera holds now (the world's own file: what the driver read back is checked separately)."""

        options = json.loads((self.world / "options.json").read_text())
        return {serial: {"color.gain": sensors["RGB Camera"]["gain"], "depth.laser_power": sensors["Stereo Module"]["laser_power"]}
                for serial, sensors in options.items()}

    def edit(self, path: str) -> str:
        opened = self.editor.open(path, True)
        assert opened["ok"], opened
        return opened["token"]

    def stop(self) -> None:
        for path in list(self.commands.sessions):
            self.commands.stop(path, "")
        self.host.stop()
        for name, value in self.saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@pytest.fixture
def cell(tmp_path):
    rig = Cell(tmp_path)
    yield rig
    rig.stop()


@needs_realsense
def test_both_rows_show_their_configuration_from_the_drivers_config_records(cell):
    for path, serial in ((cell.overhead, OVERHEAD), (cell.side, SIDE)):
        node = cell.host.node(path)
        assert node["entity"]["name"] == f"RealSense D435 {serial}" and node["editable"], \
            [(c.get("name"), c.get("level"), c.get("message")) for c in node["checks"]]
        rows = cell.config(path)
        assert rows, (path, [(c.get("name"), c.get("level"), c.get("message")) for c in node["checks"]])
        # every writable option of the fake D435 (the driver's verified D435 rows), none of its read-only ones
        assert set(rows) == {f"color.{name}" for name in ("enable_auto_exposure", "exposure", "gain", "enable_auto_white_balance",
                                                          "white_balance", "brightness", "contrast", "gamma", "saturation", "sharpness", "hue")} \
            | {f"depth.{name}" for name in ("enable_auto_exposure", "exposure", "gain", "laser_power", "emitter_enabled")}
        gain, laser, auto = rows["color.gain"], rows["depth.laser_power"], rows["color.enable_auto_exposure"]
        assert (gain["value"], gain["range"], gain["default"], gain["writable"], gain["type"]) == (64.0, [0.0, 128.0], 64.0, True, "float")
        assert (laser["value"], laser["range"], laser["default"]) == (150.0, [0.0, 360.0], 150.0)
        assert (auto["type"], auto["value"], auto["range"]) == ("bool", True, None)
        assert serial in gain["source"] and "no stream" in gain["source"]
        assert all(row["stored"] is None for row in rows.values())  # a RealSense stores nothing: no Save
        assert "depth.asic_temperature" not in rows  # read-only options are not settings


@needs_realsense
def test_gain_on_the_overhead_goes_to_its_serial_and_reads_back_on_its_row_only(cell):
    token = cell.edit(cell.overhead)
    dry = cell.host.act(cell.overhead, "set_config", dry_run=True, human=False, extra=["--key", "color.gain", "--value", "40"])
    assert dry["action_result"]["confirm_token"] == OVERHEAD  # the driver's token: the RealSense serial, never the USB one
    answer = cell.editor.set(cell.overhead, token, "color.gain", 40)
    assert (answer["state"], answer["value"], answer["old"]) == ("accepted", 40.0, 64.0), answer
    assert cell.held() == {OVERHEAD: {"color.gain": 40.0, "depth.laser_power": 150.0}, SIDE: {"color.gain": 64.0, "depth.laser_power": 150.0}}
    assert cell.config(cell.overhead)["color.gain"]["value"] == 40.0 and cell.config(cell.side)["color.gain"]["value"] == 64.0
    assert "after set_config" in cell.config(cell.overhead)["color.gain"]["source"]  # the driver's read-back, not a host echo
    run = cell.host.runs.get(answer["run_id"])
    argv = run.to_json()["argv"]
    assert argv[argv.index("--device") + 1] == "usb:6-1" and "042222070792" in json.dumps(run.result["records"])
    # an off-step value is the device's to snap: the row shows what it kept (210 for 200, laser_power's 30 mW step)
    snapped = cell.editor.set(cell.overhead, token, "depth.laser_power", 200)
    assert (snapped["state"], snapped["value"]) == ("rejected", 210.0) and "kept 210" in snapped["message"]


@needs_realsense
def test_an_out_of_range_value_is_refused_with_the_drivers_config_rejected(cell):
    token = cell.edit(cell.overhead)
    answer = cell.editor.set(cell.overhead, token, "depth.laser_power", 400)
    assert answer["state"] == "rejected" and answer["value"] == 150.0
    assert "OptionOutOfRangeError" in answer["message"] and "400 is outside [0, 360]" in answer["message"]
    assert cell.held()[OVERHEAD]["depth.laser_power"] == 150.0
    run = cell.host.runs.get(answer["run_id"])
    assert run.exit_code == 1 and [r["code"] for r in run.result["records"] if r.get("record") == "event"] == ["ConfigRejected"]
    assert cell.config(cell.overhead)["depth.laser_power"]["edit"]["state"] == "rejected"  # the page's row says so
    assert [event.code for event in cell.editor.events][-1] == "ConfigRejected"


@needs_realsense
def test_reset_one_setting_then_all_returns_the_defaults(cell):
    token = cell.edit(cell.overhead)
    for key, value in (("color.gain", 10), ("depth.laser_power", 300), ("color.exposure", 500)):
        assert cell.editor.set(cell.overhead, token, key, value)["state"] == "accepted"
    one = cell.editor.reset(cell.overhead, token, "default", "color.gain")
    assert (one["state"], one["value"]) == ("accepted", 64.0)
    assert cell.config(cell.overhead)["depth.laser_power"]["value"] == 300.0
    every = cell.editor.reset(cell.overhead, token, "default")
    assert every["ok"] and every["state"] == "reset" and set(every["reset"]) == {"depth.laser_power", "color.exposure"}, every
    rows = cell.config(cell.overhead)
    assert all(row["value"] == row["default"] for row in rows.values())
    assert cell.held()[OVERHEAD] == {"color.gain": 64.0, "depth.laser_power": 150.0}
    assert [event.code for event in cell.editor.events][-1] == "ConfigReset"


@needs_realsense
def test_a_streaming_camera_refuses_a_write_until_its_stream_stops(cell):
    """The Command tab's Start (the shipped console, backend "real", on the fake SDK) holds the overhead camera's video nodes; the
    driver's own camera_free precondition then refuses a write to it (and, by the driver's any-RealSense rule, to the side camera).
    Stop frees it."""

    session = cell.commands.open(cell.overhead, True)
    assert session["ok"], session
    command = session["token"]
    started = cell.commands.line(cell.overhead, command, "cam.start()")
    assert started["ok"], started
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        polled = cell.commands.poll(cell.overhead, command, 0)
        if "rgb" in polled.get("frames", {}):
            break
        time.sleep(0.2)
    else:
        raise AssertionError("the overhead console never streamed")
    assert cell.commands.consoles[cell.overhead].ready["serial"] == OVERHEAD
    # WHY a heartbeat: the console stops the stream after 1 s without the page (its lease); the page polls, so does this test
    beating = threading.Event()

    def heartbeat():
        while not beating.is_set():
            cell.commands.poll(cell.overhead, command, 0)
            time.sleep(0.2)

    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()
    token = cell.edit(cell.overhead)
    refused = cell.editor.set(cell.overhead, token, "color.gain", 30)
    assert refused["state"] == "rejected" and "a RealSense is held (6-1: pid" in refused["message"], refused
    assert cell.held()[OVERHEAD]["color.gain"] == 64.0
    # the driver's camera_free is "no other process holds A RealSense" (diagnostics.passive_preconditions scans every camera): the
    # side camera is refused too, naming the overhead's holder. Pinned as it is today; per-camera is a driver question (lane report)
    side = cell.editor.set(cell.side, cell.edit(cell.side), "color.gain", 50)
    assert side["state"] == "rejected" and "6-1: pid" in side["message"], side["message"]
    assert cell.held()[SIDE]["color.gain"] == 64.0
    beating.set()
    beat.join()
    assert cell.commands.stop(cell.overhead, command)["ok"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and any((cell.world / "root" / "proc").iterdir()):
        time.sleep(0.2)
    token = cell.edit(cell.overhead)
    assert cell.editor.set(cell.overhead, token, "color.gain", 30)["state"] == "accepted"


@needs_realsense
@pytest.mark.xfail(strict=True, reason="driver gap: driver_realsense/src/driver_realsense/diagnostics.py rack_bus_lock takes "
                   "LOCK_EX | LOCK_NB, while plugins.d/intel_rgbd.toml (2026-10-29) relies on diagnose taking it SHARED")
def test_a_diagnose_reads_the_sdk_while_the_other_camera_s_diagnose_holds_the_lock_shared(tmp_path):
    """The pilot cell polls both D435s on the same 60 s period. While one camera's diagnose holds the rack bus lock SHARED (the rule
    plugins.d/intel_rgbd.toml states, 2026-10-29: "two cameras ... never fail each other with BusLockHeld"), the other's must still
    ask the SDK. Fails today: the driver locks EXCLUSIVE, so a pair polled together intermittently reads "the rack bus lock is held
    by another process (an experiment runs)" (seen in this file's cell, 1 run in ~3, before Cell retried its first poll)."""

    import fcntl
    import subprocess

    world = fake_cell.build_world(tmp_path / "world")
    env = {**fake_cell.environment(world), "IO_DIAGNOSTICS_RECORD_VERSION": "0.2"}
    shipped = tomllib.loads((ROOT / "plugins.d" / "intel_rgbd.toml").read_text())
    with open(world / "root" / "rack" / "bus.lock", "a") as other_camera:
        fcntl.flock(other_camera, fcntl.LOCK_SH | fcntl.LOCK_NB)
        out = subprocess.run([*shipped["command"], "diagnose", "--device", "usb:6-2"], cwd=shipped["cwd"], env=env, text=True,
                             capture_output=True, timeout=120).stdout
    assert "rack bus lock is held" not in out and "RealSense D435 044322072026" in out
