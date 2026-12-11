"""Lane E (device pages before any owner): the contract catalog RobotDx reads as a data file, never by importing robot_drivers.

The catalog is robot_drivers' generated ``contracts.json`` (schema ``robot-drivers-contracts/1``). It is read from the driver's
own env first (the exact robot_drivers version the driver pins), else from the ~/robot_drivers checkout."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from io_facts import contract_catalog

ROOT = Path(__file__).resolve().parents[1]

CATALOG = {
    "schema": "robot-drivers-contracts/1",
    "robot_drivers": {"version": "0.1.0"},
    "contracts": {
        "servo": {"key": "servo", "part_type": "servo", "kind": "",
                  "page": {"schema": "contract-page/0", "title": "Servo", "sections": []},
                  "utilities": [{"name": "check_comms", "title": "Check communication", "summary": "read it once", "side_effect": "query"},
                                {"name": "reset", "title": "Reset…", "summary": "restart it", "side_effect": "interrupts"},
                                {"name": "identify", "title": "Identify (wiggle)", "summary": "wiggle it", "side_effect": "moves"}]},
        "can_bus": {"key": "can_bus", "part_type": "can_bus", "kind": "",
                    "page": {"schema": "contract-page/0", "title": "CAN bus", "sections": []},
                    "utilities": [{"name": "check_comms", "title": "Check communication", "summary": "scan it", "side_effect": "query"}]},
        "gripper": {"key": "gripper", "part_type": "gripper", "kind": "", "page": None, "utilities": []},
    },
}


def write_catalog(path: Path, data: dict | None = None, *, version: str = "0.1.0") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.loads(json.dumps(data or CATALOG))
    payload["robot_drivers"]["version"] = version
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def env_catalog(project: Path) -> Path:
    return project / ".venv" / "lib" / "python3.13" / "site-packages" / "robot_drivers" / contract_catalog.CATALOG


def checkout_catalog(home: Path) -> Path:
    return home / "src" / "robot_drivers" / contract_catalog.CATALOG


@pytest.fixture
def drivers_home(tmp_path, monkeypatch):
    home = tmp_path / "robot_drivers"
    monkeypatch.setenv(contract_catalog.HOME_ENV, str(home))
    return home


def test_catalog_prefers_driver_env_then_checkout(tmp_path, drivers_home):
    project = tmp_path / "driver_moteus"
    project.mkdir()
    write_catalog(checkout_catalog(drivers_home), version="9.9.9")

    fallback = contract_catalog.load(project)
    assert fallback["state"] == "read"
    assert fallback["source"] == "robot_drivers_checkout"
    assert fallback["path"] == str(checkout_catalog(drivers_home))
    assert set(fallback["contracts"]) == {"servo", "can_bus", "gripper"}
    assert fallback["error"] is None

    write_catalog(env_catalog(project), version="0.1.0")
    paths = contract_catalog.catalog_paths(project)
    assert paths[0] == env_catalog(project), "the driver's own env comes first"
    assert paths[-1] == checkout_catalog(drivers_home), "the checkout is the fallback"

    chosen = contract_catalog.load(project)
    assert chosen["source"] == "driver_env"
    assert chosen["path"] == str(env_catalog(project))
    assert chosen["version"] == "0.1.0"
    assert contract_catalog.contract(project, "servo")["page"]["title"] == "Servo"
    assert contract_catalog.contract(project, "nope") is None


def test_catalog_missing_is_a_state_not_an_error(tmp_path, drivers_home):
    project = tmp_path / "driver_obsbot"
    project.mkdir()
    missing = contract_catalog.load(project)
    assert missing == {"state": "missing", "path": None, "source": None, "contracts": {}, "error": None, "version": None}
    assert contract_catalog.contract(project, "servo") is None

    broken = checkout_catalog(drivers_home)
    broken.parent.mkdir(parents=True)
    broken.write_text("{not json", encoding="utf-8")
    error = contract_catalog.load(project)
    assert error["state"] == "error" and error["contracts"] == {} and error["error"]
    assert error["path"] == str(broken)

    write_catalog(broken, {**CATALOG, "schema": "something-else/9"})
    wrong = contract_catalog.load(project)
    assert wrong["state"] == "error" and "schema" in wrong["error"]


def test_catalog_reread_when_file_changes(tmp_path, drivers_home):
    project = tmp_path / "driver_x"
    project.mkdir()
    path = write_catalog(checkout_catalog(drivers_home))
    assert "gripper" in contract_catalog.load(project)["contracts"]
    smaller = json.loads(json.dumps(CATALOG))
    del smaller["contracts"]["gripper"]
    path.write_text(json.dumps(smaller), encoding="utf-8")
    import os
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000))
    assert "gripper" not in contract_catalog.load(project)["contracts"]


NEW_MODULES = ["io_facts/contract_catalog.py", "io_diagnostics/device_page.py", "io_diagnostics/device_utilities.py",
               "io_diagnostics/utility_cache.py", "io_diagnostics/launcher.py"]


@pytest.mark.parametrize("relative", NEW_MODULES)
def test_modules_are_stdlib_only(relative):
    """WHY: RobotDx imports no driver and no robot_* package (PEP 0015); these modules read data files and call a CLI."""

    source = ROOT / relative
    tree = ast.parse(source.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            imported.add(node.module.split(".")[0])
    allowed = set(sys.stdlib_module_names) | {"__future__", "io_facts", "io_diagnostics"}
    assert imported <= allowed, imported - allowed
    module = relative[:-3].replace("/", ".")
    probe = ("import sys, importlib; importlib.import_module(%r); "
             "bad = sorted(m for m in sys.modules if m.split('.')[0].startswith('robot_') or m.split('.')[0].startswith('driver_')); "
             "print(bad); sys.exit(1 if bad else 0)") % module
    done = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r}); {probe}"],
                          capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stdout + done.stderr
