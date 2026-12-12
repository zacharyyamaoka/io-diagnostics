"""PEP 0018 fix lane (2026-12-11, the independent verifier's gaps 1, 4 and 5):

1. An owner-free utility runs in robot_drivers' ONE runner stack (robot_drivers' own interpreter + ``launcher.compose(<repo>)``),
   exactly as the launcher runs owners, not ``<driver>/.venv/bin/python``: a deployed driver
   (~/.local/share/robot-drivers/drivers/<name>) need not carry an env of its own. NotInstalled only when the runner is missing.
4. set_id's new id reaches the owner-free argv (``--new-id``), and RobotDx's confirm token is bound to it.
5. The last-seen cache records which device the list was seen on; a row on another device says so ("last seen on <name>").

Fake machine as in tests/test_device_utilities_wire.py; the one test that uses the real runner (~/robot_drivers/.venv) runs a fake
``driver_moteus.ownerless`` from a tmp repo's src/ and skips where that env is not on the machine. Nothing opens a device.
"""

from __future__ import annotations

import json
import subprocess
import types
from pathlib import Path

import pytest
from test_device_utilities_wire import (HARDWARE_ID, actions_by_name, adapter_path, make_host, no_launcher,  # noqa: F401
                                        runtime)

from io_diagnostics import ownerless_run, utility_cache

RUNNER_SHIM = """#!/bin/sh
# robot_drivers' runner interpreter, faked: logs the argv after `-I -c <shim>` and prints one UtilityResult line
log="$(dirname "$0")/runner.log"
shift 3
printf '%s\\n' "$*" >> "$log"
dry=false
for arg in "$@"; do [ "$arg" = "--dry-run" ] && dry=true; done
printf '{"name":"x","ok":true,"message":"runner ran","dry_run":%s,"values":{}}\\n' "$dry"
"""

REAL_RUNNER = Path.home() / "robot_drivers" / ".venv" / "bin" / "python3"

FAKE_OWNERLESS = '''"""A stand-in driver_moteus.ownerless: one UtilityResult line naming what the runner stack gave it."""
import json, subprocess, sys
import robot_drivers.launcher as launcher
child = subprocess.run([sys.executable, "-c", "import driver_moteus; print(driver_moteus.__file__)"], capture_output=True, text=True)
dry = "--dry-run" in sys.argv
ok = "--refuse" not in sys.argv
print(json.dumps({"name": sys.argv[sys.argv.index("--utility") + 1], "ok": ok, "message": "fake ownerless", "dry_run": dry,
                  "values": {"argv": sys.argv[1:], "main": __name__, "file": __file__, "launcher": launcher.__file__,
                             "path0": sys.path[0], "child": child.stdout.strip()}}))
raise SystemExit(0 if ok else 2)
'''


@pytest.fixture
def fake_runner(tmp_path, monkeypatch):
    runner = tmp_path / "runner" / "python3"
    runner.parent.mkdir()
    runner.write_text(RUNNER_SHIM)
    runner.chmod(0o755)
    monkeypatch.setenv(ownerless_run.RUNNER_ENV, str(runner))
    return runner


def project_of(tmp_path: Path) -> Path:
    return tmp_path / "drivers" / "driver_moteus"


# ---------------------------------------------------------------------------------------------------- 1. the runner stack


def test_runner_python_default_and_env(monkeypatch, tmp_path):
    monkeypatch.delenv(ownerless_run.RUNNER_ENV, raising=False)
    assert ownerless_run.runner_python() == Path.home() / "robot_drivers" / ".venv" / "bin" / "python3"
    monkeypatch.setenv(ownerless_run.RUNNER_ENV, str(tmp_path / "py"))
    assert ownerless_run.runner_python() == tmp_path / "py"


def test_shim_composes_the_driver_and_runs_the_module_as_main():
    shim = ownerless_run.SHIM
    assert "from robot_drivers import launcher" in shim and "launcher.compose(" in shim
    assert "runpy.run_module(" in shim and 'run_name="__main__"' in shim and "alter_sys=True" in shim
    compile(shim, "<shim>", "exec")


