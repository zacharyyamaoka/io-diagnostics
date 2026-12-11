"""The driver registry: every driver package registered under the entry-point group ``robotparts.drivers`` and the device
patterns it claims (its ``discovery.MATCHES``, robot_msgs ``DeviceAddress`` values as ``address_key`` strings), and the
matcher that says which device a pattern claims. The Linux modalias pattern: a driver lists ids, devices get matched.

Stdlib only, and it imports no driver: the host never loads a driver's dependencies (robot_msgs, moteus, the SDKs). Each
project is read by ``registry_probe.py`` run by the project's OWN interpreter (``<project>/.venv/bin/python -I``), which
lists the group's entry points installed in that env and reads ``MATCHES`` there. Importing a ``discovery`` module opens
nothing (each driver's discovery is passive by its own contract: sysfs files only).

WHY each driver's own env, not one shared env (docs/peps/0013-a-developer-view-of-the-driver-registry-and.md): no env on
this machine has every driver installed; each driver repo has its own (``uv run --project /home/bam/driver_<name>``, as
plugins.d runs them). WHY the env's python and not ``uv run``: ``uv run`` may sync, which writes the disk under a powered
arm; a missing ``.venv`` is a fact the page shows ("not installed"), never a reason to build one.

WHY a matcher here and not robot_msgs' ``matches``: the host is stdlib-only. It mirrors robot_msgs ``parse_address_key`` /
``matches`` (same transport; every field the pattern sets equals the found one's; None is a wildcard), and
tests/test_developer_view.py checks it against robot_msgs itself in a driver's env.
"""

from __future__ import annotations

import glob
import json
import os
import subprocess
import threading
import time
import tomllib
from collections.abc import Iterable, Sequence
from pathlib import Path

GROUP = "robotparts.drivers"
PROBE = Path(__file__).with_name("registry_probe.py")
PROBE_TIMEOUT_S = 30.0
# WHY these: Zach's driver repos live beside each other in his home (driver_moteus, driver_realsense, ...); a worktree of one
# (driver_moteus-foc, a `.git` FILE) is a copy of a driver, not another driver, and is skipped
DEFAULT_ROOTS = (Path.home() / "driver_*",)
ROOTS_ENV = "IO_DIAGNOSTICS_DRIVER_ROOTS"  # os.pathsep-separated globs or folders, in place of DEFAULT_ROOTS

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


def declared_drivers(project: Path) -> list[dict]:
    """The drivers a project's ``pyproject.toml`` registers under the group (read statically: nothing runs)."""

    try:
        data = tomllib.loads((Path(project) / "pyproject.toml").read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return []
    meta = data.get("project", {})
    group = meta.get("entry-points", {}).get(GROUP, {})
    return [{"name": name, "module": str(value).split(":")[0], "project": str(project), "version": meta.get("version")}
            for name, value in sorted(group.items())]


def find_driver_projects(roots: Iterable[Path | str]) -> list[Path]:
    """Main checkouts (a ``.git`` folder, or none) under ``roots`` (folders or globs) that register a driver; sorted, unique."""

    found: dict[str, Path] = {}
    for root in roots:
        for match in sorted(glob.glob(os.fspath(root))) or ([] if any(ch in os.fspath(root) for ch in "*?[") else [os.fspath(root)]):
            project = Path(match)
            if not (project / "pyproject.toml").is_file() or (project / ".git").is_file():
                continue
            if declared_drivers(project):
                found.setdefault(str(project.resolve()), project)
    return [found[key] for key in sorted(found)]


def env_python(project: Path) -> Path | None:
    python = Path(project) / ".venv" / "bin" / "python"
    return python if python.exists() else None


def probe(python: str | os.PathLike, *, extra_path: Sequence[os.PathLike] = (), timeout_s: float = PROBE_TIMEOUT_S) -> list[dict]:
    """``[{name, module, patterns, strings, error}]`` for every driver registered in ``python``'s environment."""

    command = [os.fspath(python), "-I", os.fspath(PROBE), *(arg for path in extra_path for arg in ("--path", os.fspath(path)))]
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout_s,
                          cwd=os.path.dirname(os.fspath(python)) or None)
    if done.returncode != 0:
        raise RuntimeError((done.stderr.strip().splitlines() or [f"exit {done.returncode}"])[-1])
    return json.loads(done.stdout)


def read_projects(projects: Iterable[Path], *, run=probe) -> dict:
    """The registry: one row per (project, driver name), each from its project's own env."""

    drivers = []
    for project in projects:
        declared = declared_drivers(project)
        python = env_python(project)
        if python is None:
            drivers += [{**item, "env": None, "patterns": [], "strings": {},
                         "error": f"not installed: no .venv in {project} (uv sync there builds it)"} for item in declared]
            continue
        try:
            installed = {item["name"]: item for item in run(python)}
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            drivers += [{**item, "env": str(python.parent.parent), "patterns": [], "strings": {},
                         "error": f"its env could not be read: {error}"} for item in declared]
            continue
        for item in declared:
            got = installed.get(item["name"])
            error = None if got else f"declared in pyproject.toml but not registered in {python.parent.parent} (uv sync there)"
            if got and got.get("error"):
                error = got["error"]
            drivers.append({**item, "env": str(python.parent.parent), "patterns": (got or {}).get("patterns", []),
                            "strings": (got or {}).get("strings", {}), "error": error})
    return {"state": "read", "drivers": drivers}


class Registry:
    """The registry, read once in a background thread and again when a project's files change; a page never waits on it."""

    def __init__(self, roots: Sequence[Path] | None = None, *, run=probe):
        self.roots = list(roots) if roots is not None else roots_from_env()
        self.run = run
        self._lock = threading.Lock()
        self._result: dict = {"state": "reading", "drivers": []}
        self._stamp: tuple | None = None
        self._thread: threading.Thread | None = None
        self.read_at: float | None = None

    def _fingerprint(self, projects: list[Path]) -> tuple:
        stamps = []
        for project in projects:
            for name in ("pyproject.toml", "uv.lock", ".venv/pyvenv.cfg"):
                try:
                    stamps.append((str(project), name, (project / name).stat().st_mtime))
                except OSError:
                    stamps.append((str(project), name, None))
        return tuple(stamps)

    def _read(self) -> None:
        try:
            projects = find_driver_projects(self.roots)
            stamp = self._fingerprint(projects)
            if stamp != self._stamp:
                result = read_projects(projects, run=self.run)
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
