"""The driver registry: every driver repo's ``robot-driver.toml`` (robot_drivers PEP 0005, schema ``robot-driver/2``) and the
device patterns each ``[[driver.match]]`` claims (robot_msgs ``DeviceAddress`` values as ``address_key`` strings, plus the
USB manufacturer / product strings a claimed device must carry), and the matcher that says which device a pattern claims.
The udev / Linux modalias pattern: a driver lists ids as static data, devices get matched.

Stdlib only, passive, and it imports no driver and runs no process: the files are read with ``tomllib``. A repo is a main
checkout one level under a root (``~/*``) holding a ``robot-driver.toml``; a worktree of one (``driver_moteus-foc``, whose
``.git`` is a FILE) is a copy of a driver, not another driver. ``robot-drivers check`` (robot_drivers) is what keeps these
files right; this module only reads them.

WHY robot-driver.toml and not the ``robotparts.drivers`` entry points read in each driver's ``.venv`` (docs/peps/0015, which
supersedes the source half of 0013): drivers without the entry point (chnspec, hikrobot, iot_relay) were invisible, a driver
without a built env could not be matched, and there were two registries for one thing.

WHY a matcher here and not robot_msgs' ``matches``: the host is stdlib-only. It mirrors robot_msgs ``parse_address_key`` /
``matches`` (same transport; every field the pattern sets equals the found one's; None is a wildcard), and
tests/test_developer_view.py checks it against robot_msgs itself in a driver's env.
"""

from __future__ import annotations

import glob
import os
import socket
import threading
import time
import tomllib
from collections.abc import Iterable, Sequence
from pathlib import Path

DECLARATION = "robot-driver.toml"
HOSTNAME = "{hostname}"  # the one placeholder a key may carry: this machine's host name (robot_drivers.devices.HOSTNAME)
# WHY ~/*: every driver repo (driver_moteus, robot_drivers' own stock drivers, ...) sits one level under Zach's home, as
# robot_drivers' `robot-drivers check` reads them
DEFAULT_ROOTS = (Path.home() / "*",)
ROOTS_ENV = "IO_DIAGNOSTICS_DRIVER_ROOTS"  # os.pathsep-separated globs or folders of repos, in place of DEFAULT_ROOTS

FIELDS = {
    "usb": ("vendor_id", "product_id", "serial", "port_path"),
    "eth": ("host", "port", "mdns"),
    "can": ("bus", "node_id"),
    "tty": ("path",),
    "host": ("name",),
    "pci": ("slot",),
    "block": ("name",),
    "net": ("name",),
    "hwmon": ("chip", "channel"),
    "cpu": ("package",),
    "memory": ("node",),
}


# ----- keys ---------------------------------------------------------------------------------------------------------
def parse_key(key: str) -> tuple[str, dict]:
    """``"usb:0483:5740:272813EF@1-3"`` -> ``("usb", {vendor_id: 0x483, product_id: 0x5740, serial: ..., port_path: "1-3"})``.

    robot_msgs ``parse_address_key``'s grammar, read loosely (a malformed field is a string, never a crash): fields the key
    leaves out are None."""

    transport, _, body = key.partition(":")
    values: dict = dict.fromkeys(FIELDS.get(transport, ()))
    if transport == "usb":
        ids, at, port = body.rpartition("@") if "@" in body else (body, "", None)
        parts = ids.split(":", 2)
        values["vendor_id"] = _hex(parts[0]) if parts and parts[0] else None
        values["product_id"] = _hex(parts[1]) if len(parts) > 1 and parts[1] not in ("", "*") else None
        values["serial"] = parts[2] if len(parts) > 2 and parts[2] else None
        values["port_path"] = port or None
    elif transport == "eth":
        where, _, mdns = body.partition("#")
        values["mdns"] = mdns or None
        if where.startswith("["):
            host, _, rest = where[1:].partition("]")
            port = rest.lstrip(":")
        else:
            host, _, port = where.partition(":")
        values["host"] = host or None
        values["port"] = int(port) if port.isdigit() else None
    elif transport in ("can", "hwmon"):
        first, _, second = body.partition("/")
        values[FIELDS[transport][0]] = first or None
        values[FIELDS[transport][1]] = (int(second) if transport == "can" and second.isdigit() else second) or None
    elif transport in FIELDS:
        text = body or None
        name = FIELDS[transport][0]
        values[name] = int(text) if transport in ("cpu", "memory") and text and text.isdigit() else text
    return transport, values


def _hex(text: str):
    try:
        return int(text, 16)
    except ValueError:
        return text


def key_matches(pattern: str, found: str) -> bool:
    """True when the device ``found`` is one ``pattern`` claims: robot_msgs ``matches`` over the two keys."""

    pattern_transport, wanted = parse_key(pattern)
    found_transport, have = parse_key(found)
    if pattern_transport != found_transport or pattern_transport not in FIELDS:
        return False
    return all(value is None or have.get(name) == value for name, value in wanted.items())


