"""Open in Rerun, on demand, for whatever is plugged in: the device's deployment, a view of it, the stock Rerun viewer on that view.

    POST /api/v1/deployments/rerun {"path": <row>}  ->  {state: "opened", device, focus, grpc_url, web_url, viewer_pid, opened, ...}

A press on a row: (1) the USB device at or above the row (``Host.owner_device``, the key the deployment buttons use); (2) its like_keras
deployment, started when none runs (``launcher.ensure`` -> ``lk start <device>``); (3) one view process per (deployment, part)
(io_diagnostics/rerun_device_view.py in like_keras' env: ``lk.attach`` + the data recorder's Rerun backend, ``layout="device"``),
reused on the next press; (4) the native viewer, ``rerun --connect <its gRPC>``. A CAN board's row (``.../can/<id>``) focuses the
view on that board's part (``can<id>``) of its bus's deployment.

WHY native, not a browser tab (Zach's robot-sdk rule, "Rerun opens native (rerun --connect)"): the native viewer keeps its own
window and layout and is the one he uses for every other robot view. The view also serves Rerun's web viewer (``web_url``) as a
fallback: when the native binary is missing, or with ``IO_DIAGNOSTICS_RERUN_OPEN=web``, the page opens that instead.
``IO_DIAGNOSTICS_RERUN_OPEN=none`` opens nothing (tests, headless checks).

WHY nothing is kept per rig (Zach, 2026-12-11: "we should have basically that option to be like, open this driver or whatever it is
within rerun"): the view is built from the deployment's own exposed ports and their types, so a device plugged in for the first time
has its view the first time it is pressed. This replaces the recorder's discovery doc (rerun_links.py) as what the button does:
docs/peps/0022-open-in-rerun-starts-the-device-s-own.md.

Stdlib only: RobotDx imports no like_keras and no rerun (docs/peps/0015); both run in the view process.
"""

from __future__ import annotations

import json
import os
import re
import select
import socket
import subprocess
import threading
import time
from pathlib import Path

from io_diagnostics import launcher

PYTHON_ENV = "IO_DIAGNOSTICS_RERUN_PYTHON"  # the interpreter with like_keras + robot_msgs + rerun (default like_keras' venv)
DEFAULT_PYTHON = "~/like_keras/.venv/bin/python"
RERUN_ENV = "IO_DIAGNOSTICS_RERUN_BIN"  # the native viewer (default: the rerun beside that interpreter, the SDK's own version)
OPEN_ENV = "IO_DIAGNOSTICS_RERUN_OPEN"  # native (default) | web | none
SAVE_ENV = "IO_DIAGNOSTICS_RERUN_SAVE_DIR"  # also write each view to <dir>/<name>.rrd (tests, the report)
VIEW_SCRIPT = Path(__file__).resolve().with_name("rerun_device_view.py")
READY_TIMEOUT_S = 30.0
LOG_DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "robotdx" / "rerun-views"
# a board's row: the moteus component's ``<adapter row>/can11`` (component_subscriber.row_path), or the older ``.../can/11``
BOARD = re.compile(r"/can/?(\d+)$")


class ViewRefused(RuntimeError):
    code = "ViewRefused"


def python_bin() -> Path:
    return Path(os.environ.get(PYTHON_ENV) or DEFAULT_PYTHON).expanduser()


def rerun_bin() -> Path:
    return Path(os.environ.get(RERUN_ENV) or python_bin().with_name("rerun")).expanduser()


def open_mode() -> str:
    mode = (os.environ.get(OPEN_ENV) or "native").strip().lower()
    return mode if mode in ("native", "web", "none") else "native"


def focus_of(path: str) -> str | None:
    """``can14`` for a CAN board's row (``host/.../can14`` or ``host/.../can/14``): its part in the bus's deployment; None for a whole
    device (and for ``can0``, the adapter's SocketCAN interface)."""

    found = BOARD.search(path or "")
    # WHY not 0: ``.../can0`` is the adapter's SocketCAN interface row, and a CAN id is 1-126
    return f"can{int(found[1])}" if found and int(found[1]) > 0 else None


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def view_name(device: str, focus: str | None) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", device + (f"-{focus}" if focus else ""))


class View:
    """One running view process (rerun_device_view.py): its pid, its gRPC and web addresses."""

    def __init__(self, process: subprocess.Popen, ready: dict, name: str):
        self.process, self.ready, self.name = process, ready, name

    @property
    def alive(self) -> bool:
        return self.process.poll() is None

    def stop(self) -> None:
        """Ends it by its own pid: its stdin closes (it exits on EOF) and, if it lingers, SIGTERM."""

        try:
            self.process.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.process.wait(timeout=20.0)
        except subprocess.TimeoutExpired:
            self.process.terminate()