def test_ownerless_runs_in_the_runner_stack_with_no_driver_env(tmp_path, runtime, no_launcher, fake_runner):  # noqa: F811
    """A deployed driver has no .venv/bin/python of its own: the owner-free utility still runs (the runner's interpreter)."""

    host = make_host(tmp_path)  # no driver env python at all
    project = project_of(tmp_path)
    assert not (project / ".venv" / "bin" / "python").exists()
    path = adapter_path(host)
    dry = host.act(path, "bus_snapshot", dry_run=True, human=False)
    assert dry["refused"] is None and dry["outcome"] == "ok", dry
    assert dry["argv"] == [str(fake_runner), "-I", "-c", ownerless_run.SHIM, str(project), "driver_moteus.ownerless",
                           "--device", HARDWARE_ID, "--utility", "bus_snapshot", "--dry-run"], dry["argv"]
    token = dry["action_result"]["confirm_token"]
    ran = host.act(path, "bus_snapshot", confirm=token, human=True)
    assert ran["refused"] is None and ran["outcome"] == "ok", ran
    assert ran.get("argv", dry["argv"][:-1]) == dry["argv"][:-1]
    calls = (fake_runner.parent / "runner.log").read_text().splitlines()
    assert calls[-1].split() == [str(project), "driver_moteus.ownerless", "--device", HARDWARE_ID, "--utility", "bus_snapshot"]


def test_ownerless_not_installed_only_when_the_runner_is_missing(tmp_path, runtime, no_launcher, monkeypatch):  # noqa: F811
    missing = tmp_path / "nowhere" / "python3"
    monkeypatch.setenv(ownerless_run.RUNNER_ENV, str(missing))
    host = make_host(tmp_path, shim=True)  # the driver HAS its own env python: irrelevant now
    dry = host.act(adapter_path(host), "bus_snapshot", dry_run=True, human=False)
    assert dry["refused"] == "NotInstalled", dry
    assert str(missing) in dry["message"] and ownerless_run.RUNNER_ENV in dry["message"]


@pytest.mark.skipif(not REAL_RUNNER.is_file(), reason="robot_drivers' runner env is not on this machine")
def test_real_runner_stack_imports_the_driver_from_its_src(tmp_path, runtime, no_launcher, monkeypatch):  # noqa: F811
    """The real ~/robot_drivers interpreter + launcher.compose(repo): the driver's src/ is first on sys.path, the module runs as
    __main__ with the argv after the module, and a refusal (exit 2) comes back as Refused."""

    monkeypatch.setenv(ownerless_run.RUNNER_ENV, str(REAL_RUNNER))
    host = make_host(tmp_path)
    path = adapter_path(host)
    package = project_of(tmp_path) / "src" / "driver_moteus"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "ownerless.py").write_text(FAKE_OWNERLESS)
    # the fixture's env is python3.12: a runner of another minor refuses (its compiled libraries would not load), as owners do
    mine = subprocess.run([str(REAL_RUNNER), "-I", "-c", "import sys; print(f'python{sys.version_info[0]}.{sys.version_info[1]}')"],
                          capture_output=True, text=True, check=True).stdout.strip()
    lib = project_of(tmp_path) / ".venv" / "lib"
    if mine != "python3.12":
        refused = host.act(path, "bus_snapshot", dry_run=True, human=False)
        assert refused["refused"] == "Refused" and "python3.12" in refused["message"], refused
    (lib / "python3.12").rename(lib / mine)
    dry = host.act(path, "bus_snapshot", dry_run=True, human=False)
    assert dry["refused"] is None and dry["outcome"] == "ok", dry
    values = dry["action_result"]["values"]
    assert values["main"] == "__main__" and values["file"] == str(package / "ownerless.py")
    assert values["argv"] == ["--device", HARDWARE_ID, "--utility", "bus_snapshot", "--dry-run"]
    assert values["path0"] == str(project_of(tmp_path) / "src"), "compose puts the driver's src in front"
    assert values["child"] == str(package / "__init__.py"), "a child step (sys.executable -m <driver module>) finds the driver too"
    assert values["launcher"].startswith(str(Path.home() / "robot_drivers")), "robot_drivers is the runner's own"