def pattern_fields(pattern: str) -> list[str]:
    """The fields a pattern pins, in the page's words: ``["vid", "pid"]``, ``["vid"]``, ``["vid", "pid", "serial"]``."""

    transport, values = parse_key(pattern)
    words = {"vendor_id": "vid", "product_id": "pid", "port_path": "port"}
    return [words.get(name, name) for name, value in values.items() if value is not None]


# ----- projects -----------------------------------------------------------------------------------------------------
def roots_from_env() -> list[Path]:
    text = os.environ.get(ROOTS_ENV, "")
    return [Path(part).expanduser() for part in text.split(os.pathsep) if part] or list(DEFAULT_ROOTS)


def _expand(key: str) -> str:
    return key.replace(HOSTNAME, socket.gethostname() or "computer")


def declared_drivers(project: Path) -> list[dict]:
    """One row per ``[[driver]]`` of ``project``'s robot-driver.toml (read statically: nothing runs, nothing is imported).
    A file that does not parse, or declares no driver, is one row that says so (``error``), never a blank registry."""

    project = Path(project)
    path = project / DECLARATION
    base = {"project": str(project), "declaration": str(path), "schema": "", "part_types": [], "patterns": [], "matches": [],
            "utilities": [], "error": None}
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return [{**base, "name": project.name, "error": f"{DECLARATION} not read: {error}"}]
    schema = str(data.get("schema", ""))
    entries = data.get("driver")
    if not isinstance(entries, list) or not entries:
        return [{**base, "name": project.name, "schema": schema, "error": f"{DECLARATION} declares no [[driver]]"}]
    rows = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        matches = []
        for item in entry.get("match", []) if isinstance(entry.get("match", []), list) else []:
            if isinstance(item, dict) and isinstance(item.get("key"), str):
                matches.append({"key": _expand(item["key"]), "manufacturer": item.get("manufacturer"), "product": item.get("product")})
        # WHY utilities here (reserved [[driver.utility]]: robot_models' Utility + needs_owner): a device's page can offer its
        # owner-free utilities before attach; robot-drivers check validates them, this only passes well-typed ones on
        raw = entry.get("utility", [])
        utilities = [{"name": item["name"], "title": item.get("title"), "summary": item.get("summary"),
                      "side_effect": item.get("side_effect"), "needs_owner": item.get("needs_owner", True) is not False}
                     for item in (raw if isinstance(raw, list) else []) if isinstance(item, dict) and isinstance(item.get("name"), str)]
        name = entry.get("name") if isinstance(entry.get("name"), str) else project.name
        rows.append({**base, "name": name, "schema": schema, "part_types": list(entry.get("part_types") or []),
                     "patterns": [match["key"] for match in matches], "matches": matches, "utilities": utilities,
                     "error": None if "name" in entry else f"a [[driver]] in {DECLARATION} has no name"})
    return rows


def find_driver_projects(roots: Iterable[Path | str]) -> list[Path]:
    """Main checkouts (a ``.git`` folder, or none) under ``roots`` (folders or globs) that hold a robot-driver.toml; sorted, unique."""

    found: dict[str, Path] = {}
    for root in roots:
        text = os.fspath(root)
        for match in sorted(glob.glob(text)) or ([] if any(ch in text for ch in "*?[") else [text]):
            project = Path(match)
            if not (project / DECLARATION).is_file() or (project / ".git").is_file():
                continue
            found.setdefault(str(project.resolve()), project)
    return [found[key] for key in sorted(found)]


def read_projects(projects: Iterable[Path]) -> dict:
    """The registry: one row per (repo, ``[[driver]]``), from each repo's robot-driver.toml."""

    return {"state": "read", "drivers": [row for project in projects for row in declared_drivers(project)]}


class Registry:
    """The registry, read in a background thread and again when a robot-driver.toml changes; a page never waits on it."""

    def __init__(self, roots: Sequence[Path] | None = None):
        self.roots = list(roots) if roots is not None else roots_from_env()
        self._lock = threading.Lock()
        self._result: dict = {"state": "reading", "drivers": []}
        self._stamp: tuple | None = None
        self._thread: threading.Thread | None = None
        self.read_at: float | None = None

    def _fingerprint(self, projects: list[Path]) -> tuple:
        stamps = []
        for project in projects:
            try:
                stamps.append((str(project), (project / DECLARATION).stat().st_mtime_ns))
            except OSError:
                stamps.append((str(project), None))
        return tuple(stamps)

    def _read(self) -> None:
        try:
            projects = find_driver_projects(self.roots)
            stamp = self._fingerprint(projects)
            if stamp != self._stamp:
                result = read_projects(projects)
                result["roots"] = [str(root) for root in self.roots]
                self._result, self._stamp, self.read_at = result, stamp, time.time()
        finally:
            with self._lock:
                self._thread = None

    def latest(self, wait_s: float = 0.0) -> dict:
        """The newest read (``state: reading`` until the first ends); starts a read when none runs. Waits up to ``wait_s``."""

        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._read, name="io-driver-registry", daemon=True)
                self._thread.start()
            thread = self._thread
        if wait_s and thread is not None:
            thread.join(wait_s)
        return self._result
