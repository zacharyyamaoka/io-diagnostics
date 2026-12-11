"""Who owns a device (robot_drivers PEP 0006, the Component Launcher): read-only facts RobotDx shows, the same ones
`robot-drivers owners --json` reads, gathered here with the stdlib so the host imports no robot_drivers.

- **The owner name** of a device: its key without the port when a serial names it (`usb:0483:5740:272813EF`), else the
  key (`usb:0483:5740@1-3`). The owner serves `$XDG_RUNTIME_DIR/like_keras/<name>.sock` and holds `<name>.lock`.
- **The lock holder**: like_keras A77 holds a name with an flock on `<name>.lock`; the kernel's lock table (/proc/locks)
  says which pid holds it, and the lock file says who it is (`{"pid", "by"}`).
- **The unit**: `systemctl --user show lk-owner@*` (ActiveState, Result, MainPID); a failed one's last journal line.

Nothing here starts, stops or opens anything.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


def owner_name(key: str) -> str:
    """``usb:0483:5740:272813EF@1-3`` -> ``usb:0483:5740:272813EF``; a key with no serial (or not USB) is its own name."""
    transport, _, body = key.partition(":")
    if transport != "usb" or "@" not in body:
        return key
    ids, _, _port = body.rpartition("@")
    parts = ids.split(":", 2)
    return f"usb:{ids}" if len(parts) == 3 and parts[2] else key


def lock_holder(folder: Path, name: str) -> dict | None:
    """``{"pid", "by", ...}`` of the process holding ``<folder>/<name>.lock``, or None (read from /proc/locks: no trial lock)."""
    path = Path(folder) / f"{name}.lock"
    try:
        stat = path.stat()
    except OSError:
        return None
    want = f"{os.major(stat.st_dev):02x}:{os.minor(stat.st_dev):02x}:{stat.st_ino}"
    try:
        table = Path("/proc/locks").read_text()
    except OSError:
        return None
    for line in table.splitlines():
        fields = line.split()
        if "->" in fields or len(fields) < 6 or fields[1] != "FLOCK" or fields[5] != want:
            continue
        try:
            written = json.loads(path.read_text() or "{}")
        except (OSError, ValueError):
            written = {}
        return {**(written if isinstance(written, dict) else {}), "pid": int(fields[4])}
    return None


def _unescape(instance: str) -> str:
    return bytes(instance, "ascii").decode("unicode_escape") if "\\x" in instance else instance


def units(*, journal: bool = True) -> dict[str, dict]:
    """owner name -> its ``lk-owner@`` unit's state (one ``systemctl --user show``); a failed unit's last journal line."""
    try:
        done = subprocess.run(["systemctl", "--user", "show", "lk-owner@*", "-p", "Id,ActiveState,Result,MainPID"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return {}
    found = {}
    for block in done.stdout.split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        unit = fields.get("Id", "")
        if not unit.startswith("lk-owner@") or not unit.endswith(".service"):
            continue
        name = _unescape(unit[len("lk-owner@"): -len(".service")])
        found[name] = {"unit": unit, **{key: fields.get(key, "") for key in ("ActiveState", "Result", "MainPID")}}
        if journal and fields.get("ActiveState") == "failed":
            found[name]["last"] = _journal_last(unit)
    return found


def _journal_last(unit: str) -> str:
    try:
        done = subprocess.run(["journalctl", "--user", "-u", unit, "-n", "20", "-o", "cat", "--no-pager"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = [line for line in done.stdout.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def owner_of(folder: Path, name: str, unit: dict | None) -> dict:
    """The owner columns of one device: owner_state, owner_pid, started_by, owner_why."""
    holder = lock_holder(folder, name)
    unit = unit or {}
    if holder:
        by_unit = str(holder["pid"]) == unit.get("MainPID")
        return {"owner_state": "owned", "owner_pid": holder["pid"],
                "started_by": (holder.get("by") or unit.get("unit") or "launch") if by_unit else (holder.get("by") or "by hand"),
                "owner_why": ""}
    if unit.get("ActiveState") == "failed":
        return {"owner_state": "owner failed", "owner_pid": None, "started_by": unit.get("unit", ""),
                "owner_why": unit.get("last") or f"{unit.get('unit')}: {unit.get('Result')}"}
    return {"owner_state": "no owner", "owner_pid": None, "started_by": "", "owner_why": ""}


__all__ = ["lock_holder", "owner_name", "owner_of", "units"]
