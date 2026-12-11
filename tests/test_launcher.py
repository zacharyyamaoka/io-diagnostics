"""Lane E: the launcher seam. RobotDx never imports robot_drivers' launcher; it calls `robot-drivers launch <device_key>`
(PEP 0006 step 3, amended by robot_drivers PEP 0007) and attaches to the address it prints."""

from __future__ import annotations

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
    binary = tmp_path / "bin" / "robot-drivers"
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
        if argv[1:] == ["launch", "--help"]:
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
    assert "PEP 0006" in str(raised.value)
    assert all(call[0][1:] != ["launch", "usb:1:2:S"] for call in run.calls)

    launcher.clear_cache()
    monkeypatch.setenv(launcher.BIN_ENV, str(tmp_path / "nowhere" / "robot-drivers"))
    assert launcher.available(run=FakeRun()) is None, "no binary: no launcher"


def test_available_is_cached(tmp_path):
    run = FakeRun()
    first = launcher.available(run=run)
    assert first is not None and launcher.available(run=run) == first
    assert len(run.calls) == 1, "launch --help is asked once a minute, not per page"


def test_ensure_parses_address_from_launch_stdout(tmp_path):
    run = FakeRun(stdout="starting owner for usb:1:2:S\nwaiting...\nunix:/run/user/1000/like_keras/usb:1:2:S.sock\n")
    address = launcher.ensure("usb:1:2:S@1-3", run=run, runtime_dir=tmp_path)
    assert address == "unix:/run/user/1000/like_keras/usb:1:2:S.sock"
    argv, kwargs = run.calls[-1]
    assert argv[1:] == ["launch", "usb:1:2:S@1-3"]
    assert kwargs.get("stdin") is subprocess.DEVNULL
    assert kwargs.get("timeout") == launcher.LAUNCH_TIMEOUT_S


def test_launch_nonzero_is_launch_refused(tmp_path):
    run = FakeRun(launch_code=3, stderr="warming up\nrefused: port /dev/ttyACM0 is held by pid 4242\n")
    with pytest.raises(launcher.LaunchRefused) as raised:
        launcher.ensure("usb:1:2:S", run=run, runtime_dir=tmp_path)
    assert raised.value.code == "LaunchRefused"
    assert str(raised.value) == "refused: port /dev/ttyACM0 is held by pid 4242"

    with pytest.raises(launcher.LaunchRefused):
        launcher.ensure("usb:1:2:S", run=FakeRun(stdout="no address here\n"), runtime_dir=tmp_path)

    def slow(argv, **kwargs):
        if argv[1:] == ["launch", "--help"]:
            return subprocess.CompletedProcess(argv, 0, "", "")
        raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
    with pytest.raises(launcher.LaunchRefused) as raised:
        launcher.ensure("usb:1:2:S", run=slow, runtime_dir=tmp_path)
    assert "timed out" in str(raised.value)
