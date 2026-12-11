"""The cameras' Command tabs (docs/command-v1.md): the OBSBOT's obsbot-agent verbs and the RealSense's driver calls, parsed and
refused by the host before a camera sees them; the shared host side (a syntax per console, the device row as the entity, pictures
behind GET /api/v1/command/frame, moteus' behaviour untouched); and sessions on the REAL consoles over each driver's FIRMWARE TWIN,
plus the RealSense's Configuration written through that twin. Nothing opens a device. Run behind the device-free sandbox:

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --project . pytest tests/test_command_cameras.py
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest
from test_host_support import FakeOs, standard_skeleton, usb_device
from test_state_config import PAGE, fetch

from io_diagnostics import ROOT
from io_diagnostics.consoles import obsbot_agent, rs_probe, tview
from io_diagnostics.host import Clock, Host
from io_diagnostics.plugins import PluginConfigError, load_plugin
from io_diagnostics.server import make_server, serve_in_thread

FIXTURE = ROOT / "tests" / "fixtures" / "plugins-command-cameras"
OBSBOT, REALSENSE = Path("/home/bam/driver_obsbot"), Path("/home/bam/driver_realsense")
needs_obsbot = pytest.mark.skipif(not (OBSBOT / "pyproject.toml").exists() or shutil.which("uv") is None,
                                  reason="driver_obsbot's project (its firmware twin) or uv is not on this machine")
needs_realsense = pytest.mark.skipif(not (REALSENSE / "pyproject.toml").exists() or shutil.which("uv") is None,
                                     reason="driver_realsense's project (its firmware twin) or uv is not on this machine")


# ----- the OBSBOT's syntax (pure) ----------------------------------------------------------------------------------------
def test_obsbot_lines_are_the_agents_verbs_in_degrees():
    goto = obsbot_agent.parse("obsbot-agent goto --pan 10 --tilt -28 --zoom 40")
    assert (goto.text, goto.verb, goto.pan, goto.tilt, goto.zoom) == ("goto --pan 10 --tilt -28 --zoom 40", "goto", 10.0, -28.0, 40)
    assert obsbot_agent.parse("goto --zoom=30").zoom == 30 and obsbot_agent.parse("goto --tilt 5").pan is None  # an axis left out holds
    left = obsbot_agent.parse("look left")
    assert (left.pan, left.tilt, left.text) == (-20.0, None, "look left")
    assert obsbot_agent.parse("look up --degrees 5").tilt == 5.0 and obsbot_agent.parse("look up --degrees 5").text == "look up --degrees 5"
    assert obsbot_agent.parse("zoom in").zoom_by == 20 and obsbot_agent.parse("zoom out").zoom_by == -20 and obsbot_agent.parse("zoom 55").zoom == 55
    on = obsbot_agent.parse("center-on --x 1500 --y 200")
    assert (on.x, on.y, on.width, on.height) == (1500.0, 200.0, 1920, 1080)
    assert obsbot_agent.parse("scan").text == "scan --steps 5 --span 120" and obsbot_agent.scan_pans(5, 120) == [-60.0, -30.0, 0.0, 30.0, 60.0]
    # past a stop is NOT refused: the camera clamps it (driver_obsbot move_to), and the console says which axis held
    assert obsbot_agent.parse("goto --pan 999").pan == 999.0
    assert obsbot_agent.STREAM_VERBS == () and obsbot_agent.SIGNAL_VERBS == ("scan",)


@pytest.mark.parametrize(("text", "code"), [
    ("", "BadArgument"), ("obsbot-agent", "BadArgument"), ("move 1", "UnknownCommand"), ("goto", "BadArgument"),
    ("goto --pan abc", "BadArgument"), ("goto --pan nan", "OutOfRange"), ("goto --pan inf", "OutOfRange"), ("goto --zoom 4.5", "BadArgument"),
    ("goto --roll 3", "BadArgument"), ("look sideways", "BadArgument"), ("look up --degrees 0", "OutOfRange"), ("zoom", "BadArgument"),
    ("zoom lots", "BadArgument"), ("center-on --x 10", "BadArgument"), ("center-on --x 1920 --y 10", "OutOfRange"),
    ("center-on --x -1 --y 10", "OutOfRange"), ("scan --steps 0", "OutOfRange"), ("scan --steps 26", "OutOfRange"),
    ("snapshot --out /tmp/x.jpg", "NotSupported"), ("status now", "BadArgument"),
])
def test_an_obsbot_line_the_console_never_sends_is_refused(text, code):
    with pytest.raises(obsbot_agent.Refused) as refused:
        obsbot_agent.parse(text)
    assert refused.value.code == code and refused.value.reply()[0].startswith("ERR ")


# ----- the RealSense's syntax (pure) -------------------------------------------------------------------------------------
def test_realsense_lines_are_the_drivers_own_calls():
    assert rs_probe.parse("cam.start()").verb == "start" and rs_probe.parse("cam.start(RgbdConfig())").text == "cam.start()"
    assert rs_probe.parse("f=cam.capture()").text == "f = cam.capture()" and rs_probe.parse("f = None").verb == "live"
    got = rs_probe.parse("cam.conf_get('depth.laser_power')")
    assert (got.verb, got.option, got.text) == ("conf_get", "depth.laser_power", 'cam.conf_get("depth.laser_power")')
    put = rs_probe.parse('cam.conf_set( "depth.emitter_enabled" , True )')
    assert (put.verb, put.value, put.text) == ("conf_set", 1.0, 'cam.conf_set("depth.emitter_enabled", True)')
    assert rs_probe.parse('cam.conf_set("depth.laser_power", 210)').value == 210.0
    assert rs_probe.parse("f.point(320, 240)").pixels == (320, 240)
    assert rs_probe.parse("f.roi(1,2,30,40)").text == "f.roi(1, 2, 30, 40)"
    depth = rs_probe.parse("f.depth_m[240, 320]")
    assert depth.pixels == (320, 240)  # numpy's row, column -> (u, v)
    assert rs_probe.parse("cam.read_back()  # what the device holds").verb == "read_back"


@pytest.mark.parametrize(("text", "code"), [
    ("", "BadArgument"), ("import os", "UnknownCommand"), ("cam.explode()", "UnknownCommand"), ("f.save('x')", "UnknownCommand"),
    ('cam.conf_set("depth.laser_power", os.system)', "BadArgument"), ('cam.conf_set("depth.laser_power", float("nan"))', "BadArgument"),
    ('cam.conf_set("depth.laser_power", 1e999)', "OutOfRange"), ('cam.conf_get("Depth Laser")', "BadArgument"),
    ("f.point(1.5, 2)", "BadArgument"), ("f.point(-1, 2)", "OutOfRange"), ("f.point(1)", "BadArgument"), ("f.roi(10, 10, 5, 20)", "OutOfRange"),
])
def test_a_realsense_line_the_console_never_sends_is_refused(text, code):
    with pytest.raises(rs_probe.Refused) as refused:
        rs_probe.parse(text)
    assert refused.value.code == code


# ----- the declaration (pure) --------------------------------------------------------------------------------------------
def test_a_camera_console_names_its_syntax_and_takes_the_device_row(tmp_path):
    shipped = {name: load_plugin(ROOT / "plugins.d" / name)[0].console for name in ("obsbot_ptz_camera.toml", "intel_rgbd.toml")}
    shipped["moteus_servo.toml"] = load_plugin(ROOT / "tests" / "fixtures" / "plugins-component" / "moteus_twin.toml")[0].console  # the moteus console rides on the twin declaration (PEP 0015)
    obsbot, realsense, moteus = shipped["obsbot_ptz_camera.toml"], shipped["intel_rgbd.toml"], shipped["moteus_servo.toml"]
    assert (obsbot.syntax, obsbot.panel, obsbot.verbs, obsbot.serial_flag) == ("obsbot_agent", "gimbal", "obsbot", "--serial")
    assert (realsense.syntax, realsense.panel, realsense.verbs) == ("rs_probe", "probe", "realsense")
    assert obsbot.accepts("") and realsense.accepts("") and not obsbot.accepts("color")  # "." is the camera's own row
    # moteus' declaration reads exactly as before: tview, its fdcanusb's serial, boards only (never the adapter row)
    assert (moteus.syntax, moteus.serial_flag, moteus.accepts("can/11"), moteus.accepts("")) == ("tview", "--fdcanusb", True, False)
    base = 'name = "c"\ncommand = ["x"]\nmatches = ["usb:3564:*"]\n[console]\ncommand = ["y"]\nentities = ["."]\nbackend = "firmware_twin"\n'
    (tmp_path / "c.toml").write_text(base + 'syntax = "python"\n')
    with pytest.raises(PluginConfigError, match="syntax"):
        load_plugin(tmp_path / "c.toml")
    (tmp_path / "c.toml").write_text(base + 'serial_flag = "serial"\n')
    with pytest.raises(PluginConfigError, match="serial_flag"):
        load_plugin(tmp_path / "c.toml")
    assert tview.STREAM_VERBS == ("d pos",) and tview.SIGNAL_VERBS == ("gen",)


# ----- sessions on the firmware twins ------------------------------------------------------------------------------------
class Cameras:
    """A host over a fake OS with an OBSBOT (6-2) and a D405 (6-1), the fixture plugins of tests/fixtures/plugins-command-cameras."""

    def __init__(self, tmp_path: Path):
        directory = tmp_path / "plugins.d"
        directory.mkdir()
        for name in ("obsbot_twin.toml", "realsense_twin.toml"):
            text = (FIXTURE / name).read_text().replace("{here}", str(FIXTURE))
            if name == "realsense_twin.toml":  # WHY: this test's own option file, never the shared temp one
                text = text.replace("period_s = 30\n", f'period_s = 30\nenv = {{ CAMERA_TWIN_STATE = "{tmp_path / "rs.json"}" }}\n')
            (directory / name).write_text(text)
        skeleton = standard_skeleton(usb_device("6-2", "3564", "fef4", "", label="OBSBOT Tiny 4K"),
                                     usb_device("6-1", "8086", "0b5b", "219323070276", label="RealSense D405"))
        self.host = Host(plugins_dir=directory, clock=Clock(), os_source=FakeOs(skeleton, {}), frames_dir=tmp_path / "frames")
        self.host.run_all_once()
        self.commands = self.host.commands
        self.obsbot, self.realsense = self.host.layer.device_paths["usb:6-2"], self.host.layer.device_paths["usb:6-1"]

    def open(self, path: str) -> str:
        opened = self.commands.open(path, True)
        assert opened["ok"], opened
        return opened["token"]

    def until(self, path: str, token: str, check, timeout: float = 60.0, what: str = "the camera"):
        """Poll like the page (its heartbeat) until ``check(poll answer)``. WHY 60 s: in a loaded full-suite run (2026-12-10) the
        twins' first picture came later than 20 s once (3 of these tests timed out; alone and on a rerun, all green)."""

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            polled = self.commands.poll(path, token, 0)
            assert polled["ok"], polled
            if check(polled):
                return polled
            time.sleep(0.1)
        raise AssertionError(f"timed out waiting for {what}")

    def stop(self) -> None:
        self.host.stop()