class Views:
    """The host's views, one per (deployment address, focus), started on the first press and reused after."""

    def __init__(self, *, popen=subprocess.Popen):
        self.popen = popen
        self.lock = threading.Lock()
        self.views: dict[tuple[str, str | None], View] = {}

    def ensure(self, device: str, address: str, focus: str | None) -> View:
        key = (address, focus)
        with self.lock:
            view = self.views.get(key)
            if view is not None and view.alive:
                return view
            view = self._start(device, address, focus)
            self.views[key] = view
            return view

    def _start(self, device: str, address: str, focus: str | None) -> View:
        python = python_bin()
        if not (python.is_file() and os.access(python, os.X_OK)):
            raise ViewRefused(f"no like_keras env at {python} (set {PYTHON_ENV}); it draws the view")
        name = view_name(device, focus)
        argv = [str(python), str(VIEW_SCRIPT), "--address", address, "--grpc-port", str(free_port()), "--web-port",
                str(free_port()), "--name", name]
        if focus:
            argv += ["--focus", focus]
        save = os.environ.get(SAVE_ENV)
        if save:
            Path(save).mkdir(parents=True, exist_ok=True)
            argv += ["--save", str(Path(save) / f"{name}.rrd")]
        # WHY stdin a pipe we keep: the view exits when it closes, i.e. when this host exits (rerun_device_view.py)
        # WHY unbuffered bytes: select() sees the pipe, not Python's buffer; a buffered reader that took two lines at once would
        # leave the ready line where select() never wakes for it
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_DIR / f"{name}.log", "ab") as log:  # what the view said (its notes, a traceback), for "why is it empty?"
            process = self.popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, bufsize=0,
                                 start_new_session=True)
        ready = _ready_line(process, READY_TIMEOUT_S)
        if ready is None:
            process.kill()
            raise ViewRefused(f"the Rerun view of {device} did not come up in {READY_TIMEOUT_S:g} s")
        return View(process, ready, name)

    def stop_all(self) -> None:
        with self.lock:
            views, self.views = list(self.views.values()), {}
        for view in views:
            view.stop()


def _ready_line(process: subprocess.Popen, timeout_s: float) -> dict | None:
    deadline = time.monotonic() + timeout_s
    stream = process.stdout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return None
        readable, _, _ = select.select([stream], [], [], 0.2)
        if not readable:
            continue
        line = stream.readline().decode("utf-8", "replace")
        try:
            found = json.loads(line)
        except ValueError:
            continue
        if isinstance(found, dict) and found.get("ready"):
            return found
    return None


def open_viewer(ready: dict, *, popen=subprocess.Popen) -> dict:
    """The stock viewer on a view: native ``rerun --connect`` (its own session, never waited on), else the web address for the page."""

    mode = open_mode()
    binary = rerun_bin()
    if mode == "native" and binary.is_file():
        viewer = popen([str(binary), "--connect", ready["grpc_url"]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, start_new_session=True)
        return {"opened": "native", "native_pid": viewer.pid}
    if mode == "none":
        return {"opened": "none"}
    return {"opened": "web"}


_VIEWS = Views()


def views() -> Views:
    return _VIEWS


def open_row(host, path: str, *, ensure=launcher.ensure, registry: Views | None = None, popen=subprocess.Popen) -> tuple[dict, int]:
    """The press: ``(answer, http status)``. Refusals answer 200 with ``refused`` and ``why`` (the host answered the question)."""

    found = host.owner_device(path)
    if found is None:
        return {"refused": "NoDevice", "path": path, "why": "no USB device at this row: nothing runs a deployment for it"}, 404
    device, focus = found["device"], focus_of(path)
    try:
        address = ensure(device)
    except (launcher.NoLauncher, launcher.LaunchRefused) as error:
        return {"refused": error.code, "device": device, "path": path, "why": str(error)}, 200
    try:
        view = (registry or _VIEWS).ensure(device, address, focus)
    except ViewRefused as error:
        return {"refused": error.code, "device": device, "path": path, "why": str(error)}, 200
    shown = open_viewer(view.ready, popen=popen)
    return {"state": "opened", "device": device, "path": path, "focus": focus, "address": address,
            "grpc_url": view.ready.get("grpc_url"), "web_url": view.ready.get("web_url"), "viewer_pid": view.process.pid,
            "camera": view.ready.get("camera"), **shown}, 200
