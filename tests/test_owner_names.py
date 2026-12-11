"""RobotDx after robot_drivers' Component Launcher (robot_drivers PEP 0006): the registry is read from the DEPLOYED
drivers (`robot-drivers deploy`), a device's owner socket is named by its key WITHOUT the port when it has a serial, and
each claimed device says who owns it (the name's lock holder, how it was started) or why nobody does. Read-only and
stdlib: no driver imported, no device opened, no unit started.

    uv run --project /home/bam/io-monitor pytest /home/bam/io-monitor/tests/test_owner_names.py -q
"""

from __future__ import annotations

import fcntl
import json
import os
import socket
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from io_facts import owners, registry, skeleton  # noqa: E402
from io_diagnostics import developer  # noqa: E402

FIXTURE = ROOT / "tests" / "data" / "developer-fixture.json"
FDCANUSB = "usb:1-3"
TOML = 'schema = "robot-driver/2"\n[[driver]]\nname = "{name}"\npart_types = ["servo"]\nrulers = "t.py"\n'


@pytest.fixture(scope="module")
def machine(tmp_path_factory) -> Path:
    return skeleton.fake_root(FIXTURE, tmp_path_factory.mktemp("owner-machine"))


def deployment(root: Path, *names: str) -> Path:
    """A deploy root as `robot-drivers deploy` leaves it: drivers/<name> (a worktree: .git is a FILE) + deployed.json."""
    records = {}
    for name in names:
        repo = root / "drivers" / name
        repo.mkdir(parents=True)
        (repo / ".git").write_text(f"gitdir: /home/bam/{name}/.git/worktrees/{name}\n")
        (repo / "robot-driver.toml").write_text(TOML.format(name=name))
        records[name] = {"sha": f"{abs(hash(name)):040x}"[:40], "repo": f"/nowhere/{name}", "deployed_at": "2026-12-11T00:00:00+00:00"}
    (root / "deployed.json").write_text(json.dumps(records))
    return root


# ----- the registry reads the deployment ------------------------------------------------------------------------------
def test_with_a_deployment_the_registry_reads_it_and_shows_each_drivers_sha(tmp_path, monkeypatch):
    monkeypatch.delenv(registry.ROOTS_ENV, raising=False)
    monkeypatch.setenv(registry.DEPLOY_ENV, str(deployment(tmp_path / "deployed", "driver_a", "driver_b")))
    roots = registry.roots_from_env()
    assert roots == [tmp_path / "deployed" / "drivers" / "*"]
    found = registry.read_projects(registry.find_driver_projects(roots))
    assert sorted(row["name"] for row in found["drivers"]) == ["driver_a", "driver_b"], "deployed worktrees count"
    assert all(len(row["deployed_sha"]) == 40 for row in found["drivers"])
    assert registry.source(roots)["kind"] == "deployed"


def test_without_a_deployment_it_falls_back_to_dev_checkouts_and_says_so(tmp_path, monkeypatch):
    monkeypatch.delenv(registry.ROOTS_ENV, raising=False)
    monkeypatch.setenv(registry.DEPLOY_ENV, str(tmp_path / "nothing-deployed"))
    roots = registry.roots_from_env()
    assert roots == list(registry.DEFAULT_ROOTS)
    said = registry.source(roots)
    assert said["kind"] == "dev" and said["note"] == "reading dev checkouts: run robot-drivers deploy"


def test_the_dev_override_still_wins(tmp_path, monkeypatch):
    monkeypatch.setenv(registry.DEPLOY_ENV, str(deployment(tmp_path / "deployed", "driver_a")))
    monkeypatch.setenv(registry.ROOTS_ENV, str(tmp_path / "dev" / "*"))
    assert registry.roots_from_env() == [tmp_path / "dev" / "*"]
    assert registry.source(registry.roots_from_env())["kind"] == "override"


def test_a_dev_worktree_outside_the_deployment_is_still_not_another_driver(tmp_path):
    copy = tmp_path / "driver_x-foc"
    copy.mkdir()
    (copy / ".git").write_text("gitdir: elsewhere\n")
    (copy / "robot-driver.toml").write_text(TOML.format(name="driver_x"))
    assert registry.find_driver_projects([tmp_path / "*"]) == []


def test_the_developer_view_says_when_it_reads_dev_checkouts(machine):
    reg = {"state": "read", "drivers": [], "source": {"kind": "dev", "note": "reading dev checkouts: run robot-drivers deploy"}}
    view = developer.build(skeleton.skeleton(machine), reg, root=machine, holders={}, sockets=[])
    assert "reading dev checkouts: run robot-drivers deploy" in view["summary"]
    assert developer.dataset(view, "drivers")["source"]["kind"] == "dev"


