"""Lane F (RobotDx device pages and utilities, build contract v1 §2 / §4): the wiring of lane E's pieces into the host.

Zach approved on 2026-12-11 ("Ok I completley agree, please dispatch sub agents to build this all out"): RobotDx shows a device's page
from its contract BEFORE any owner runs; its Utilities are the contract's standard ones + the running driver's live list (cached per
driver + version; greyed with "Start owner" when the owner is down) + the registry's owner-free utilities + the host's own; pressing a
utility with no owner is launcher.ensure, then the run.

Everything here is a fake machine: a tmp driver repo (robot-driver.toml + a contracts.json in its .venv), FakeOs's skeleton with one
fdcanusb, a fake ``robot-drivers`` launcher script, a fake ``.venv/bin/python`` shim and a stdlib stand-in plugin
(tests/fixtures/device-utilities-wire). The two tests that read a real like_keras owner start tests/fixtures/plugins-component/fake_owner.py
(an ideal bus and two ideal servos: nothing is opened) and skip where its env is not on the machine.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest
from test_host_support import ROOT, FakeOs, SetClock, standard_skeleton, usb_device

from io_diagnostics import launcher, utility_cache
from io_diagnostics.host import Host
from io_facts import registry

FIXTURE = ROOT / "tests" / "fixtures" / "device-utilities-wire"
FAKE_OWNER_DIR = ROOT / "tests" / "fixtures" / "plugins-component"
HARDWARE_ID = "usb:1209:2323:272813EF"
KEY = "usb:1209:2323:272813EF@1-3"

PAGE = {"schema": "contract-page/0", "title": "CAN-FD bus", "sections": [
    {"title": "State", "panels": [{"kind": "values", "title": "Bus", "source": "state", "side_effect": "none",
                                    "fields": [{"path": "state", "unit": "", "label": "state"}]}]}]}
SERVO_PAGE = {"schema": "contract-page/0", "title": "Servo", "sections": [
    {"title": "State", "panels": [{"kind": "values", "title": "Now", "source": "state", "side_effect": "none",
                                    "fields": [{"path": "position", "unit": "rad", "label": "position"}]}]}]}


def utility(name: str, title: str, side_effect: str) -> dict:
    return {"name": name, "title": title, "summary": f"{title.lower()} (catalog)", "side_effect": side_effect}


STANDARD = [utility("check_comms", "Check communication", "query"), utility("reset", "Reset…", "interrupts"),
            utility("identify", "Identify", "query")]
CATALOG = {"schema": "robot-drivers-contracts/1", "robot_drivers": {"version": "0.1.0"}, "contracts": {
    "can_bus": {"key": "can_bus", "part_type": "can_bus", "kind": "", "page": PAGE, "utilities": STANDARD},
    "servo": {"key": "servo", "part_type": "servo", "kind": "", "page": SERVO_PAGE, "utilities": STANDARD},
    "conveyor": {"key": "conveyor", "part_type": "conveyor", "kind": "", "page": None, "utilities": STANDARD[:1]},
    "gripper": {"key": "gripper", "part_type": "gripper", "kind": "", "page": None, "utilities": STANDARD[:1]}}}

DRIVER_TOML = """schema = "robot-driver/2"

[[driver]]
name = "driver_moteus"
part_types = ["servo"]

[[driver.match]]
key = "usb:1209:2323"
manufacturer = "mjbots"
product = "fdcanusb"
contract = "can_bus"
children = ["servo", "conveyor"]

[[driver.utility]]
name = "bus_snapshot"
title = "Bus snapshot"
summary = "read the adapter's counters without its owner"
side_effect = "query"
needs_owner = false
contract = "can_bus"
module = "driver_moteus.ownerless"

[[driver.utility]]
name = "set_id"
title = "Set CAN id…"
summary = "give one board a new CAN id"
side_effect = "changes"
needs_owner = false
exclusive = true
contract = "servo"
module = "driver_moteus.ownerless"

