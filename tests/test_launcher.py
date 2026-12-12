"""The launcher seam. RobotDx never imports robot_drivers or like_keras' lifecycle; it calls ``lk start <device_key>`` (like_keras
A79, the ros2-run-style verbs; robot_drivers registers the device resolver) and attaches to the address in its last-line JSON.
Exit 0 started / 3 already running -> attach; 11 refused -> LaunchRefused(why). Replaced `robot-drivers launch` 2026-12-11."""

from __future__ import annotations

import json

import socket
import subprocess

import shutil
import tempfile
from pathlib import Path

import pytest

from io_diagnostics import launcher


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    launcher.clear_cache()
    binary = tmp_path / "bin" / "lk"
    binary.parent.mkdir()
    binary.write_text("#!/bin/sh\nexit 1\n")
    binary.chmod(0o755)
    monkeypatch.setenv(launcher.BIN_ENV, str(binary))
    yield
    launcher.clear_cache()


class FakeRun:
    def __init__(self, *, help_code=0, launch_code=0, stdout="", stderr=""):
        self.calls = []
        self.help_code, self.launch_code, self.stdout, self.stderr = help_code, launch_code, stdout, stderr

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        if argv[1:] == ["start", "--help"]:
            return subprocess.CompletedProcess(argv, self.help_code, "usage", "")
        return subprocess.CompletedProcess(argv, self.launch_code, self.stdout, self.stderr)


def test_device_name_drops_port_when_serial():
    assert launcher.device_name("usb:0483:5740:272813EF@1-3") == "usb:0483:5740:272813EF"
    assert launcher.device_name("usb:0483:5740@1-3") == "usb:0483:5740@1-3", "no serial: the port is what names it"
    assert launcher.device_name("usb:0483:5740:272813EF") == "usb:0483:5740:272813EF"
    assert launcher.device_name("eth:192.168.1.67:47911") == "eth:192.168.1.67:47911"


def listening(path):
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    path.parent.mkdir(parents=True, exist_ok=True)
    server.bind(str(path))
    server.listen(4)
    return server


def test_ensure_attaches_when_socket_answers():
    # WHY a short folder: AF_UNIX paths are capped at 108 bytes and pytest's tmp_path is deep
    runtime = Path(tempfile.mkdtemp(prefix="rdx-"))
    sock = runtime / "like_keras" / "usb:0483:5740:272813EF.sock"
    server = listening(sock)
    try:
        assert launcher.attach_address("usb:0483:5740:272813EF@1-3", runtime_dir=runtime) == f"unix:{sock}"
        run = FakeRun()
        assert launcher.ensure("usb:0483:5740:272813EF@1-3", run=run, runtime_dir=runtime) == f"unix:{sock}"
        assert run.calls == [], "an owner that answers is attached to; nothing is launched"
    finally:
        server.close()
    try:
        assert launcher.attach_address("usb:0483:5740:272813EF@1-3", runtime_dir=runtime) is None, "a dead socket is no owner"

        legacy = runtime / "like_keras" / "usb:0483:5740:272813EF@1-3.sock"
        sock.unlink()
        server = listening(legacy)
        try:
            assert launcher.attach_address("usb:0483:5740:272813EF@1-3", runtime_dir=runtime) == f"unix:{legacy}"
        finally:
            server.close()
    finally:
        shutil.rmtree(runtime, ignore_errors=True)


def test_ensure_no_launcher_refuses(tmp_path, monkeypatch):
    run = FakeRun(help_code=2)
    assert launcher.available(run=run) is None
    with pytest.raises(launcher.NoLauncher) as raised:
        launcher.ensure("usb:1:2:S", run=run, runtime_dir=tmp_path, owner_hint="systemctl --user start lk-owner@usb:1:2:S")
    assert raised.value.code == "NoLauncher"
    assert "systemctl --user start lk-owner@usb:1:2:S" in str(raised.value)
    assert "lk" in str(raised.value)
    assert all(call[0][1:3] != ["start", "usb:1:2:S"] for call in run.calls)

    launcher.clear_cache()
    monkeypatch.setenv(launcher.BIN_ENV, str(tmp_path / "nowhere" / "lk"))
    assert launcher.available(run=FakeRun()) is None, "no binary: no launcher"


def test_available_is_cached(tmp_path):
    run = FakeRun()
    first = launcher.available(run=run)
    assert first is not None and launcher.available(run=run) == first
    assert len(run.calls) == 1, "start --help is asked once a minute, not per page"


def last_line(state, *, address=None, why=None, device="usb:1:2:S@1-3"):
    return json.dumps({"device": device, "name": "usb:1:2:S", "state": state, "address": address, "pid": 4242 if address else None,
                       "unit": None, "started_by": None, "why": why})


def test_ensure_runs_lk_start_and_attaches_to_its_json_address(tmp_path):
    sock = "unix:/run/user/1000/like_keras/usb:1:2:S.sock"
    run = FakeRun(stdout="starting usb:1:2:S\nwaiting...\n" + last_line("started", address=sock) + "\n")
    assert launcher.ensure("usb:1:2:S@1-3", run=run, runtime_dir=tmp_path) == sock
    argv, kwargs = run.calls[-1]
    assert argv[1:3] == ["start", "usb:1:2:S@1-3"], "the device key goes to lk start as is (@port allowed)"
    assert argv[3:] == ["--timeout", f"{launcher.LAUNCH_TIMEOUT_S:g}"]
    assert kwargs.get("stdin") is subprocess.DEVNULL
    assert kwargs.get("timeout") > launcher.LAUNCH_TIMEOUT_S, "lk's own --timeout fires first"


def test_already_running_exit_3_attaches(tmp_path):
    sock = "unix:/run/user/1000/like_keras/usb:1:2:S.sock"
    run = FakeRun(launch_code=3, stdout=last_line("already-running", address=sock) + "\n")
    assert launcher.ensure("usb:1:2:S", run=run, runtime_dir=tmp_path) == sock


def test_launch_nonzero_is_launch_refused(tmp_path):
    run = FakeRun(launch_code=11, stdout=last_line("refused", why="held by pid 4242 (python), not a like_keras deployment") + "\n",
                  stderr="warming up\n")
    with pytest.raises(launcher.LaunchRefused) as raised:
        launcher.ensure("usb:1:2:S", run=run, runtime_dir=tmp_path)
    assert raised.value.code == "LaunchRefused"
    assert str(raised.value) == "held by pid 4242 (python), not a like_keras deployment", "the refusal is lk's why"

    run = FakeRun(launch_code=2, stderr="usage: lk start [-h] target\nlk start: error: bad\n")
    with pytest.raises(launcher.LaunchRefused) as raised:
        launcher.ensure("usb:1:2:S", run=run, runtime_dir=tmp_path)
    assert str(raised.value) == "lk start: error: bad", "no JSON: the last stderr line"

    with pytest.raises(launcher.LaunchRefused):
        launcher.ensure("usb:1:2:S", run=FakeRun(stdout=last_line("started") + "\n"), runtime_dir=tmp_path)  # no address

    with pytest.raises(launcher.LaunchRefused):
        launcher.ensure("usb:1:2:S", run=FakeRun(stdout="no address here\n"), runtime_dir=tmp_path)

    def slow(argv, **kwargs):
        if argv[1:] == ["start", "--help"]:
            return subprocess.CompletedProcess(argv, 0, "", "")
        raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
    with pytest.raises(launcher.LaunchRefused) as raised:
        launcher.ensure("usb:1:2:S", run=slow, runtime_dir=tmp_path)
    assert "timed out" in str(raised.value)
