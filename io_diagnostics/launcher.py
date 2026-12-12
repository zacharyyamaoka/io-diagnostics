"""The launcher seam: find a device's running deployment, or start one with ``lk start <device_key>``.

``lk start`` is like_keras' ros2-run-style verb (A79, 68a2688); a device key resolves through the resolver robot_drivers
registers (``like_keras.targets``, 03f0b30), so the binary is the ``lk`` in robot_drivers' runner env, not a bare like_keras
one. RobotDx only calls it as a subprocess, so it never imports either. Its last stdout line is one JSON object
``{device, name, state, address, pid, unit, started_by, why}``; exit 0 started, 3 already running (both: attach to
``address``), 11 refused (``why``), 2 usage. It replaced ``robot-drivers launch`` on 2026-12-11 (Zach: one lifecycle CLI in
like_keras, mirroring ros2 run). Zach's approved goal (c), 2026-12-11, robot_drivers PEP 0007: RobotDx may start it on a press.

WHY only on a press: a dry run never starts an owner (build contract v1 §5); the host calls ``ensure`` only for a confirmed run.
Until the launcher lands, ``available()`` is None and a press gives a clean ``NoLauncher`` refusal naming the owner hint.

Stdlib only.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path

import json

LAUNCH_TIMEOUT_S = 30.0
LAUNCH_GRACE_S = 10.0  # WHY: lk's own --timeout must fire first, so its refusal JSON reaches us instead of our kill
CONNECT_TIMEOUT_S = 0.5
AVAILABLE_TTL_S = 60.0
BIN_ENV = "IO_DIAGNOSTICS_LK_BIN"  # default ~/robot_drivers/.venv/bin/lk (the runner env, where the device resolver is)
EXIT_STARTED, EXIT_ALREADY_RUNNING = 0, 3
SOCKET_DIR = "like_keras"


class NoLauncher(RuntimeError):
    code = "NoLauncher"


class LaunchRefused(RuntimeError):
    code = "LaunchRefused"


def launcher_bin() -> Path:
    return Path(os.environ.get(BIN_ENV) or Path.home() / "robot_drivers" / ".venv" / "bin" / "lk").expanduser()


NAME_CHARS = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:@-]*")


def _hex4(text: str) -> str:
    try:
        return f"{int(text, 16):04x}"
    except ValueError:
        return text


def device_name(device_key: str) -> str:
    """PEP 0006's owner name, as robot_drivers.launcher.device_name (the naming authority) writes it: the key without its ``@port``
    when a serial names the device, the port kept when there is none (``"usb:0483:5740:272813EF@1-3"`` ->
    ``"usb:0483:5740:272813EF"``; ``"usb:3564:fef4@1-5.1.1"`` stays), vendor and product ids as four lower-case hex digits.
    Raises ValueError for a name like_keras refuses (a ``/``: ``can:pi3hat/3``, ``tty:/dev/ttyACM0``), as robot_drivers refuses it.

    WHY a stdlib mirror and not robot_drivers' own: RobotDx imports no driver (docs/peps/0015). It is pinned against robot_drivers'
    function in that env and a golden table copied from it (tests/test_device_utilities_wire_fixes.py)."""

    transport, _, body = device_key.partition(":")
    name = device_key
    if transport == "usb":
        ids, at, port = body.rpartition("@") if "@" in body else (body, "", "")
        parts = ids.split(":", 2)
        vid = _hex4(parts[0]) if parts and parts[0] else ""
        pid = _hex4(parts[1]) if len(parts) > 1 and parts[1] else ""
        serial = parts[2] if len(parts) > 2 else ""
        name = ":".join(["usb", vid, pid] + ([serial] if serial else [])) + ("" if serial or not port else f"@{port}")
    if "/" in name or not NAME_CHARS.fullmatch(name):
        raise ValueError(f"{name!r} cannot be an owner name (a '/' or another character like_keras names refuse)")
    return name


def _runtime_dir(runtime_dir) -> Path:
    if runtime_dir is not None:
        return Path(runtime_dir)
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def _answers(path: Path) -> bool:
    if not path.exists():
        return False
    probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    probe.settimeout(CONNECT_TIMEOUT_S)
    try:
        probe.connect(str(path))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def attach_address(device_key: str, *, runtime_dir=None) -> str | None:
    """``"unix:<runtime>/like_keras/<name>.sock"`` when an owner answers there (0.5 s connect), else the legacy socket named by
    the full key, else None."""

    folder = _runtime_dir(runtime_dir) / SOCKET_DIR
    try:
        names = [device_name(device_key), device_key]
    except ValueError:
        return None  # WHY: a name like_keras refuses has no socket (robot_drivers refuses to launch it too)
    for name in dict.fromkeys(name for name in names if "/" not in name):
        path = folder / f"{name}.sock"
        if _answers(path):
            return f"unix:{path}"
    return None


_cache_lock = threading.Lock()
_available: dict[tuple, tuple[float, str | None]] = {}


def clear_cache() -> None:
    with _cache_lock:
        _available.clear()


def available(*, run=subprocess.run) -> str | None:
    """The ``lk`` binary's path when ``<bin> start --help`` exits 0 (asked at most once a minute), else None."""

    binary = launcher_bin()
    key = (str(binary), run)
    now = time.monotonic()
    with _cache_lock:
        hit = _available.get(key)
    if hit is not None and now - hit[0] < AVAILABLE_TTL_S:
        return hit[1]
    found = None
    if binary.is_file() and os.access(binary, os.X_OK):
        try:
            done = run([str(binary), "start", "--help"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10.0)
            found = str(binary) if done.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            found = None
    with _cache_lock:
        _available[key] = (now, found)
    return found


def _last_line(text: str | None) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _last_json(text: str | None) -> dict:
    try:
        value = json.loads(_last_line(text))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def ensure(device_key: str, *, run=subprocess.run, timeout_s: float = LAUNCH_TIMEOUT_S, runtime_dir=None,
           owner_hint: str = "") -> str:
    """The deployment's attach address (``"unix:<path>"``): the running one's when it answers, else the one
    ``lk start <device_key>`` started or found running (its JSON last line). Raises NoLauncher / LaunchRefused."""

    address = attach_address(device_key, runtime_dir=runtime_dir)
    if address is not None:
        return address
    binary = available(run=run)
    if binary is None:
        raise NoLauncher(f"no lk at {launcher_bin()} (like_keras A79 in robot_drivers' env); start it by hand: "
                         + (owner_hint or f"lk start {device_key}"))
    # WHY the key as is: lk start's device resolver takes a key with or without its @port
    argv = [binary, "start", device_key, "--timeout", f"{timeout_s:g}"]
    try:
        done = run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout_s + LAUNCH_GRACE_S)
    except subprocess.TimeoutExpired:
        raise LaunchRefused(f"lk start timed out after {timeout_s:g} s") from None
    except OSError as error:
        raise LaunchRefused(f"lk start did not run: {error}") from None
    reply = _last_json(done.stdout)
    if done.returncode in (EXIT_STARTED, EXIT_ALREADY_RUNNING):
        address = reply.get("address") or ""
        if not str(address).startswith("unix:"):
            raise LaunchRefused(f"lk start gave no attach address (state {reply.get('state')!r})")
        return str(address)
    raise LaunchRefused(reply.get("why") or _last_line(done.stderr) or f"lk start exited {done.returncode}")
