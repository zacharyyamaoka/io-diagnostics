"""The launcher seam: find a device's running owner, or start one with ``robot-drivers launch <device_key>``.

The launcher itself is robot_drivers PEP 0006 (step 3, built by a peer); RobotDx only calls its CLI as a subprocess in
robot_drivers' own env, so RobotDx never imports it. PEP 0006 said RobotDx "never calls launch"; Zach's approved goal (c),
2026-12-11, overrides that and robot_drivers PEP 0007 records it: RobotDx may call ``robot-drivers launch`` on a user's press.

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

LAUNCH_TIMEOUT_S = 30.0
CONNECT_TIMEOUT_S = 0.5
AVAILABLE_TTL_S = 60.0
BIN_ENV = "IO_DIAGNOSTICS_ROBOT_DRIVERS_BIN"  # default ~/robot_drivers/.venv/bin/robot-drivers
SOCKET_DIR = "like_keras"


class NoLauncher(RuntimeError):
    code = "NoLauncher"


class LaunchRefused(RuntimeError):
    code = "LaunchRefused"


def launcher_bin() -> Path:
    return Path(os.environ.get(BIN_ENV) or Path.home() / "robot_drivers" / ".venv" / "bin" / "robot-drivers").expanduser()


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
    """The launcher binary's path when ``<bin> launch --help`` exits 0 (asked at most once a minute), else None."""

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
            done = run([str(binary), "launch", "--help"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10.0)
            found = str(binary) if done.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            found = None
    with _cache_lock:
        _available[key] = (now, found)
    return found


def _last_line(text: str | None) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[-1] if lines else ""


def ensure(device_key: str, *, run=subprocess.run, timeout_s: float = LAUNCH_TIMEOUT_S, runtime_dir=None,
           owner_hint: str = "") -> str:
    """The owner's attach address (``"unix:<path>"``): the running owner's when one answers, else the one
    ``robot-drivers launch <device_key>`` started (its last stdout line). Raises NoLauncher / LaunchRefused."""

    address = attach_address(device_key, runtime_dir=runtime_dir)
    if address is not None:
        return address
    binary = available(run=run)
    if binary is None:
        raise NoLauncher("no launcher yet: robot_drivers PEP 0006 step 3 has not landed; start the owner by hand: "
                         + (owner_hint or "(no owner hint)"))
    # WHY the key, not the name: `robot-drivers launch` resolves either (robot_drivers.launcher.resolve: a key with serial and port
    # is matched against the plugged device by both, the tree's key is the current one) and names the owner itself
    try:
        done = run([binary, "launch", device_key], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        raise LaunchRefused(f"robot-drivers launch timed out after {timeout_s:g} s") from None
    except OSError as error:
        raise LaunchRefused(f"robot-drivers launch did not start: {error}") from None
    if done.returncode != 0:
        raise LaunchRefused(_last_line(done.stderr) or f"robot-drivers launch exited {done.returncode}")
    address = _last_line(done.stdout)
    if not address.startswith("unix:"):
        raise LaunchRefused(f"robot-drivers launch printed no attach address (last line: {address!r})")
    return address