[[driver.utility]]
name = "check_firmware"
title = "Check firmware"
summary = "compare every board's firmware with the latest"
side_effect = "query"
needs_owner = false
module = "driver_moteus.ownerless"
"""

SHIM = """#!/bin/sh
# a driver env's python, faked: one UtilityResult line naming the argv it got (tests/test_device_utilities_wire.py)
log="$(dirname "$0")/../../calls.log"
printf '%s\\n' "$*" >> "$log"
dry=false
for arg in "$@"; do [ "$arg" = "--dry-run" ] && dry=true; done
printf '{"name":"x","ok":true,"message":"shim ran: %s","dry_run":%s,"values":{}}\\n' "$*" "$dry"
"""

LAUNCHER = """#!/bin/sh
# lk, faked: `start --help` exits 0; `start <device> --timeout S` logs and prints its JSON last line (like_keras A79)
log="$(dirname "$0")/launch.log"
if [ "$2" = "--help" ]; then exit 0; fi
printf '%s\\n' "$1 $2" >> "$log"
echo "starting $2"
printf '{"device":"%s","name":"%s","state":"started","address":"unix:/nowhere/like_keras/%s.sock","pid":1,"unit":null,"started_by":"lk start","why":null}\\n' "$2" "$2" "$2"
"""


def fdcanusb() -> dict:
    return {**usb_device("1-3", "1209", "2323", "272813EF", label="fdcanusb"), "vendor": "mjbots"}


def driver_repo(root: Path, *, shim: bool = False) -> Path:
    project = root / "drivers" / "driver_moteus"
    site = project / ".venv" / "lib" / "python3.12" / "site-packages" / "robot_drivers"
    site.mkdir(parents=True)
    (project / "pyproject.toml").write_text('[project]\nname = "driver_moteus"\nversion = "0.3.0"\n')
    (project / "robot-driver.toml").write_text(DRIVER_TOML)
    (site / "contracts.json").write_text(json.dumps(CATALOG))
    if shim:
        python = project / ".venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text(SHIM)
        python.chmod(0o755)
    return project


@pytest.fixture
def runtime(monkeypatch):
    # WHY a short folder: AF_UNIX paths are capped at 108 bytes and pytest's tmp_path is deep
    folder = Path(tempfile.mkdtemp(prefix="rdxw-"))
    (folder / "like_keras").mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(folder))
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def no_launcher(tmp_path, monkeypatch):
    launcher.clear_cache()
    monkeypatch.setenv(launcher.BIN_ENV, str(tmp_path / "nowhere" / "lk"))
    yield
    launcher.clear_cache()


@pytest.fixture
def fake_launcher(tmp_path, monkeypatch):
    launcher.clear_cache()
    binary = tmp_path / "launcher" / "lk"
    binary.parent.mkdir()
    binary.write_text(LAUNCHER)
    binary.chmod(0o755)
    monkeypatch.setenv(launcher.BIN_ENV, str(binary))
    yield binary.parent / "launch.log"
    launcher.clear_cache()


def make_host(tmp_path: Path, *, plugins: bool = False, shim: bool = False, monkeypatch=None) -> Host:
    project = driver_repo(tmp_path, shim=shim)
    if monkeypatch is not None:
        monkeypatch.setenv(registry.ROOTS_ENV, str(project.parent / "*"))
    plugins_dir = tmp_path / "plugins.d"
    plugins_dir.mkdir()
    if plugins:
        shutil.copy(FIXTURE / "wire_owner.toml", plugins_dir / "wire_owner.toml")
        text = (plugins_dir / "wire_owner.toml").read_text().replace("{here}", str(FIXTURE))
        (plugins_dir / "wire_owner.toml").write_text(text)
    host = Host(plugins_dir=plugins_dir, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton(fdcanusb())),
                plugin_env={"WIRE_LOG": str(tmp_path / "wire.log")})
    host.device_registry = registry.Registry([project.parent / "*"])
    assert host.device_registry.latest(wait_s=10)["state"] == "read"
    host.utility_cache_dir = tmp_path / "state"
    host.run_all_once()
    return host


def adapter_path(host: Host) -> str:
    return next(path for path, entity in host.view().merged.entities.items() if entity.hardware_id == HARDWARE_ID)


def actions_by_name(node: dict) -> dict:
    return {action["name"]: action for action in node["actions"]}


# ---------------------------------------------------------------------------------------------------- the page before any owner


def test_page_from_registry_when_no_owner(tmp_path, runtime, no_launcher):
    host = make_host(tmp_path)
    node = host.node(adapter_path(host))
    page = node["contract_page"]
    assert page is not None, "a plugged fdcanusb claimed by a registry match with a contract has a page before any owner runs"
    assert page["source"] == "registry" and page["id"] == page["contract"] == "can_bus"
    assert page["page"] == PAGE and page["problem"] == "" and page["value"] is None
    assert page["owner_state"] == "down" and page["children"] == ["servo", "conveyor"]
    assert page["catalog"].endswith("site-packages/robot_drivers/contracts.json")


def test_registry_rows_carry_contract_children_version_and_catalog(tmp_path):
    project = driver_repo(tmp_path)
    [row] = registry.declared_drivers(project)
    assert row["matches"][0]["contract"] == "can_bus" and row["matches"][0]["children"] == ["servo", "conveyor"]
    by_name = {item["name"]: item for item in row["utilities"]}
    assert by_name["set_id"]["exclusive"] is True and by_name["set_id"]["contract"] == "servo"
    assert by_name["set_id"]["module"] == "driver_moteus.ownerless" and by_name["set_id"]["needs_owner"] is False
    assert by_name["check_firmware"]["contract"] is None and by_name["bus_snapshot"]["exclusive"] is False
    assert row["version"] == "0.3.0", "no git: pyproject's version alone"
    assert row["catalog"]["state"] == "read" and row["catalog"]["source"] == "driver_env"
    assert set(row["catalog"]) == {"state", "path", "source"}, "the row names the catalog, never carries it"


# ---------------------------------------------------------------------------------------------------- the merged utilities


def test_actions_merge_four_sources(tmp_path, runtime, no_launcher):
    host = make_host(tmp_path)
    path = adapter_path(host)
    actions = actions_by_name(host.node(path))
    # the contract's standard list (no live or cached list yet), greyed: no owner and no launcher
    for name in ("check_comms", "reset", "identify"):
        assert actions[name]["source"] == "standard", actions[name]
        assert actions[name]["owner_state"] == "down" and actions[name]["state"] == "blocked"
        assert actions[name]["reason"].startswith("blocked: no owner answers and no launcher yet")
    # the registry's owner-free ones for this row's contract (can_bus), and contract-less ones (every contract of the driver)
    assert actions["bus_snapshot"]["source"] == "ownerless" and actions["bus_snapshot"]["state"] == "ready"
    assert actions["check_firmware"]["source"] == "ownerless"
    assert "set_id" not in actions, "a servo-scoped owner-free utility is offered on the board rows, not the adapter's"
    # the host's own, with the owner's reset hiding the host's
    assert actions["reset_port"]["source"] == "host" and actions["start_owner"]["source"] == "host"
    assert actions["start_owner"]["state"] == "blocked", "no launcher: nothing can start the owner"
    assert actions["reset"]["source"] == "standard"

    # an owner's live list seen earlier for this driver + version: that list wins, and a standard name missing from it drops
    utility_cache.save(tmp_path / "state", "driver_moteus", "0.3.0", HARDWARE_ID,
                       {"can_bus": [{"name": "check_comms", "title": "Check comms (live)", "summary": "", "side_effect": "query"},
                                    {"name": "reset", "title": "Reset… (live)", "summary": "", "side_effect": "interrupts"}]})
    actions = actions_by_name(host.node(path))
    assert actions["check_comms"]["source"] == "cached" and actions["check_comms"]["title"] == "Check comms (live)"
    assert actions["check_comms"]["description"] == "check communication (catalog)", "a blank live field falls back to the catalog's"
    assert "identify" not in actions, "the owner's list is the list"
    sources = {action["source"] for action in actions.values()}
    assert {"cached", "ownerless", "host"} <= sources


def test_owner_down_with_a_launcher_is_ready_and_starts_owner(tmp_path, runtime, fake_launcher):
    host = make_host(tmp_path)
    actions = actions_by_name(host.node(adapter_path(host)))
    assert actions["check_comms"]["state"] == "ready" and actions["check_comms"]["starts_owner"] is True
    assert actions["start_owner"]["state"] == "ready"
    pre = {item["check"]: item for item in actions["start_owner"]["preconditions"]}
    assert pre["launcher_available"]["state"] == "pass"


# ---------------------------------------------------------------------------------------------------- pressing with no owner


def test_press_with_no_owner_calls_ensure_then_runs(tmp_path, runtime, fake_launcher, monkeypatch):
    host = make_host(tmp_path, plugins=True)
    path = adapter_path(host)
    dry = host.act(path, "check_comms", dry_run=True, human=False)
    assert dry["refused"] is None and dry["outcome"] == "ok", dry
    assert dry["will_start_owner"] is True and dry["dry_run"] is True
    assert not fake_launcher.exists(), "a dry run never starts an owner"
    token = (dry["action_result"] or {}).get("confirm_token")
    assert token, "the dry run gives RobotDx's own confirm token"

    ran = host.act(path, "check_comms", confirm=token, human=True)
    assert ran["refused"] is None, ran
    assert fake_launcher.read_text().split() == ["start", KEY], "the confirmed run starts the owner first"
    acts = [json.loads(line) for line in (tmp_path / "wire.log").read_text().splitlines()]
    act = [line for line in acts if line["verb"] == "act"]
    assert len(act) == 1 and "--dry-run" not in act[0]["argv"], act
    assert act[0]["argv"][act[0]["argv"].index("--action") + 1] == "check_comms"
    assert "--path" in act[0]["argv"], "the subscriber learns which row (component) the utility is for"
    assert ran["outcome"] == "ok" and "check_comms answered (ran)" in ran["message"], ran


def test_press_no_launcher_refuses_NoLauncher(tmp_path, runtime, no_launcher):  # noqa: N802
    host = make_host(tmp_path, plugins=True)
    path = adapter_path(host)
    dry = host.act(path, "check_comms", dry_run=True, human=False)
    assert dry["outcome"] == "ok" and dry["will_start_owner"] is True
    ran = host.act(path, "check_comms", confirm=dry["action_result"]["confirm_token"], human=True)
    assert ran["refused"] == "NoLauncher", ran
    assert "no lk at" in ran["message"]
    assert not (tmp_path / "wire.log").exists() or '"act"' not in (tmp_path / "wire.log").read_text()


def test_start_owner_dry_run_starts_nothing_and_run_calls_launch(tmp_path, runtime, fake_launcher):
    host = make_host(tmp_path)
    path = adapter_path(host)
    dry = host.act(path, "start_owner", dry_run=True, human=False)
    assert dry["refused"] is None and dry["outcome"] == "ok" and dry["will_start_owner"] is True
    assert not fake_launcher.exists()
    ran = host.act(path, "start_owner", confirm=dry["action_result"]["confirm_token"], human=True)
    assert ran["refused"] is None and ran["outcome"] == "ok", ran
    assert fake_launcher.read_text().split() == ["start", KEY]
    assert ran["address"] == f"unix:/nowhere/like_keras/{KEY}.sock"


# ---------------------------------------------------------------------------------------------------- owner-free utilities


def test_ownerless_runs_driver_env_module(tmp_path, runtime, no_launcher):
    host = make_host(tmp_path, shim=True)
    path = adapter_path(host)
    python = tmp_path / "drivers" / "driver_moteus" / ".venv" / "bin" / "python"
    dry = host.act(path, "bus_snapshot", dry_run=True, human=False)
    assert dry["refused"] is None and dry["outcome"] == "ok", dry
    assert dry["argv"] == [str(python), "-I", "-m", "driver_moteus.ownerless", "--device", "usb:1209:2323:272813EF",
                           "--utility", "bus_snapshot", "--dry-run"]
    assert dry["action_result"]["ok"] is True and dry["action_result"]["dry_run"] is True
    token = dry["action_result"]["confirm_token"]

    forged = host.act(path, "bus_snapshot", confirm="robotdx-made-up", human=True)
    assert forged["refused"] == "NoDryRun", "the driver module computes its own token on a real run: RobotDx's is the only gate"
    ran = host.act(path, "bus_snapshot", confirm=token, human=True)
    assert ran["refused"] is None and ran["outcome"] == "ok", ran
    calls = (tmp_path / "drivers" / "driver_moteus" / "calls.log").read_text().splitlines()
    assert calls[-1].split() == ["-I", "-m", "driver_moteus.ownerless", "--device", "usb:1209:2323:272813EF", "--utility",
                                 "bus_snapshot"]
    again = host.act(path, "bus_snapshot", confirm=token, human=True)
    assert again["refused"] == "NoDryRun", "a token is spent by its run"


def test_ownerless_without_its_driver_env_is_not_installed(tmp_path, runtime, no_launcher):
    host = make_host(tmp_path)
    dry = host.act(adapter_path(host), "bus_snapshot", dry_run=True, human=False)
    assert dry["refused"] == "NotInstalled" and ".venv/bin/python" in dry["message"]


# ---------------------------------------------------------------------------------------------------- a real like_keras owner


def component_env_missing() -> str:
    if shutil.which("uv") is None:
        return "no uv"
    for folder in ("/home/bam/robot_components", "/home/bam/robot_drivers"):
        if not Path(folder).is_dir():
            return f"no {folder}"
    return ""


def owner_declaration(directory: Path) -> Path:
    text = (ROOT / "plugins.d" / "moteus_servo.toml").read_text()
    text = text.replace('owner = "driver_moteus_owner:adapter_deployment"', 'owner = "fake_owner:adapter_deployment"')
    text = text.replace('env = { PYTHONPATH = "/home/bam/driver_moteus/src" }', f'env = {{ PYTHONPATH = "{FAKE_OWNER_DIR}" }}')
    path = directory / "moteus_servo.toml"
    path.write_text(text)
    return path


def start_owner(runtime: Path) -> subprocess.Popen:
    env = {**os.environ, "XDG_RUNTIME_DIR": str(runtime), "PYTHONPATH": str(FAKE_OWNER_DIR)}
    env.pop("VIRTUAL_ENV", None)
    owner = subprocess.Popen(["uv", "run", "--quiet", "--project", "/home/bam/robot_components", "python", "-u",
                              str(FAKE_OWNER_DIR / "fake_owner.py"), "272813EF", KEY],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, cwd="/home/bam/robot_components")
    assert owner.stdout.readline().strip() == "ready", "the stand-in owner did not start"
    return owner


def owned_host(tmp_path: Path, monkeypatch) -> Host:
    project = driver_repo(tmp_path)
    monkeypatch.setenv(registry.ROOTS_ENV, str(project.parent / "*"))
    plugins_dir = tmp_path / "plugins.d"
    plugins_dir.mkdir()
    owner_declaration(plugins_dir)
    host = Host(plugins_dir=plugins_dir, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton(fdcanusb())))
    host.device_registry = registry.Registry([project.parent / "*"])
    assert host.device_registry.latest(wait_s=10)["state"] == "read"
    host.utility_cache_dir = tmp_path / "state"
    return host


def test_live_utilities_record_written_to_cache(tmp_path, runtime, no_launcher, monkeypatch):
    if why := component_env_missing():
        pytest.skip(f"the component's env: {why}")
    host = owned_host(tmp_path, monkeypatch)
    owner = start_owner(runtime)
    try:
        host.run_all_once()
        path = adapter_path(host)
        cache = tmp_path / "state" / "utilities" / "driver_moteus" / "0.3.0.json"
        assert cache.is_file(), "the owner's live list is cached per driver + version"
        data = json.loads(cache.read_text())
        assert data["schema"] == "robotdx-utilities-cache/1" and data["driver"] == "driver_moteus"
        assert set(data["by_contract"]) == {"can_bus", "servo"}
        assert "check_comms" in {item["name"] for item in data["by_contract"]["servo"]}
        board = actions_by_name(host.node(f"{path}/can11"))
        assert board["check_comms"]["source"] == "live" and board["check_comms"]["owner_state"] == "up"
        adapter = actions_by_name(host.node(path))
        assert adapter["start_owner"]["state"] == "nothing_to_do"
        # a dry run while the owner runs goes over the owner's own request port (lk call <addr> can11__request)
        dry = host.act(f"{path}/can11", "check_comms", dry_run=True, human=False)
        assert dry["refused"] is None and dry["outcome"] == "ok", dry
        assert dry["action_result"]["dry_run"] is True and dry["action_result"]["ok"] is True, dry["action_result"]
    finally:
        owner.stdin.close()
        owner.wait(timeout=30)


def test_greyed_after_owner_stops_shows_last_seen(tmp_path, runtime, no_launcher, monkeypatch):
    if why := component_env_missing():
        pytest.skip(f"the component's env: {why}")
    host = owned_host(tmp_path, monkeypatch)
    owner = start_owner(runtime)
    try:
        host.run_all_once()
    finally:
        owner.stdin.close()
        owner.wait(timeout=30)
    host.run_all_once()  # the owner is gone: NoOwner, and no board rows come back (PEP 0016)
    path = adapter_path(host)
    actions = actions_by_name(host.node(path))
    assert actions["check_comms"]["source"] == "cached", actions["check_comms"]
    assert actions["check_comms"]["owner_state"] == "down" and actions["check_comms"]["state"] == "blocked"
    assert actions["check_comms"]["fix"], "how to start the owner by hand rides on the greyed utility"
    page = host.node(path)["contract_page"]
    assert page is not None and page["id"] == "can_bus", "the adapter keeps a page (its last reading, else the contract's)"
