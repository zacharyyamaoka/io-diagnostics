"""The Command tab's host side (docs/command-v1.md, docs/peps/0011): tview's lines parsed and refused before a device sees
them, a console session that needs the page's confirm and its heartbeat, the firmware twin's own clamps, and the stop that
ends every session (the page went quiet; the host went quiet).

The parser and plugin tests are pure. The session tests run the REAL console (io_diagnostics/consoles/moteus_console.py)
in driver_moteus' own env on its firmware twin: nothing opens a port. Run them behind the device-free sandbox:

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --project . pytest tests/test_command_console.py
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest
from test_state_config import PAGE, Rig, fetch, wait_for

from io_diagnostics import ROOT
from io_diagnostics.consoles import tview
from io_diagnostics.plugins import PluginConfigError, load_plugin
from io_diagnostics.server import make_server, serve_in_thread

DRIVER = Path("/home/bam/driver_moteus")
CONSOLE = (f'console = {{ command = ["uv", "run", "--quiet", "--project", "{DRIVER}", "python", '
           f'"{{root}}/io_diagnostics/consoles/moteus_console.py"], entities = ["can/*"], backend = "firmware_twin" }}\n')
# WHY the session tests pin the driver's r4.11 dump (lane fivebar-wire, 2026-12-10): they were written against it (servopos limits
# +-1, its current sense), and the state fixture's can/1 reports a moteus c1, whose twin now starts from the c1's own dump by default
# (test_a_c1_boards_twin_starts_from_the_drivers_c1_dump). A plugin's console.images overrides the driver's choice.
R4_11_IMAGE = DRIVER / "src" / "driver_moteus" / "data" / "r4_11_can11_2026-11-15.cfg"
CONSOLE_R4_11 = CONSOLE.replace(', backend = "firmware_twin" }',
                                f', backend = "firmware_twin", images = {{ "mjbots-moteus-c1" = "{R4_11_IMAGE}" }} }}')
needs_twin = pytest.mark.skipif(not (DRIVER / "pyproject.toml").exists() or shutil.which("uv") is None,
                                reason="driver_moteus' project (its firmware twin) or uv is not on this machine")


# ----- the parser (pure) -------------------------------------------------------------------------------------------
def test_d_pos_parses_in_board_units_with_tviews_options():
    line = tview.parse("d pos 0.25 0 2 p0.5 d1 v1.5 a4 t0.2")
    assert line.verb == "d pos" and line.moves
    dpos = line.dpos
    assert (dpos.position, dpos.velocity, dpos.max_torque, dpos.kp_scale, dpos.kd_scale) == (0.25, 0.0, 2.0, 0.5, 1.0)
    assert (dpos.velocity_limit, dpos.accel_limit, dpos.timeout, dpos.ignore_bounds) == (1.5, 4.0, 0.2, False)
    held = tview.parse("d pos nan 0 nan").dpos  # the brief's own example: position nan = hold, max torque nan = the board's
    assert held.position is None and held.max_torque is None and held.timeout is None
    tnan = tview.parse("d pos 0 0 1 tnan").dpos
    assert tnan.timeout == float("inf") and "3600 s" in tnan.notes[0]
    assert tview.parse("d pos 0 0 1 t0").dpos.timeout is None  # t0 = the board's servo.default_timeout_s
    assert tview.parse("d pos 0 0 1 b1").dpos.ignore_bounds is True
    assert tview.parse("  d   stop ").text == "d stop"


def test_gen_is_this_consoles_own_signal_verb():
    line = tview.parse("gen sine 0.1 2 1.5 c0.05")
    assert line.verb == "gen" and line.moves and line.gen == tview.Gen("sine", 0.1, 2.0, 1.5, 0.05)
    assert tview.parse("gen step 0.25 1 nan").gen.max_torque is None and tview.parse("gen stop").verb == "gen stop"
    assert tview.setpoint(tview.Gen("step", 0.25, 1.0, None), 0.1, 0.5) == (0.5, 0.0)
    assert tview.setpoint(tview.Gen("step", 0.25, 1.0, None), 0.4, 0.5) == (0.75, 0.0)
    assert tview.setpoint(tview.Gen("square", 0.2, 1.0, None), 0.6, 0.0) == (-0.1, 0.0)
    position, velocity = tview.setpoint(tview.Gen("sine", 0.1, 1.0, None), 0.25, 0.0)
    assert abs(position - 0.1) < 1e-12 and abs(velocity) < 1e-9


@pytest.mark.parametrize(("text", "code"), [
    ("gen wobble 0.1 1 1", "BadArgument"), ("gen sine 0.1 1", "BadArgument"), ("gen sine 0.1 0 1", "OutOfRange"),
    ("gen sine 0.1 50 1", "OutOfRange"), ("gen sine 0.1 1 -1", "OutOfRange"), ("gen sine 0.1 1 1 x2", "BadArgument"),
    ("d jump 1", "UnknownCommand"), ("move 1", "UnknownCommand"), ("conf frob", "UnknownCommand"),
    ("d pos 0.1 0", "BadArgument"), ("d pos abc 0 1", "BadArgument"), ("d pos 0 0 1 x3", "BadArgument"), ("", "BadArgument"),
    ("d pos 0 0 -1", "OutOfRange"), ("d pos 0 0 0", "OutOfRange"), ("d pos 40000 0 1", "OutOfRange"), ("d pos inf 0 1", "OutOfRange"),
    ("d pos 0 0 1 p-1", "OutOfRange"), ("d pos 0 0 1 t-2", "OutOfRange"),
    ("d brake", "NotSupported"), ("conf write", "NotSupported"), ("d pos 0 0 1 s0.2", "NotSupported"),
    ("tel get nothing", "BadArgument"), ("conf set servo.pid_position.kp", "BadArgument"),
])
def test_a_line_the_console_never_sends_is_refused_with_its_err_line(text, code):
    with pytest.raises(tview.Refused) as refused:
        tview.parse(text)
    assert refused.value.code == code and refused.value.reply()[0].startswith("ERR ")


# ----- the declaration (pure) --------------------------------------------------------------------------------------
def test_a_console_is_declared_beside_the_plugin_and_names_its_backend(tmp_path):
    base = 'name = "m"\ncommand = ["x"]\nmatches = ["usb:0483:5740"]\n'
    (tmp_path / "m.toml").write_text(base + CONSOLE)
    spec, notes = load_plugin(tmp_path / "m.toml")
    assert notes == [] and spec.console.backend == "firmware_twin"
    assert spec.console.command[-1] == f"{ROOT}/io_diagnostics/consoles/moteus_console.py"  # {root} = this checkout
    assert spec.console.accepts("can/11") and not spec.console.accepts("can") and not spec.console.accepts("can/11/motor")
    (tmp_path / "m.toml").write_text(base + CONSOLE.replace(', backend = "firmware_twin"', ""))
    with pytest.raises(PluginConfigError, match="no default"):  # WHY: driving real hardware must be a word in the file
        load_plugin(tmp_path / "m.toml")
    fixture, _ = load_plugin(ROOT / "tests" / "fixtures" / "plugins-command" / "moteus_replay.toml")
    shipped, _ = load_plugin(ROOT / "tests" / "fixtures" / "plugins-component" / "moteus_twin.toml")  # the moteus console rides on the twin declaration (PEP 0015)
    assert fixture.console.backend == "firmware_twin" and shipped.console.backend == "firmware_twin"
    assert (shipped.console.panel, shipped.console.verbs) == ("servo", "moteus") == (fixture.console.panel, fixture.console.verbs)


# ----- sessions on the firmware twin -------------------------------------------------------------------------------
class Twin(Rig):
    """The state fixture's joint (``can/1``) with a console on its boards: the real console on driver_moteus' firmware twin."""

    def __init__(self, tmp_path: Path, console: str = CONSOLE_R4_11):
        super().__init__(tmp_path, plugin_extra=console)
        self.commands = self.host.commands

    def open(self) -> str:
        opened = self.commands.open(self.board, True)
        assert opened["ok"], opened
        return opened["token"]

    def latest(self, token: str, since: int = 0) -> dict:
        polled = self.commands.poll(self.board, token, since)
        assert polled["ok"], polled
        samples = [sample for sample in polled["samples"] if "pos" in sample]
        return samples[-1] if samples else {}

    def hold_until(self, token: str, check, timeout: float = 8.0, what: str = "the board"):
        """Poll like the page (its heartbeat) until ``check(latest sample)``."""

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            sample = self.latest(token)
            if sample and check(sample):
                return sample
            time.sleep(0.1)
        raise AssertionError(f"timed out waiting for {what}; last sample {self.latest(token)}")

    def last_sample(self) -> dict:
        console = self.commands.consoles[self.board]
        with console.cond:
            return next((sample for sample in reversed(console.samples) if "pos" in sample), {})

    def codes(self) -> list[str]:
        return [event.code for event in self.commands.events]


@pytest.fixture
def twin(tmp_path):
    rig = Twin(tmp_path)
    yield rig
    rig.stop()


@needs_twin
def test_a_session_needs_the_confirm_and_a_board_with_a_console(twin):
    assert twin.host.node(twin.board)["command"] == {"supported": True, "backend": "firmware_twin", "panel": "servo", "verbs": "",
                                                       "active": False, "grace_s": 1.0}
    assert twin.host.node(twin.device)["command"] == {"supported": False}  # the adapter itself has no console
    assert twin.commands.open(twin.board, False)["refused"] == "ConfirmRequired"
    assert twin.commands.open(twin.device, True)["refused"] == "NoConsole"
    opened = twin.commands.open(twin.board, True)
    assert opened["ok"] and opened["backend"] == "firmware_twin"
    assert opened["info"]["conf"]["servopos.position_max"] == 1.0 and "servo.pid_position.kp" in opened["info"]["keys"]
    assert twin.host.node(twin.board)["command"]["active"] is True
    assert twin.commands.line(twin.board, "not-the-token", "d stop")["refused"] == "NoCommandSession"
    assert "CommandSessionStarted" in twin.codes()


@needs_twin
def test_an_accepted_line_moves_the_twin_and_the_stream_holds_it_past_the_watchdog(twin):
    token = twin.open()
    sent = twin.commands.line(twin.board, token, "d pos 0.1 0 2", stream=True)
    assert sent == {"ok": True, "reply": ["OK"], "line": "d pos 0.1 0 2"}
    # 2 s of board time is twenty of the board's 0.1 s watchdogs: only the console's resend keeps it in Position (mode 10)
    sample = twin.hold_until(token, lambda s: s["t"] > 2.0, what="2 s of board time")
    assert sample["mode"] == 10 and abs(sample["pos"] - 0.1) < 0.01, sample
    assert sample["stream"]["line"] == "d pos 0.1 0 2" and sample["stream"]["sent"] >= 90
    # a typed line takes over from the stream: sent once, so the board's own watchdog ends it (Timeout, mode 11)
    once = twin.commands.line(twin.board, token, "d pos 0.2 0 2")
    assert once["ok"] and once["reply"] == ["OK"]
    timed_out = twin.hold_until(token, lambda s: s["mode"] == 11, what="the watchdog")
    assert timed_out["stream"] is None
    assert [e.args.get("line") for e in twin.commands.events if e.code == "CommandSent"] == ["d pos 0.1 0 2", "d pos 0.2 0 2"]


@needs_twin
def test_a_signal_is_streamed_by_the_console_and_tracked_by_the_twin(twin):
    token = twin.open()
    sent = twin.commands.line(twin.board, token, "gen sine 0.05 1 2 c0")
    assert sent["ok"] and sent["reply"][0] == "OK" and "streamed as d pos at 50 Hz" in sent["reply"][1]
    sample = twin.hold_until(token, lambda s: s["t"] > 2.5, what="2.5 s of the sine")
    polled = [s for s in twin.commands.poll(twin.board, token)["samples"] if "pos" in s and s["t"] > 1.5]
    assert all(s["mode"] == 10 for s in polled)  # past twenty watchdogs: the console resends it
    assert max(s["target"] for s in polled) > 0.045 and min(s["target"] for s in polled) < -0.045  # the commanded sine
    assert max(s["pos"] for s in polled) > 0.03 and min(s["pos"] for s in polled) < -0.03  # the joint follows it
    assert sample["stream"]["line"] == "gen sine 0.05 1 2 c0" and sample["maxtq"] == 2.0
    assert twin.commands.line(twin.board, token, "gen stop")["reply"] == ["OK"]
    twin.hold_until(token, lambda s: s["mode"] == 0 and s["stream"] is None, what="gen stop")


@needs_twin
def test_unknown_and_out_of_range_lines_never_reach_the_console(twin):
    token = twin.open()
    console = twin.commands.consoles[twin.board]
    asked = console.next_id
    for text, code in (("d jump 1", "UnknownCommand"), ("d pos 0 0 -1", "OutOfRange"), ("d pos 99999 0 1", "OutOfRange"),
                       ("d pos abc 0 1", "BadArgument"), ("d brake", "NotSupported")):
        answer = twin.commands.line(twin.board, token, text)
        assert answer["ok"] is False and answer["refused"] == code and answer["reply"][0].startswith("ERR"), (text, answer)
    assert console.next_id == asked  # nothing was sent
    assert twin.codes().count("CommandRefused") == 5
    assert twin.commands.line(twin.board, token, "conf get servo.nothing.here")["reply"][0].startswith("ERR")  # the board's own refusal


@needs_twin
def test_the_twin_clamps_as_the_board_does(twin):
    token = twin.open()
    # a target past servopos.position_max (1 rev): accepted, and the board's trajectory stops at the bound
    sent = twin.commands.line(twin.board, token, "d pos 5 0 2", stream=True)
    assert sent["ok"] and "the board holds it at 1" in sent["reply"][1]
    sample = twin.hold_until(token, lambda s: s["mode"] == 10 and s["cpos"] == 1.0 and abs(s["vel"]) < 0.01 and s["pos"] > 0.9,
                             timeout=15.0, what="the joint held at the bound")
    assert sample["pos"] < 1.01, sample
    twin.commands.stop(twin.board, token)
    # the board's update callback: pwm rate even, 15-60 kHz (BldcServo::UpdateConfig)
    assert twin.commands.line(twin.board, token, "conf set servo.pwm_rate_hz 61001")["reply"] == ["OK", "# the board keeps servo.pwm_rate_hz = 60000"]
    assert twin.commands.line(twin.board, token, "conf get servo.pwm_rate_hz")["reply"] == ["60000"]
    # PrepareCommand clamps the velocity to the command's own limit: 2 rev/s asked, 0.5 rev/s allowed. b1: the joint rests on the
    # +1 rev bound, a hair either side, and outside it the board refuses to start (test_a_joint_outside_the_bounds_is_refused_until_b1)
    started = twin.latest(token)["t"]
    twin.commands.line(twin.board, token, "d pos nan -2 2 v0.5 b1", stream=True)
    moving = twin.hold_until(token, lambda s: s["mode"] == 10 and s["t"] > started + 1.0, timeout=15.0, what="velocity mode")
    assert moving["cvel"] == -0.5 and moving["vel"] < -0.3, moving  # the board's trajectory at the limit; the joint follows it


@needs_twin
def test_a_joint_outside_the_bounds_is_refused_until_b1(twin):
    token = twin.open()
    # b1 ignores servopos: take the joint past +1 rev, then stop there
    twin.commands.line(twin.board, token, "d pos 1.2 0 2 b1", stream=True)
    twin.hold_until(token, lambda s: s["pos"] > 1.1, timeout=15.0, what="the joint past +1 rev")
    twin.commands.stop(twin.board, token)
    twin.hold_until(token, lambda s: s["mode"] == 0, what="d stop")
    # the firmware refuses to start a position command outside its bounds: Fault 39, left only by a stop
    assert twin.commands.line(twin.board, token, "d pos 0 0 2", stream=True)["ok"]
    twin.hold_until(token, lambda s: s["mode"] == 1 and s["fault"] == 39, what="fault 39, started outside the position limits")
    twin.commands.stop(twin.board, token)
    assert twin.commands.line(twin.board, token, "d pos 0 0 2 b1 v0.5 a2", stream=True)["ok"]
    twin.hold_until(token, lambda s: s["mode"] == 10 and abs(s["pos"]) < 0.01, timeout=15.0, what="back to 0 with b1")


@needs_twin
def test_a_page_that_goes_quiet_ends_in_a_stop(twin):
    token = twin.open()
    twin.commands.line(twin.board, token, "d pos 0.1 0 2", stream=True)
    twin.hold_until(token, lambda s: s["mode"] == 10 and s["stream"], what="the stream")
    # the page stops polling (closed tab, hidden tab, lost network): within grace_s the host ends the session with a stop
    wait_for(lambda: twin.board not in twin.commands.sessions, timeout=4.0, what="the session to end")
    wait_for(lambda: twin.last_sample().get("mode") == 0 and twin.last_sample().get("stream", 1) is None, timeout=3.0, what="d stop")
    assert "CommandSessionEnded" in twin.codes()
    ended = next(e for e in twin.commands.events if e.code == "CommandSessionEnded")
    assert "no heartbeat from the page" in ended.message
    assert twin.commands.poll(twin.board, token)["refused"] == "NoCommandSession"
    assert twin.commands.consoles[twin.board].alive()  # idle and stopped, kept for idle_s so the twin keeps its state


@needs_twin
def test_a_host_that_goes_quiet_is_stopped_by_the_console_itself(twin):
    token = twin.open()
    twin.commands.line(twin.board, token, "d pos 0.1 0 2", stream=True)
    twin.hold_until(token, lambda s: s["mode"] == 10, what="Position")
    twin.commands._stop.set()  # the host's sweeper stops: no more beats, no host-side lease (a wedged host)
    twin.commands._sweeper.join(2.0)
    console = twin.commands.consoles[twin.board]
    wait_for(lambda: any("note" in sample for sample in console.samples), timeout=4.0, what="the console's own lease")
    note = next(sample["note"] for sample in console.samples if "note" in sample)
    assert "no word from the host" in note and "d stop sent" in note
    wait_for(lambda: twin.last_sample().get("mode") == 0, timeout=2.0, what="d stop")


@needs_twin
def test_stop_needs_no_token_and_the_endpoint_is_the_pages_alone(twin):
    server = make_server(twin.host, port=0)
    serve_in_thread(server)
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        body = json.dumps({"op": "open", "path": twin.board, "confirm": True}).encode()
        assert fetch(f"{base}/api/v1/command", data=body, headers={"Content-Type": "application/json"})[0] == 403  # no page header
        assert fetch(f"{base}/api/v1/command")[0] == 405
        status, _h, payload = fetch(f"{base}/api/v1/command", data=body, headers=PAGE)
        opened = json.loads(payload)
        assert status == 200 and opened["ok"], opened
        go = json.dumps({"op": "stream", "path": twin.board, "token": opened["token"], "line": "d pos 0.1 0 2", "hz": 50}).encode()
        assert json.loads(fetch(f"{base}/api/v1/command", data=go, headers=PAGE)[2])["reply"] == ["OK"]
        bad = json.dumps({"op": "line", "path": twin.board, "token": opened["token"], "line": "d pos 0 0 -3"}).encode()
        status, _h, payload = fetch(f"{base}/api/v1/command", data=bad, headers=PAGE)
        assert status == 200 and json.loads(payload)["refused"] == "OutOfRange"
        stop = json.dumps({"op": "stop", "path": twin.board}).encode()  # no token
        status, _h, payload = fetch(f"{base}/api/v1/command", data=stop, headers=PAGE)
        assert status == 200 and json.loads(payload)["reply"] == ["OK"]
        wait_for(lambda: twin.last_sample().get("mode") == 0, timeout=2.0, what="d stop")
        gone = json.dumps({"op": "poll", "path": twin.board, "token": "stale"}).encode()
        assert fetch(f"{base}/api/v1/command", data=gone, headers=PAGE)[0] == 403
    finally:
        server.shutdown()
        server.server_close()


# ----- the twin as the board's own type (lane moteus-parts, then lane fivebar-wire, 2026-12-10) ----------------------------------
# WHY the image comes from driver_moteus (lane fivebar-wire): the c1's dump ships in the driver (conf_table.image_for_model, tested
# there with the r4.11 default for any other type), so the console picks it by the model_id the host passes; a plugin's
# console.images (a dump of its own) still wins.
DRIVER_C1_IMAGE = DRIVER / "src" / "driver_moteus" / "data" / "c1_can14_2026-11-22.cfg"
OWN_IMAGE = "/somewhere/own_board_dump.cfg"
CONSOLE_OWN = CONSOLE.replace(', backend = "firmware_twin" }', f', backend = "firmware_twin", images = {{ "mjbots-moteus-c1" = "{OWN_IMAGE}" }} }}')


def test_a_console_may_still_declare_a_board_image_per_board_type(tmp_path):
    base = 'name = "m"\ncommand = ["x"]\nmatches = ["usb:0483:5740"]\n'
    (tmp_path / "m.toml").write_text(base + CONSOLE_OWN)
    spec, _ = load_plugin(tmp_path / "m.toml")
    assert spec.console.image_for("mjbots-moteus-c1") == OWN_IMAGE
    assert spec.console.image_for("mjbots-moteus-r4-11") == "" and spec.console.image_for("") == ""
    (tmp_path / "m.toml").write_text(base + CONSOLE.replace(', backend = "firmware_twin" }', ', backend = "firmware_twin", images = ["x"] }'))
    with pytest.raises(PluginConfigError, match="console.images"):
        load_plugin(tmp_path / "m.toml")
    # the shipped plugin and the five-bar fixture declare none: the driver's own dump of the board type is used
    for toml in (ROOT / "tests" / "fixtures" / "plugins-component" / "moteus_twin.toml", ROOT / "tests" / "fixtures" / "plugins-fivebar" / "moteus_replay.toml"):
        shipped, _ = load_plugin(toml)
        assert shipped.console.images == () and shipped.console.image_for("mjbots-moteus-c1") == "", toml
    assert not (ROOT / "io_diagnostics" / "consoles" / "images").exists()  # the copy is gone; one dump, in the driver


@pytest.fixture
def plain_twin(tmp_path):
    rig = Twin(tmp_path, console=CONSOLE)  # no console.images: the driver picks the dump
    yield rig
    rig.stop()


@needs_twin
def test_a_c1_boards_twin_starts_from_the_drivers_c1_dump(plain_twin):
    twin = plain_twin
    assert DRIVER_C1_IMAGE.is_file()
    opened = twin.commands.open(twin.board, True)  # the state fixture's can/1 reports model_id mjbots-moteus-c1
    assert opened["ok"], opened
    info = opened["info"]
    assert info["model_id"] == "mjbots-moteus-c1" and info["image"] == DRIVER_C1_IMAGE.name
    assert info["conf"]["motor.Kv"] == pytest.approx(157.474) and info["conf"]["servo.max_current_A"] == pytest.approx(2.0)
    assert info["conf"]["servo.default_timeout_s"] == pytest.approx(0.2)
    started = next(event for event in twin.commands.events if event.code == "CommandSessionStarted")
    assert "firmware twin as mjbots-moteus-c1" in started.message
    token = opened["token"]
    assert twin.commands.line(twin.board, token, "d pos 0.05 0 0.5", stream=True)["ok"]
    sample = twin.hold_until(token, lambda s: s["t"] > 1.5, what="1.5 s of the c1 twin")
    assert sample["mode"] == 10 and abs(sample["pos"] - 0.05) < 0.01, sample
