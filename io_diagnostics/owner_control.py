"""Start, stop and look at a device's owner through ``component-launcher``, called as a subprocess (RobotDx imports no driver
and no launcher code). The page's per-device buttons (web/detail/owner-buttons.js) reach it through ``/api/v1/owners``.

    GET  /api/v1/owners                    -> component-launcher status --json         (a list, one per claimed device / live owner)
    GET  /api/v1/owners?device=<key>       -> component-launcher status <key> --json   (one object)
    GET  /api/v1/owners?path=<row path>    -> the same for the USB device at that row, plus RobotDx's own ``attached``
    POST /api/v1/owners/start  {"device"}  -> component-launcher start <key>
    POST /api/v1/owners/stop   {"device"}  -> component-launcher stop <key>
    POST /api/v1/owners/attach {"path"}    -> RobotDx reads that device's owner again (its own read connection, nothing else)
    POST /api/v1/owners/detach {"path"}    -> RobotDx stops reading it; the owner keeps running

The CLI's frozen contract: human lines first, the LAST stdout line is one JSON object (``status --json`` with no device: a JSON
list of them) ``{device, name, state, address, pid, unit, started_by, why}``. Exit 0 ok, 3 already-running, 11 refused, 2 usage.

WHY (Zach, 2026-12-11): "if its not running then you get start/stop if it is running you get attach/detach ... robot dx is a
debugging thing it shouldn't take precedence really". So RobotDx starts an owner only on a press, never stops one it did not
start from this page, and Detach drops only its own reads. v1: no ownership transfer, no auto-start.
Decision: docs/peps/0019-robotdx-starts-and-stops-a-device-s-owner.md.

Stdlib only.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

BIN_ENV = "IO_DIAGNOSTICS_COMPONENT_LAUNCHER_BIN"  # default ~/component_launcher/.venv/bin/component-launcher
STATUS_TIMEOUT_S = 10.0
START_TIMEOUT_S = 60.0  # the CLI's own --timeout is passed below this, so the CLI answers first with its refusal
STOP_TIMEOUT_S = 30.0
STATES = frozenset({"not-running", "running", "held-by-other", "started", "already-running", "stopped", "refused"})
EXIT_OK, EXIT_USAGE, EXIT_ALREADY, EXIT_REFUSED = 0, 2, 3, 11


def launcher_bin() -> Path:
    return Path(os.environ.get(BIN_ENV) or "~/component_launcher/.venv/bin/component-launcher").expanduser()


def _last_json(stdout: str):
    """The last non-empty stdout line as JSON, or None when it is not JSON."""

    lines = [line.strip() for line in (stdout or "").splitlines() if line.strip()]
    if not lines:
        return None
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError:
        return None


def _refusal(device: str | None, why: str) -> dict:
    return {"device": device, "name": None, "state": "refused", "address": None, "pid": None, "unit": None,
            "started_by": None, "why": why}


def call(argv: list[str], *, device: str | None, timeout_s: float, run=subprocess.run) -> tuple[object, int]:
    """Run ``component-launcher <argv>``: ``(its last-line JSON, its exit code)``. A missing binary, a timeout or a last line that is
    not JSON becomes a ``refused`` object with the why (exit 11 for those, as the CLI's own refusals), never an exception."""

    binary = launcher_bin()
    if not (binary.is_file() and os.access(binary, os.X_OK)):
        return _refusal(device, f"component-launcher is not installed at {binary} (set {BIN_ENV})"), EXIT_REFUSED
    try:
        done = run([str(binary), *argv], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return _refusal(device, f"component-launcher {argv[0]} gave no answer in {timeout_s:g} s"), EXIT_REFUSED
    except OSError as error:
        return _refusal(device, f"component-launcher did not start: {error}"), EXIT_REFUSED
    found = _last_json(done.stdout)
    if found is None:
        tail = [line for line in (done.stderr or done.stdout or "").splitlines() if line.strip()][-3:]
        why = " / ".join(tail) or f"component-launcher {argv[0]} exited {done.returncode} with no JSON line"
        return _refusal(device, why), done.returncode or EXIT_REFUSED
    return found, done.returncode


def status(device: str | None = None, *, run=subprocess.run) -> tuple[object, int]:
    """``status --json`` (a list) or ``status <device> --json`` (one object)."""

    argv = ["status", device, "--json"] if device else ["status", "--json"]
    return call(argv, device=device, timeout_s=STATUS_TIMEOUT_S, run=run)


def start(device: str, *, timeout_s: float | None = None, run=subprocess.run) -> tuple[object, int]:
    argv = ["start", device] + (["--timeout", f"{timeout_s:g}"] if timeout_s is not None else [])
    return call(argv, device=device, timeout_s=(timeout_s or START_TIMEOUT_S - 5.0) + 5.0, run=run)


def stop(device: str, *, run=subprocess.run) -> tuple[object, int]:
    return call(["stop", device], device=device, timeout_s=STOP_TIMEOUT_S, run=run)


def answer(found: object, code: int) -> dict:
    """The route's JSON: the CLI's object (or ``{"owners": [...]}`` for a list) plus ``exit``. A refusal is a 200 with its ``why``."""

    body = {"owners": found} if isinstance(found, list) else dict(found) if isinstance(found, dict) else {"value": found}
    body["exit"] = code
    return body