@pytest.fixture
def cameras(tmp_path):
    rig = Cameras(tmp_path)
    yield rig
    rig.stop()


def last(polled: dict, key: str) -> dict:
    return next((sample for sample in reversed(polled["samples"]) if key in sample), {})


@needs_obsbot
def test_the_obsbot_tab_aims_the_twin_and_shows_told_against_now(cameras):
    path = cameras.obsbot
    assert cameras.commands.status_for(path, *cameras.host._watch_target(path))["panel"] == "gimbal"
    token = cameras.open(path)
    first = cameras.until(path, token, lambda p: "image" in p.get("frames", {}) and any("pan" in s for s in p["samples"]), what="a picture")
    assert last(first, "pan")["cpan"] == 0.0
    answer = cameras.commands.line(path, token, "goto --pan 40 --tilt -20 --zoom 30")
    reply = json.loads(answer["reply"][0])
    assert answer["ok"] and (reply["pan_deg"], reply["tilt_deg"], reply["zoom"]) == (40.0, -20.0, 30)
    # told at once; the gimbal slews there (120 deg/s on the twin): a sample shows it on its way, then arrived
    cameras.until(path, token, lambda p: (lambda s: s.get("cpan") == 40.0 and abs(s["pan"] - 40.0) < 0.6 and not s["moving"])(last(p, "pan")),
                  what="the gimbal at 40 deg")
    clamped = cameras.commands.line(path, token, "goto --pan 999")
    assert json.loads(clamped["reply"][0])["pan_deg"] == 130.0 and "held at its stop" in clamped["reply"][1]
    on = json.loads(cameras.commands.line(path, token, "center-on --x 1440 --y 540")["reply"][0])
    assert on["moved_deg"]["pan"] > 0 and on["moved_deg"]["tilt"] == 0.0  # right of centre: pan right, same row: no tilt
    # a line the parser refuses never reaches the console process
    console = cameras.commands.consoles[path]
    before = console.next_id
    refused = cameras.commands.line(path, token, "goto --pan abc")
    assert refused["refused"] == "BadArgument" and console.next_id == before
    # the picture is a JPEG behind GET /api/v1/command/frame, tied to the session's token
    seq, jpeg = cameras.commands.frame(path, token, "image")
    assert seq > 0 and jpeg[:2] == b"\xff\xd8"
    assert cameras.commands.frame(path, "wrong", "image")["refused"] == "NoCommandSession"
    snap = json.loads(cameras.commands.line(path, token, "snapshot")["reply"][0])
    assert snap["ok"] and cameras.commands.frame(path, token, "snapshot")[1][:2] == b"\xff\xd8"
    codes = [event.code for event in cameras.commands.events]
    assert codes.count("CommandRefused") == 1 and "CommandSessionStarted" in codes


