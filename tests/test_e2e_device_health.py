"""The two real devices end to end (fdcanusb 272813EF + its servos, RealSense D405 130523071221): RobotDx reads a device's health from
its state and diagnostics ports, never from a config port that publishes only on change; a row's status names do not move with
what arrived, so a port that speaks again clears its own error instead of leaving it to rot as "stale, no update for 5533 s"; the
start command is like_keras A94's (``--stream``, ``--rerun``); and no start is ever offered for a device another process holds
(fdcanusb 12038DC8 is the belt's dora node).

    env -u VIRTUAL_ENV uv run --directory /home/bam/io-monitor pytest -q tests/test_e2e_device_health.py

Seen on the stable RobotDx (:8821), 2026-12-12, while both devices streamed through their lk units: every servo row read
"canN__current_config sent nothing in 5 s" (error), the D405 read "stale, no update for 5533 s" (an orphaned "<label>: depth"
status from a run whose state was missing, so its title was the fallback), and the belt's adapter offered
"lk start usb:0483:5740:12038DC8@1-7 --record rerun,foxglove" while pid 3212 held its port.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace

from test_host_support import ROOT

from io_diagnostics import component_viewers, launcher

SUBSCRIBER = ROOT / "plugins" / "component_subscriber.py"
KEY = "usb:0483:5740:12038DC8@1-7"
NAME = "usb:0483:5740:12038DC8"


def _subscriber():
    spec = importlib.util.spec_from_file_location("component_subscriber_e2e", SUBSCRIBER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def diagnostics(level: str = "ok", message: str = "2 of 2 checks pass"):
    return SimpleNamespace(level=level, message=message, code="", mode="operational", uptime_s=12.0)


def statuses(lines: list[dict]) -> dict[str, dict]:
    return {line["name"]: line for line in lines if line["record"] == "status"}


# ---------------------------------------------------------------------------------------------------- (1) config is not health


def test_a_config_port_that_publishes_only_on_change_is_never_an_error():
    """robot_components publishes current_config once at start and on a change: a reader that comes later hears nothing until like_keras
    latches it for late subscribers. The servo rows read error for exactly that; health is state + diagnostics."""

    subscriber = _subscriber()
    got = {"state": {"name": ["can11"], "position": [0.1]}, "diagnostics": diagnostics()}
    missing = {"settings": "port 'can11__current_config' at unix:/x sent nothing in 5 s"}
    lines = subscriber.records_for("can11", "can11", "servo", got, missing, source="moteus_servo", period_s=10.0, address="unix:/x")
    found = statuses(lines)
    assert not [line for line in found.values() if line["level"] == "error"], found
    ports = found["can11: ports"]
    assert ports["level"] == "ok" and "current_config" in ports["message"] and "on change" in ports["message"], ports


def test_an_owner_that_does_not_expose_config_is_not_an_error_either():
    subscriber = _subscriber()
    got = {"state": {"name": ["CAN 1"]}, "diagnostics": diagnostics()}
    missing = {"settings": "the owner exposes no current_config for can1"}
    found = statuses(subscriber.records_for("can1", "CAN 1", "servo", got, missing, source="s", period_s=10.0, address="unix:/x"))
    assert all(line["level"] != "error" for line in found.values()), found


def test_a_silent_state_port_is_still_an_error_naming_it():
    subscriber = _subscriber()
    missing = {"state": "port 'current_state' at unix:/x sent nothing in 5 s"}
    found = statuses(subscriber.records_for("", "cam", "camera/rgbd", {"diagnostics": diagnostics()}, missing, source="s",
                                            period_s=10.0, address="unix:/x"))
    ports = found["cam: ports"]
    assert ports["level"] == "error" and ports["code"] == "NoPortValue" and "current_state" in ports["message"], ports


def test_a_silent_depth_port_is_an_error_too():
    subscriber = _subscriber()
    got = {"state": {"header": {"frame_id": "d405"}}, "diagnostics": diagnostics()}
    found = statuses(subscriber.records_for("", "cam", "camera/rgbd", got, {"depth": "port 'depth' sent nothing in 5 s"}, source="s",
                                            period_s=10.0, address="unix:/x"))
    assert found["cam: ports"]["level"] == "error" and "depth" in found["cam: ports"]["message"]


# ---------------------------------------------------------------------------------------------------- (2) no orphaned statuses


def _owner_lines(subscriber, monkeypatch, got: dict, missing: dict) -> list[dict]:
    row = {"path": "", "via": None, "contract": "camera/rgbd", "ports": {"state": "current_state", "settings": "current_config",
                                                                        "diagnostics": "diagnostics", "depth": "depth"},
           "request": None, "utilities": None, "got": got, "missing": missing}
    monkeypatch.setattr(subscriber, "read_owner", lambda table, device, wait_s: ([dict(row)], "unix:/run/user/1000/like_keras/d405.sock"))
    return subscriber.owner_lines({"plugin": "realsense_rgbd"}, {}, source="realsense_rgbd", period_s=10.0, wait_s=0.1)


def test_a_rows_status_names_do_not_move_with_what_arrived(monkeypatch):
    """The D405's "stale, no update for 5533 s": a run whose state was silent named its statuses after the fallback title
    ("realsense_rgbd: depth"), the next run after the camera's own label ("RealSense D405 130523071221: component"). The host keeps
    each name's last report (runner.JobCache merges, it does not replace), so the first names were never sent again and aged to
    STALE, which outranks the live verdict. One name per (row, port family), every run: a port that speaks again clears itself."""

    subscriber = _subscriber()
    silent = _owner_lines(subscriber, monkeypatch, {}, {"state": "sent nothing", "depth": "sent nothing", "settings": "sent nothing",
                                                       "diagnostics": "sent nothing"})
    picture = {"header": {"frame_id": "RealSense D405 130523071221_optical"}}
    healthy = _owner_lines(subscriber, monkeypatch, {"state": picture, "depth": picture, "diagnostics": diagnostics("warn", "4 of 5")},
                           {"settings": "sent nothing"})
    assert set(statuses(silent)) == set(statuses(healthy)), (sorted(statuses(silent)), sorted(statuses(healthy)))
    assert [line["level"] for line in statuses(silent).values() if line["name"].endswith(": ports")] == ["error"]
    assert all(line["level"] in ("ok", "warn") for line in statuses(healthy).values()), statuses(healthy)


def test_a_row_without_diagnostics_still_sends_its_component_status(monkeypatch):
    subscriber = _subscriber()
    lines = _owner_lines(subscriber, monkeypatch, {"state": {"header": {}}}, {"diagnostics": "sent nothing", "settings": "x"})
    component = statuses(lines)["realsense_rgbd: component"]
    assert component["level"] == "unknown" and "diagnostics" in component["message"], component


# ---------------------------------------------------------------------------------------------------- (3) like_keras A94 syntax


def test_the_start_command_is_like_keras_a94s_stream_flags():
    lk = str(launcher.launcher_bin())
    assert component_viewers.start_command(KEY) == f"{lk} start {KEY} --stream --rerun"
    assert component_viewers.start_command(KEY, running_name=NAME) == f"{lk} stop {NAME} && {lk} start {KEY} --stream --rerun"
    assert "--record" not in component_viewers.start_command(KEY), "A87's value form is deprecated on like_keras main (A94)"


# ---------------------------------------------------------------------------------------------------- (4) never start a held port


HELD = {"device": KEY, "name": NAME, "state": "held-by-other", "address": None, "pid": 3212, "unit": None, "started_by": None,
        "why": "held by pid 3212 (python), not a like_keras deployment of usb:0483:5740:12038DC8: stop it yourself first"}


def test_a_device_another_process_holds_gets_no_start_command():
    found = component_viewers.answers(KEY, "", None, None, held=HELD)
    for field in ("rerun", "foxglove"):
        assert "start_cmd" not in found[field], found[field]
        assert found[field]["absent"] == component_viewers.ABSENT_HELD and "pid 3212" in found[field]["note"], found[field]


def test_while_lk_status_is_not_known_yet_no_start_is_offered_either():
    found = component_viewers.answers(KEY, "", None, None, held=component_viewers.PENDING)
    assert all("start_cmd" not in found[field] for field in ("rerun", "foxglove")), found


def test_a_free_device_still_gets_its_start_command():
    free = {**HELD, "state": "not-running", "pid": None, "why": None}
    found = component_viewers.answers(KEY, "", None, None, held=free)
    assert found["foxglove"]["start_cmd"].endswith(f"start {KEY} --stream --rerun")


def test_holders_ask_lk_status_once_and_cache_it():
    asked = []

    def status(device):
        asked.append(device)
        return dict(HELD), 0

    holders = component_viewers.Holders(status=status, spawn=lambda work: work())
    assert holders.of(KEY)["state"] == "held-by-other" and holders.of(KEY)["state"] == "held-by-other"
    assert asked == [KEY]


def test_holders_answer_pending_at_once_and_never_block_the_page():
    jobs = []
    holders = component_viewers.Holders(status=lambda device: (dict(HELD), 0), spawn=jobs.append)
    assert holders.of(KEY) is component_viewers.PENDING
    jobs.pop()()
    assert holders.of(KEY)["state"] == "held-by-other"


def _fake_sys_and_proc(tmp_path: Path, *, holder: str | None) -> tuple[Path, Path]:
    sys_root, proc = tmp_path / "sys", tmp_path / "proc"
    (sys_root / "bus/usb/devices/1-7/1-7:1.0/tty/ttyACM1").mkdir(parents=True)
    (proc / "3212" / "fd").mkdir(parents=True)
    (proc / "3212" / "comm").write_text("python\n")
    os.symlink(holder or "/dev/null", proc / "3212" / "fd" / "18")
    return sys_root, proc


def test_the_subscriber_names_who_holds_a_device_and_offers_no_start(tmp_path, monkeypatch):
    """The belt's adapter read "claimed by moteus_servo; no like_keras deployment ... (start it: ... driver_moteus_owner ...)" while
    the belt's dora node had its port open: following that hint would steal bytes from a running belt."""

    subscriber = _subscriber()
    sys_root, proc = _fake_sys_and_proc(tmp_path, holder="/dev/ttyACM1")
    device = {"serial": "12038DC8", "attrs": {"vid": "0483", "pid": "5740", "port": "1-7"}}
    assert subscriber.held_by(device, sys_root=sys_root, proc=proc) == ["pid 3212 (python) has /dev/ttyACM1"]
    monkeypatch.setattr(subscriber, "held_by", lambda device: ["pid 3212 (python) has /dev/ttyACM1"])
    monkeypatch.setattr(subscriber, "sockets_dir", lambda: tmp_path / "none")
    table = {"plugin": "moteus_servo", "owner_hint": "python -m driver_moteus_owner {serial}"}
    try:
        subscriber.owner_address(table, device)
    except subscriber.NoOwner as error:
        said = str(error)
    else:
        raise AssertionError("no owner answers, yet owner_address found one")
    assert "pid 3212 (python)" in said and "start it" not in said and "driver_moteus_owner" not in said, said


def test_a_device_nobody_holds_keeps_its_start_hint(tmp_path, monkeypatch):
    subscriber = _subscriber()
    sys_root, proc = _fake_sys_and_proc(tmp_path, holder=None)
    device = {"serial": "12038DC8", "attrs": {"vid": "0483", "pid": "5740", "port": "1-7"}}
    assert subscriber.held_by(device, sys_root=sys_root, proc=proc) == []
    monkeypatch.setattr(subscriber, "held_by", lambda device: [])
    monkeypatch.setattr(subscriber, "sockets_dir", lambda: tmp_path / "none")
    try:
        subscriber.owner_address({"plugin": "moteus_servo", "owner_hint": "python -m driver_moteus_owner {serial}"}, device)
    except subscriber.NoOwner as error:
        assert "start it: python -m driver_moteus_owner 12038DC8" in str(error)