# ----- the owner name and the owner columns -------------------------------------------------------------------------
def test_the_owner_name_drops_the_port_when_a_serial_names_the_device():
    assert owners.owner_name("usb:0483:5740:272813EF@1-3") == "usb:0483:5740:272813EF"
    assert owners.owner_name("usb:0483:5740@1-3") == "usb:0483:5740@1-3"
    assert owners.owner_name("net:can0") == "net:can0"


def registry_with_moteus() -> dict:
    patterns = ["usb:0483:5740", "usb:1209:2323"]
    return {"state": "read", "drivers": [
        {"name": "driver_moteus", "project": "/x/driver_moteus", "declaration": "/x/driver_moteus/robot-driver.toml",
         "schema": "robot-driver/2", "part_types": [], "patterns": patterns,
         "matches": [{"key": key, "manufacturer": None, "product": None} for key in patterns], "error": None}]}


def test_an_owner_socket_named_without_the_port_owns_the_device_and_says_who_holds_it(machine, tmp_path):
    folder = tmp_path / "like_keras"
    folder.mkdir()
    adapter_key = next(r for r in developer._device_rows(skeleton.skeleton(machine)) if r["id"] == FDCANUSB)["keys"][0]
    name = owners.owner_name(adapter_key)
    assert "@" not in name, adapter_key
    live = socket.socket(socket.AF_UNIX)
    live.bind(str(folder / f"{name}.sock"))
    live.listen(1)
    lock = os.open(folder / f"{name}.lock", os.O_RDWR | os.O_CREAT)
    fcntl.flock(lock, fcntl.LOCK_EX)
    os.write(lock, json.dumps({"pid": os.getpid(), "by": "lk-owner@x.service (driver_moteus_owner.launch:deployment)"}).encode())
    try:
        view = developer.build(skeleton.skeleton(machine), registry_with_moteus(), root=machine, holders={},
                               sockets=developer.attach_sockets(folder), sockets_root=folder, units={})
    finally:
        live.close()
        os.close(lock)
    adapter = next(r for r in view["devices"] if r["id"] == FDCANUSB)
    assert adapter["owner_name"] == name
    assert adapter["owner_pid"] == os.getpid()
    assert adapter["owner_state"] == "owned" and adapter["started_by"].startswith("lk-owner@x.service")
    assert f"like_keras {name}.sock" in adapter["owner"]
    sock = next(p for p in view["ports"] if p["node"] == str(folder / f"{name}.sock"))
    assert sock["device"] == adapter["name"] and sock["health"] == ""


def test_a_failed_owner_unit_says_so_with_its_last_line(machine, tmp_path):
    adapter_key = next(r for r in developer._device_rows(skeleton.skeleton(machine)) if r["id"] == FDCANUSB)["keys"][0]
    name = owners.owner_name(adapter_key)
    units = {name: {"unit": f"lk-owner@{name}.service", "ActiveState": "failed", "Result": "exit-code", "MainPID": "0",
                    "last": "refused: held without the lock by pid 3212 python3"}}
    view = developer.build(skeleton.skeleton(machine), registry_with_moteus(), root=machine, holders={}, sockets=[],
                           sockets_root=tmp_path, units=units)
    adapter = next(r for r in view["devices"] if r["id"] == FDCANUSB)
    assert adapter["owner_state"] == "owner failed"
    assert "held without the lock" in adapter["owner_why"]


def test_reading_units_runs_systemctl_show_only(monkeypatch):
    seen = []

    def fake_run(command, **kwargs):
        seen.append(command)

        class Done:
            returncode = 0
            stdout = ("Id=lk-owner@usb:1209:2323:272813EF.service\nActiveState=active\nResult=success\nMainPID=812\n\n"
                      "Id=lk-owner@usb:0483:5740\\x401\\x2d3.service\nActiveState=failed\nResult=exit-code\nMainPID=0\n")

        return Done()

    monkeypatch.setattr(owners.subprocess, "run", fake_run)
    found = owners.units(journal=False)
    assert seen == [["systemctl", "--user", "show", "lk-owner@*", "-p", "Id,ActiveState,Result,MainPID"]]
    assert found["usb:1209:2323:272813EF"]["MainPID"] == "812"
    assert found["usb:0483:5740@1-3"]["ActiveState"] == "failed"