@needs_obsbot
def test_obsbot_stop_ends_a_scan_and_a_quiet_page_ends_the_session(cameras):
    path = cameras.obsbot
    token = cameras.open(path)
    started = cameras.commands.line(path, token, "scan --steps 3 --span 100")
    assert started["ok"] and any("scan" in event.message for event in cameras.commands.events if event.code == "CommandSent")
    cameras.until(path, token, lambda p: last(p, "pan").get("scan") is not None, what="the scan")
    stopped = cameras.commands.stop(path, "", "STOP")  # never refused for want of a token
    assert stopped["ok"] and any("scan ended" in line for line in stopped["reply"])
    cameras.until(path, token, lambda p: "pan" in last(p, "pan") and last(p, "pan")["scan"] is None, what="the scan's end")
    time.sleep(1.6)  # no poll: the page went quiet
    cameras.commands.sweep()
    assert path not in cameras.commands.sessions and "CommandSessionEnded" in [event.code for event in cameras.commands.events]


@needs_realsense
def test_the_realsense_tab_probes_the_twins_frame(cameras):
    path = cameras.realsense
    token = cameras.open(path)
    assert cameras.commands.consoles[path].ready["model"] == "D405"  # the host's IO_DIAGNOSTICS_USB_ID names the model
    early = cameras.commands.line(path, token, "f.point(320, 240)")
    assert early["ok"] is False and "NameError" in early["reply"][0]  # nothing on screen before Start
    assert cameras.commands.line(path, token, "cam.start()")["ok"]
    cameras.until(path, token, lambda p: {"rgb", "depth"} <= set(p.get("frames", {})), what="colour and depth pictures")
    point = cameras.commands.line(path, token, "f.point(320, 240)")
    found = json.loads(point["reply"][1])["point"]
    assert point["reply"][0].startswith("Point(") and 300 < found["z"] < 5000 and abs(found["x"]) < 20
    roi = json.loads(cameras.commands.line(path, token, "f.roi(300, 200, 340, 280)")["reply"][1])["roi"]
    assert roi["n"] > 0 and roi["min"] <= roi["mean"] <= roi["max"]
    # the driver's own option rules: a D405 has no laser, a range is refused, a step is snapped
    assert "OptionNotSupportedError" in cameras.commands.line(path, token, 'cam.conf_set("depth.laser_power", 150)')["reply"][0]
    assert "OptionOutOfRangeError" in cameras.commands.line(path, token, 'cam.conf_set("stereo.gain", 9999)')["reply"][0]
    assert cameras.commands.line(path, token, 'cam.conf_set("stereo.gain", 40)')["reply"][0] == "40.0"
    frozen = cameras.commands.line(path, token, "f = cam.capture()")
    assert frozen["reply"][0].startswith("RgbdFrame(") and cameras.until(path, token, lambda p: last(p, "streaming").get("frozen"), what="frozen")
    stopped = cameras.commands.stop(path, token)
    assert stopped["ok"] and "stream stopped" in " ".join(stopped["reply"])
    cameras.until(path, token, lambda p: last(p, "streaming").get("streaming") is False, what="the stream stopped")


