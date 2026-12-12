"""Open in Rerun's seam (io_diagnostics/rerun_open.py, ``POST /api/v1/deployments/rerun``), with no hardware: a fake ``ensure`` and a
fake view process (a tiny script in place of rerun_device_view.py), on the F1 fixture host.

Checks: a row resolves to its USB device's key and a CAN board's row to its part (``can14``); a press ensures the deployment, starts
ONE view per (deployment, part) and reuses it on the next press; the native viewer is ``rerun --connect <the view's gRPC>``, the web
address the fallback, ``none`` opens nothing; a launcher refusal and a view that never comes up are 200 refusals with their why;
the view exits when the host's end of its stdin closes; the route is page-only and needs a row.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import textwrap
import time
import types
import urllib.error
import urllib.request

import pytest
from test_host_support import ROOT  # noqa: F401  (arms the hardware tripwire)

from io_diagnostics import launcher, rerun_open
from io_diagnostics.host import make_host
from io_diagnostics.server import make_server, serve_in_thread

DEVICE_ROW = "host/usb1/port-1-3/usb-1-3"  # the F1 fixture's USB device at port 1-3


def test_a_board_row_focuses_its_part():
    assert rerun_open.focus_of("host/usb7/port-7-1/usb-7-1/can/14") == "can14"
    assert rerun_open.focus_of(DEVICE_ROW) is None
    assert rerun_open.focus_of("host/usb7/x/can/abc") is None
    assert rerun_open.focus_of("host/usb1/port-1-3/usb-1-3/can11") == "can11"  # the moteus component's board row
    assert rerun_open.focus_of("host/usb1/port-1-3/usb-1-3/can0") is None  # the SocketCAN interface, not a board


@pytest.fixture
def fake_view(tmp_path, monkeypatch):
    """A view script that prints the ready line, logs its argv, and exits when its stdin closes."""

    log = tmp_path / "views.jsonl"
    script = tmp_path / "view.py"
    script.write_text(textwrap.dedent(f"""\
        import json, os, sys
        with open({str(log)!r}, "a") as out:
            out.write(json.dumps(sys.argv[1:]) + "\\n")
        port = sys.argv[sys.argv.index("--grpc-port") + 1]
        print("starting", flush=True)
        print(json.dumps({{"ready": True, "grpc_url": f"rerun+http://127.0.0.1:{{port}}/proxy", "web_url": "http://127.0.0.1:1/?url=x",
                          "pid": os.getpid(), "camera": True}}), flush=True)
        sys.stdin.read()
        """))
    monkeypatch.setattr(rerun_open, "VIEW_SCRIPT", script)
    monkeypatch.setenv(rerun_open.PYTHON_ENV, sys.executable)
    viewer = tmp_path / "rerun"
    viewer.write_text(f"#!/bin/sh\necho \"$@\" >> {tmp_path / 'viewer.log'}\n")
    viewer.chmod(viewer.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv(rerun_open.RERUN_ENV, str(viewer))
    registry = rerun_open.Views()
    yield types.SimpleNamespace(registry=registry, views=lambda: [json.loads(line) for line in log.read_text().splitlines()]
                                if log.exists() else [], viewer_log=tmp_path / "viewer.log")
    registry.stop_all()


class Host:
    def __init__(self, rows):
        self.rows = rows

    def owner_device(self, path):
        for row, device in self.rows.items():
            if path == row or path.startswith(row + "/"):
                return {"device": device, "device_path": row, "device_id": "1", "attached": True}
        return None


def test_a_press_ensures_starts_one_view_and_opens_the_native_viewer(fake_view, monkeypatch):
    monkeypatch.setenv(rerun_open.OPEN_ENV, "native")
    ensured = []
    host = Host({"host/usb7/port-7-1/usb-7-1": "usb:1209:2323:S1"})

    def ensure(device):
        ensured.append(device)
        return "unix:/run/x.sock"

    answer, code = rerun_open.open_row(host, "host/usb7/port-7-1/usb-7-1/can/14", ensure=ensure, registry=fake_view.registry)
    assert code == 200 and answer["state"] == "opened" and answer["opened"] == "native", answer
    assert answer["device"] == "usb:1209:2323:S1" and answer["focus"] == "can14" and ensured == ["usb:1209:2323:S1"]
    argv = fake_view.views()[0]
    assert argv[argv.index("--address") + 1] == "unix:/run/x.sock" and argv[argv.index("--focus") + 1] == "can14"
    for _ in range(50):
        if fake_view.viewer_log.exists():
            break
        time.sleep(0.05)
    assert fake_view.viewer_log.read_text().split() == ["--connect", answer["grpc_url"]]
    again, _ = rerun_open.open_row(host, "host/usb7/port-7-1/usb-7-1/can/14", ensure=ensure, registry=fake_view.registry)
    assert again["viewer_pid"] == answer["viewer_pid"] and len(fake_view.views()) == 1  # reused, not a second view
    other, _ = rerun_open.open_row(host, "host/usb7/port-7-1/usb-7-1/can/15", ensure=ensure, registry=fake_view.registry)
    assert other["viewer_pid"] != answer["viewer_pid"] and other["focus"] == "can15"  # another board: its own view


def test_web_and_none_open_nothing_native(fake_view, monkeypatch):
    host = Host({DEVICE_ROW: "usb:8086:0b5b:1"})
    monkeypatch.setenv(rerun_open.OPEN_ENV, "web")
    answer, _ = rerun_open.open_row(host, DEVICE_ROW, ensure=lambda device: "unix:/a.sock", registry=fake_view.registry)
    assert answer.get("opened") == "web", answer
    assert answer["web_url"].startswith("http://") and answer["focus"] is None
    monkeypatch.setenv(rerun_open.OPEN_ENV, "none")
    answer, _ = rerun_open.open_row(host, DEVICE_ROW, ensure=lambda device: "unix:/a.sock", registry=fake_view.registry)
    assert answer["opened"] == "none"
    assert not fake_view.viewer_log.exists()


def test_refusals_say_why(fake_view, monkeypatch, tmp_path):
    host = Host({DEVICE_ROW: "usb:0483:5740:12038DC8"})

    def refused(device):
        raise launcher.LaunchRefused("held by pid 3212 (python), not a like_keras deployment")

    answer, code = rerun_open.open_row(host, DEVICE_ROW, ensure=refused, registry=fake_view.registry)
    assert code == 200 and answer["refused"] == "LaunchRefused" and "pid 3212" in answer["why"]
    answer, code = rerun_open.open_row(host, "host", ensure=refused, registry=fake_view.registry)
    assert code == 404 and answer["refused"] == "NoDevice"
    monkeypatch.setenv(rerun_open.PYTHON_ENV, str(tmp_path / "missing-python"))
    answer, code = rerun_open.open_row(host, DEVICE_ROW, ensure=lambda device: "unix:/b.sock", registry=fake_view.registry)
    assert code == 200 and answer["refused"] == "ViewRefused" and rerun_open.PYTHON_ENV in answer["why"]


def test_a_view_ends_when_the_host_lets_go(fake_view):
    view = fake_view.registry.ensure("dev", "unix:/c.sock", None)
    assert view.alive
    fake_view.registry.stop_all()
    assert view.process.wait(timeout=5) is not None and not view.alive


def test_the_default_env_is_like_keras(monkeypatch):
    monkeypatch.delenv(rerun_open.PYTHON_ENV, raising=False)
    monkeypatch.delenv(rerun_open.RERUN_ENV, raising=False)
    assert str(rerun_open.python_bin()).endswith("like_keras/.venv/bin/python")
    assert rerun_open.rerun_bin().name == "rerun" and rerun_open.rerun_bin().parent == rerun_open.python_bin().parent
    assert rerun_open.VIEW_SCRIPT.name == "rerun_device_view.py" and rerun_open.VIEW_SCRIPT.is_file()


# ------------------------------------------------------------------------------------------- the route


@pytest.fixture(scope="module")
def server():
    host = make_host(fixture="F1", once=True)
    host.run_all_once()
    http = make_server(host, 0)
    serve_in_thread(http)
    yield host
    http.shutdown()
    http.server_close()


def post(host, path, body, *, page=True):
    headers = {"Content-Type": "application/json"}
    if page:
        headers.update({"X-IO-Diagnostics": "ui", "Sec-Fetch-Site": "same-origin"})
    request = urllib.request.Request(host.url.rstrip("/") + path, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_the_route_resolves_the_row_and_is_page_only(server, monkeypatch):
    pressed = []

    def open_row(host, path):
        pressed.append((path, host.owner_device(path)["device"]))
        return {"state": "opened", "path": path}, 200

    monkeypatch.setattr(rerun_open, "open_row", open_row)
    code, body = post(server, "/api/v1/deployments/rerun", {"path": DEVICE_ROW})
    assert code == 200 and body == {"state": "opened", "path": DEVICE_ROW}
    assert pressed[0][0] == DEVICE_ROW and pressed[0][1].startswith("usb:") and pressed[0][1].endswith("@1-3")
    assert post(server, "/api/v1/deployments/rerun", {"path": DEVICE_ROW}, page=False)[0] == 403
    code, body = post(server, "/api/v1/deployments/rerun", {"device": "usb:1"})
    assert code == 400 and body["refused"] == "BadRequest"
