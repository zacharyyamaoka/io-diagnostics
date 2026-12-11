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
import json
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
# WHY the deployment first (robot_drivers PEP 0006, "deploy", 2026-12-11): the launcher runs each driver's deployed commit
# (`robot-drivers deploy`), never a dev checkout a peer may have on any branch; RobotDx shows what would run
DEPLOY_ENV = "ROBOT_DRIVERS_DEPLOY_ROOT"
DEV_NOTE = "reading dev checkouts: run robot-drivers deploy"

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
def deploy_root() -> Path:
    return Path(os.environ.get(DEPLOY_ENV) or Path.home() / ".local" / "share" / "robot-drivers")


def deployed() -> dict[str, dict]:
    """``robot-drivers deploy``'s record: driver repo name -> {sha, repo, deployed_at}; {} when nothing is deployed."""
    try:
        data = json.loads((deploy_root() / "deployed.json").read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def roots_from_env() -> list[Path]:
    """$IO_DIAGNOSTICS_DRIVER_ROOTS (the dev override), else the deployed drivers, else ~/* (dev checkouts)."""
    text = os.environ.get(ROOTS_ENV, "")
    given = [Path(part).expanduser() for part in text.split(os.pathsep) if part]
    if given:
        return given
    if deployed():
        return [deploy_root() / "drivers" / "*"]
    return list(DEFAULT_ROOTS)


def source(roots: Sequence[Path]) -> dict:
    """Where the registry is read from, in the page's words: deployed | override | dev (with a note to deploy)."""
    deployed_glob = deploy_root() / "drivers" / "*"
    if os.environ.get(ROOTS_ENV):
        return {"kind": "override", "note": f"{ROOTS_ENV}: {os.pathsep.join(map(str, roots))}"}
    if list(roots) == [deployed_glob]:
        return {"kind": "deployed", "note": f"deployed drivers ({deploy_root()})"}
    return {"kind": "dev", "note": DEV_NOTE}


def _origin_main(repo: Path) -> str | None:
    """origin/main's sha as last fetched, read from the repo's refs (no git run)."""
    git = Path(repo) / ".git"
    try:
        return (git / "refs" / "remotes" / "origin" / "main").read_text().strip()
    except OSError:
        pass
    try:
        for line in (git / "packed-refs").read_text().splitlines():
            if line.endswith(" refs/remotes/origin/main"):
                return line.split()[0]
    except OSError:
        pass
    return None


def _expand(key: str) -> str:
    return key.replace(HOSTNAME, socket.gethostname() or "computer")


def _version_and_catalog(project: Path) -> tuple[str, dict]:
    """The driver's ``<version>+<sha12>`` (the last-seen utility cache's key) and where its contract catalog is read from
    (``{state, path, source}`` only: the row names the catalog, never carries it). Both read files only: no process, no import."""

    from io_diagnostics import utility_cache  # noqa: PLC0415  WHY lazily: stdlib, and io_facts stays importable on its own
    from io_facts import contract_catalog  # noqa: PLC0415

    found = contract_catalog.load(project)
    return utility_cache.driver_version(project), {"state": found["state"], "path": found["path"], "source": found["source"]}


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
    version, catalog = _version_and_catalog(project)
    rows = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        matches = []
        for item in entry.get("match", []) if isinstance(entry.get("match", []), list) else []:
            if isinstance(item, dict) and isinstance(item.get("key"), str):
                # WHY contract / children passed on (robot-driver/2, robot_drivers 2240400): the device row's contract names its page and
                # standard utilities before any owner runs; children are what an owner finds behind it (build contract v1 §1)
                children = item.get("children") if isinstance(item.get("children"), list) else []
                matches.append({"key": _expand(item["key"]), "manufacturer": item.get("manufacturer"), "product": item.get("product"),
                                "contract": item.get("contract") if isinstance(item.get("contract"), str) else None,
                                "children": [child for child in children if isinstance(child, str)]})
        # WHY utilities here (reserved [[driver.utility]]: robot_models' Utility + needs_owner): a device's page can offer its
        # owner-free utilities before attach; robot-drivers check validates them, this only passes well-typed ones on
        raw = entry.get("utility", [])
        utilities = [{"name": item["name"], "title": item.get("title"), "summary": item.get("summary"),
                      "side_effect": item.get("side_effect"), "needs_owner": item.get("needs_owner", True) is not False,
                      "exclusive": item.get("exclusive") is True,
                      "contract": item.get("contract") if isinstance(item.get("contract"), str) else None,
                      "module": item.get("module") if isinstance(item.get("module"), str) else None}
                     for item in (raw if isinstance(raw, list) else []) if isinstance(item, dict) and isinstance(item.get("name"), str)]
        name = entry.get("name") if isinstance(entry.get("name"), str) else project.name
        rows.append({**base, "name": name, "schema": schema, "part_types": list(entry.get("part_types") or []),
                     "patterns": [match["key"] for match in matches], "matches": matches, "utilities": utilities,
                     "version": version, "catalog": catalog,
                     "error": None if "name" in entry else f"a [[driver]] in {DECLARATION} has no name"})
    return rows


def find_driver_projects(roots: Iterable[Path | str]) -> list[Path]:
    """Main checkouts (a ``.git`` folder, or none) under ``roots`` (folders or globs) that hold a robot-driver.toml; sorted, unique."""

    found: dict[str, Path] = {}
    for root in roots:
        text = os.fspath(root)
        for match in sorted(glob.glob(text)) or ([] if any(ch in text for ch in "*?[") else [text]):
            project = Path(match)
            # WHY a deployed driver may be a worktree (robot-drivers deploy pins one); a dev worktree is a copy, not a driver
            pinned = project.parent == deploy_root() / "drivers"
            if not (project / DECLARATION).is_file() or ((project / ".git").is_file() and not pinned):
                continue
            found.setdefault(str(project.resolve()), project)
    return [found[key] for key in sorted(found)]


def read_projects(projects: Iterable[Path]) -> dict:
    """The registry: one row per (repo, ``[[driver]]``), from each repo's robot-driver.toml."""

    rows = [row for project in projects for row in declared_drivers(project)]
    records = deployed()
    for row in rows:
        project = Path(row["project"])
        record = records.get(project.name) if project.parent == deploy_root() / "drivers" else None
        row["deployed_sha"] = record.get("sha") if record else None
        head = _origin_main(Path(record["repo"])) if record and record.get("repo") else None
        row["update_available"] = bool(record and head and head != record.get("sha"))
    return {"state": "read", "drivers": rows}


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
                result["source"] = source(self.roots)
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