@needs_realsense
def test_the_realsense_configuration_is_written_through_the_drivers_twin(cameras):
    path = cameras.realsense
    node = cameras.host.node_json(path) if hasattr(cameras.host, "node_json") else None
    editor = cameras.host.config_editor
    opened = editor.open(path, True)
    assert opened["ok"], opened
    token = opened["token"]
    accepted = editor.set(path, token, "stereo.gain", 40)
    assert accepted["state"] == "accepted" and accepted["value"] == 40
    refused = editor.set(path, token, "stereo.gain", 9999)
    assert refused["state"] == "rejected" and "OptionOutOfRangeError" in refused["message"] and refused["value"] == 40
    reset = editor.reset(path, token, "default", "stereo.gain")
    assert reset["state"] == "accepted" and reset["value"] == 16  # the D405's default gain
    assert node is None or node["editable"]


@needs_obsbot
def test_the_command_frame_endpoint_serves_the_sessions_picture(cameras):
    server = make_server(cameras.host, port=0)
    serve_in_thread(server)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        status, _headers, body = fetch(f"{base}/api/v1/command", data=json.dumps({"op": "open", "path": cameras.obsbot, "confirm": True}).encode(),
                                       headers={**PAGE, "Origin": base})
        token = json.loads(body)["token"]
        cameras.until(cameras.obsbot, token, lambda p: "image" in p.get("frames", {}), what="a picture")
        query = f"path={cameras.obsbot}&token={token}&name=image"
        status, headers, body = fetch(f"{base}/api/v1/command/frame?{query}")
        assert status == 200 and headers["Content-Type"] == "image/jpeg" and body[:2] == b"\xff\xd8" and headers["Cache-Control"] == "no-store"
        status, _headers, _body = fetch(f"{base}/api/v1/command/frame?path={cameras.obsbot}&token=nope&name=image")
        assert status == 403
    finally:
        server.shutdown()