# ---------------------------------------------------------------------------------------------------- 4. set_id's --new-id

SET_ID_ON_ADAPTER = '''
[[driver.utility]]
name = "renumber"
title = "Set CAN id…"
summary = "give one board a new CAN id (adapter-scoped stand-in for set_id)"
side_effect = "changes"
needs_owner = false
contract = "can_bus"
module = "driver_moteus.ownerless"
'''


def test_new_id_reaches_the_ownerless_argv_and_binds_the_token(tmp_path, runtime, no_launcher, fake_runner):  # noqa: F811
    host = make_host(tmp_path)
    toml = project_of(tmp_path) / "robot-driver.toml"
    toml.write_text(toml.read_text() + SET_ID_ON_ADAPTER)
    from io_facts import registry  # noqa: PLC0415

    host.device_registry = registry.Registry([project_of(tmp_path).parent / "*"])
    assert host.device_registry.latest(wait_s=10)["state"] == "read"
    path = adapter_path(host)
    assert "renumber" in actions_by_name(host.node(path))
    dry = host.act(path, "renumber", dry_run=True, human=False, new_id=7)
    assert dry["refused"] is None and dry["outcome"] == "ok", dry
    argv = dry["argv"]
    assert argv[argv.index("--new-id") + 1] == "7" and argv[-1] == "--dry-run"
    token = dry["action_result"]["confirm_token"]
    other = host.act(path, "renumber", confirm=token, human=True, new_id=8)
    assert other["refused"] == "NoDryRun", "the token is for new id 7, not 8"
    dry = host.act(path, "renumber", dry_run=True, human=False, new_id=7)
    ran = host.act(path, "renumber", confirm=dry["action_result"]["confirm_token"], human=True, new_id=7)
    assert ran["refused"] is None and ran["outcome"] == "ok", ran
    last = (fake_runner.parent / "runner.log").read_text().splitlines()[-1].split()
    assert last[last.index("--new-id") + 1] == "7" and "--dry-run" not in last


# ---------------------------------------------------------------------------------------------------- 5. last seen ON which device


def test_cache_records_where_it_was_seen(tmp_path):
    utility_cache.save(tmp_path, "driver_moteus", "0.3.0", "usb:1209:2323:DEADBEEF", {"can_bus": []}, name="fdcanusb DEADBEEF",
                       now=0.0)
    data = utility_cache.load(tmp_path, "driver_moteus", "0.3.0")
    assert data["seen_on"] == {"device": "usb:1209:2323:DEADBEEF", "name": "fdcanusb DEADBEEF", "time": "1970-01-01T00:00:00Z"}


def cached_list() -> dict:
    return {"can_bus": [{"name": "check_comms", "title": "Check comms (live)", "summary": "", "side_effect": "query"}]}


def test_cached_row_on_another_device_says_where(tmp_path, runtime, no_launcher):  # noqa: F811
    host = make_host(tmp_path)
    utility_cache.save(tmp_path / "state", "driver_moteus", "0.3.0", "usb:1209:2323:DEADBEEF", cached_list(), name="fdcanusb DEADBEEF")
    actions = actions_by_name(host.node(adapter_path(host)))
    seen = actions["check_comms"]["seen_on"]
    assert actions["check_comms"]["source"] == "cached"
    assert seen["here"] is False and seen["name"] == "fdcanusb DEADBEEF" and seen["device"] == "usb:1209:2323:DEADBEEF"
    assert seen["time"]
    assert "seen_on" not in actions["bus_snapshot"], "only a last-seen item says where it was seen"


