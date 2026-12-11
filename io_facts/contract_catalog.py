"""The contract catalog: robot_drivers' generated ``contracts.json`` (schema ``robot-drivers-contracts/1``), read as a data file.

Every robot_drivers contract (servo, can_bus, camera/rgb, ...) with its page (``contract-page/0``) and its standard utilities.
RobotDx draws a device's page from it before any owner runs (io_diagnostics/device_page.py) and offers the contract's standard
utilities from it (io_diagnostics/device_utilities.py).

WHY a data file read with ``json`` and not ``import robot_drivers`` or a probe subprocess (docs/peps/0015; build contract v1,
2026-12-11): RobotDx imports no driver and runs no process to read the registry. The file in the driver's own ``.venv`` is
exactly the robot_drivers version that driver pins; the ~/robot_drivers checkout is the fallback while a driver's pin predates
the file (``"source": "robot_drivers_checkout"``).

Stdlib only.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

CATALOG = "contracts.json"
SCHEMA = "robot-drivers-contracts/1"
HOME_ENV = "IO_DIAGNOSTICS_ROBOT_DRIVERS"  # the robot_drivers checkout; default ~/robot_drivers
DRIVER_ENV = "driver_env"
CHECKOUT = "robot_drivers_checkout"

_lock = threading.Lock()
_cache: dict[str, tuple[tuple, dict]] = {}  # path -> ((mtime_ns, size), parsed result)


def robot_drivers_home() -> Path:
    return Path(os.environ.get(HOME_ENV) or Path.home() / "robot_drivers").expanduser()


def _python_version(path: Path) -> tuple:
    folder = path.parts[-4]  # .../lib/python3.N/site-packages/robot_drivers/contracts.json
    minor = folder.removeprefix("python3.")
    return (int(minor) if minor.isdigit() else -1, folder)


def _env_paths(project: Path) -> list[Path]:
    site = project / ".venv" / "lib"
    # WHY by number: as text python3.9 sorts after python3.13; the newest python's copy is the env's live one
    found = sorted(site.glob(f"python3.*/site-packages/robot_drivers/{CATALOG}"), key=_python_version, reverse=True)
    return [path for path in found if path.is_file()]


def _checkout_path() -> Path:
    return robot_drivers_home() / "src" / "robot_drivers" / CATALOG


def catalog_paths(project: Path) -> list[Path]:
    """Where ``project``'s catalog may be, in order: its driver env's copy(ies), then the robot_drivers checkout's."""

    return [*_env_paths(Path(project)), _checkout_path()]


def _missing() -> dict:
    return {"state": "missing", "path": None, "source": None, "contracts": {}, "error": None, "version": None}


def _parse(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return {"state": "error", "contracts": {}, "error": f"{CATALOG} not read: {error}", "version": None}
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        schema = data.get("schema") if isinstance(data, dict) else None
        return {"state": "error", "contracts": {}, "error": f"{CATALOG} has schema {schema!r}, not {SCHEMA!r}", "version": None}
    contracts = data.get("contracts")
    contracts = {key: value for key, value in contracts.items() if isinstance(value, dict)} if isinstance(contracts, dict) else {}
    version = (data.get("robot_drivers") or {}).get("version") if isinstance(data.get("robot_drivers"), dict) else None
    return {"state": "read", "contracts": contracts, "error": None, "version": version}


def load(project: Path) -> dict:
    """``{"state": "read"|"missing"|"error", "path", "source": "driver_env"|"robot_drivers_checkout"|None, "contracts", "error",
    "version"}`` for ``project`` (a driver repo). A missing catalog is a state, never an exception. Cached on path + mtime + size."""

    project = Path(project)
    env = _env_paths(project)
    for path, source in [*((path, DRIVER_ENV) for path in env), (_checkout_path(), CHECKOUT)]:
        try:
            stat = path.stat()
        except OSError:
            continue
        key = str(path)
        with _lock:
            hit = _cache.get(key)
        stamp = (stat.st_mtime_ns, stat.st_size)  # WHY size too: a rewrite inside one mtime tick is still seen
        if hit is None or hit[0] != stamp:
            hit = (stamp, _parse(path))
            with _lock:
                _cache[key] = hit
        return {"state": hit[1]["state"], "path": key, "source": source, "contracts": hit[1]["contracts"],
                "error": hit[1]["error"], "version": hit[1]["version"]}
    return _missing()


def contract(project: Path, key: str) -> dict | None:
    """One contract's entry (``{"key", "part_type", "kind", "page", "utilities"}``), or None when unknown or no catalog."""

    return load(project)["contracts"].get(key)