def test_cached_row_on_this_device_is_here(tmp_path, runtime, no_launcher):  # noqa: F811
    host = make_host(tmp_path)
    # the key with the port (the claim's) and without it (launcher.device_name's) are the same device
    utility_cache.save(tmp_path / "state", "driver_moteus", "0.3.0", HARDWARE_ID + "@1-3", cached_list(), name="fdcanusb")
    assert actions_by_name(host.node(adapter_path(host)))["check_comms"]["seen_on"]["here"] is True


def test_cache_from_an_old_file_without_seen_on(tmp_path, runtime, no_launcher):  # noqa: F811
    host = make_host(tmp_path)
    path = utility_cache.save(tmp_path / "state", "driver_moteus", "0.3.0", "usb:1209:2323:DEADBEEF", cached_list())
    data = json.loads(path.read_text())
    data.pop("seen_on", None)
    path.write_text(json.dumps(data))
    seen = actions_by_name(host.node(adapter_path(host)))["check_comms"]["seen_on"]
    assert seen["here"] is False and seen["device"] == "usb:1209:2323:DEADBEEF" and seen["name"] == "DEADBEEF"


def test_caching_an_owners_list_records_the_device_row_name(tmp_path, runtime, no_launcher):  # noqa: F811
    host = make_host(tmp_path)
    path = adapter_path(host)
    job = types.SimpleNamespace(device={"id": "__none__"}, device_path=path)
    host._cache_utilities(job, [{"path": "", "contract": "can_bus", "utilities": cached_list()["can_bus"]}])
    data = utility_cache.load(tmp_path / "state", "driver_moteus", "0.3.0")
    assert data is not None, "the owner's list was cached"
    assert data["seen_on"]["name"] == host.view().merged.entities[path].name
    assert data["seen_on"]["device"].split("@")[0] == HARDWARE_ID, "the claim's key (its port after @)"


def test_ownerless_real_run_needs_robotdxs_own_unspent_token(tmp_path, runtime, no_launcher, fake_runner):  # noqa: F811
    """An owner-free real run skips the driver's own confirm, so RobotDx's dry-run token is the only gate: a forged token and a
    spent one are both refused NoDryRun, and neither reaches the runner (restores the red commit's dropped coverage)."""

    host = make_host(tmp_path)
    path = adapter_path(host)
    log = fake_runner.parent / "runner.log"
    forged = host.act(path, "bus_snapshot", confirm="robotdx-made-up", human=True)
    assert forged["refused"] == "NoDryRun", forged
    assert not log.exists() or not log.read_text().strip(), "a forged token runs nothing"
    token = host.act(path, "bus_snapshot", dry_run=True, human=False)["action_result"]["confirm_token"]
    assert host.act(path, "bus_snapshot", confirm=token, human=True)["refused"] is None
    runs = len(log.read_text().splitlines())
    spent = host.act(path, "bus_snapshot", confirm=token, human=True)
    assert spent["refused"] == "NoDryRun", spent
    assert len(log.read_text().splitlines()) == runs, "a spent token runs nothing"


def test_seen_on_name_says_which_device_when_the_row_name_does_not():
    """Two fdcanusbs are both rows named 'fdcanusb': the chip must say which one the list was seen on (verifier, 2026-12-11)."""

    seen = utility_cache.seen_on({"seen_on": {"device": "usb:1209:2323:272813EF@1-3", "name": "fdcanusb", "time": "t"}})
    assert seen["name"] == "fdcanusb 272813EF"
    seen = utility_cache.seen_on({"seen_on": {"device": "usb:1209:2323:272813EF@1-3", "name": "fdcanusb 272813EF", "time": "t"}})
    assert seen["name"] == "fdcanusb 272813EF", "never twice"
    seen = utility_cache.seen_on({"seen_on": {"device": "usb:3564:fef4@1-2", "name": "Tiny 4K", "time": "t"}})
    assert seen["name"] == "Tiny 4K", "no serial: the row name alone"
