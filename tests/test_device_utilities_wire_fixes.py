"""Lane F's fixes to lane E's pieces (verifier findings, 2026-12-11), each pinned:

1. launcher.device_name agrees with robot_drivers.launcher.device_name, the naming authority (no-serial names keep the port,
   vid/pid normalised, names like_keras refuses are refused): a golden table copied from robot_drivers, and the table checked
   against robot_drivers' own function in its env when that env is on the machine.
2. contract_catalog's driver-env glob sorts python3.N by version (3.13 before 3.9), not as text.
3. device_utilities keeps Action-style tuple preconditions ((check, text), ...) as dicts instead of dropping them.
4. A [[driver.utility]] with no contract applies to every contract of that driver's matches and their children, and only when it
   needs no owner.
5. A real run of an owner-free utility needs a dry run's token, through the server too (RobotDx's confirm is the only gate).
6. The component subscriber skips the owner's input ports (request) where it reads outputs, reads params.utilities per leaf into a
   utilities record, and decodes a utility's reply like robot_components.hardware.utility_result.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_host_support import ROOT

from contract.record import Action
from io_diagnostics import device_utilities, launcher
from io_facts import contract_catalog

ROBOT_DRIVERS_PYTHON = Path.home() / "robot_drivers" / ".venv" / "bin" / "python"

# robot_drivers.launcher.device_name at a0f43a9 (tests/test_launcher.py + test_udev_rules.py, and run here 2026-12-11);
# None = robot_drivers refuses the name (launcher.Refused: "cannot be an owner name")
GOLDEN = {
    "usb:0483:5740:272813EF@1-3": "usb:0483:5740:272813EF",
    "usb:0483:5740:272813EF@1-7": "usb:0483:5740:272813EF",
    "usb:0483:5740:272813EF": "usb:0483:5740:272813EF",
    "usb:0483:5740@1-3": "usb:0483:5740@1-3",
    "usb:3564:fef4@1-5.1.1": "usb:3564:fef4@1-5.1.1",
    "usb:3564:fef4:port1_5.1.1": "usb:3564:fef4:port1_5.1.1",
    "usb:1209:ABCD:x@2-1": "usb:1209:abcd:x",
    "usb:483:5740@1-3": "usb:0483:5740@1-3",
    "usb:1209:2323:ab-c.d": "usb:1209:2323:ab-c.d",
    "net:lkfake0": "net:lkfake0",
    "eth:192.168.1.67:47911": "eth:192.168.1.67:47911",
    "host:bam": "host:bam",
    "cpu:0": "cpu:0",
    "pci:0000:01:00.0": "pci:0000:01:00.0",
    "can:pi3hat/3": None,
    "tty:/dev/ttyACM0": None,
    "hwmon:k10temp/temp1": None,
}


def mirror(key: str) -> str | None:
    try:
        return launcher.device_name(key)
    except ValueError:
        return None


def test_device_name_matches_the_golden_table():
    assert {key: mirror(key) for key in GOLDEN} == GOLDEN


@pytest.mark.skipif(not ROBOT_DRIVERS_PYTHON.is_file(), reason="no robot_drivers env on this machine")
def test_device_name_agrees_with_robot_drivers_own_function():
    script = ("import json, sys\nfrom robot_drivers import launcher\nout = {}\nfor key in json.load(sys.stdin):\n"
              "    try:\n        out[key] = launcher.device_name(key)\n    except launcher.Refused:\n        out[key] = None\n"
              "print(json.dumps(out))\n")
    done = subprocess.run([str(ROBOT_DRIVERS_PYTHON), "-I", "-c", script], input=json.dumps(list(GOLDEN)), capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert {key: mirror(key) for key in GOLDEN} == json.loads(done.stdout)


def test_attach_address_of_a_refused_name_is_none(tmp_path):
    assert launcher.attach_address("can:pi3hat/3", runtime_dir=tmp_path) is None


def test_catalog_env_paths_sort_python_by_version(tmp_path):
    project = tmp_path / "driver_x"
    for version in ("python3.9", "python3.13", "python3.12"):
        folder = project / ".venv" / "lib" / version / "site-packages" / "robot_drivers"
        folder.mkdir(parents=True)
        (folder / "contracts.json").write_text("{}")
    found = [path.parts[-4] for path in contract_catalog._env_paths(project)]
    assert found == ["python3.13", "python3.12", "python3.9"], "newest python first, by number"


def test_tuple_preconditions_become_dicts():
    action = Action(name="flash", title="Flash", description="flash it", danger="changes", scope="device",
                    preconditions=(("port_free", "Nothing else has the port open"),), confirm="Flash?")
    [item] = device_utilities.merge(contract_key="servo", standard=None, live=None, cached=None, ownerless=None, plugin=[action],
                                    host=None, owner_state="none", launcher_ok=False)
    assert item["preconditions"] == [{"check": "port_free", "text": "Nothing else has the port open", "state": "unknown",
                                      "detail": "checked when it runs", "resolves": "at_run"}]


DRIVER = {"name": "driver_moteus",
          "matches": [{"key": "usb:1209:2323", "contract": "can_bus", "children": ["servo", "conveyor"]},
                      {"key": "can:pi3hat", "contract": "can_bus", "children": ["servo"]}],
          "utilities": [{"name": "check_firmware", "needs_owner": False, "contract": None, "module": "m"},
                        {"name": "set_id", "needs_owner": False, "exclusive": True, "contract": "servo", "module": "m"},
                        {"name": "owner_only", "needs_owner": True, "contract": None},
                        {"name": "bus_snapshot", "needs_owner": False, "contract": "can_bus", "module": "m"}]}


@pytest.mark.parametrize("contract, names", [
    ("can_bus", ["check_firmware", "bus_snapshot"]),
    ("servo", ["check_firmware", "set_id"]),
    ("conveyor", ["check_firmware"]),
    ("gripper", []),
    (None, []),
])
def test_contractless_ownerless_utility_scope(contract, names):
    assert [item["name"] for item in device_utilities.ownerless_for(DRIVER, contract)] == names


# ---------------------------------------------------------------------------------------------------- the server's gate


def test_server_refuses_a_real_run_without_a_dry_run_token(tmp_path):
    import http.client

    from io_diagnostics.server import make_server, serve_in_thread
    from test_host_support import FakeOs, SetClock, standard_skeleton

    from io_diagnostics.host import Host

    host = Host(plugins_dir=tmp_path, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton()))
    server = make_server(host, port=0)
    serve_in_thread(server)
    try:
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
        body = json.dumps({"path": "host", "action": "bus_snapshot", "node": None, "new_id": None, "token": "robotdx-made-up"})
        connection.request("POST", "/api/v1/act", body, {"Content-Type": "application/json", "X-IO-Diagnostics": "ui", "Sec-Fetch-Site": "same-origin"})
        answer = connection.getresponse()
        assert answer.status == 403 and json.loads(answer.read())["refused"] == "NoDryRun"
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------------------------------- the subscriber


@pytest.fixture
def subscriber():
    sys.path.insert(0, str(ROOT / "plugins"))
    try:
        import component_subscriber

        yield component_subscriber
    finally:
        sys.path.remove(str(ROOT / "plugins"))


SHEET = {"system": "fdcanusb", "exposed": {
    "self__current_state": "fdcanusb.self.current_state", "self__diagnostics": "fdcanusb.self.diagnostics",
    "can11__current_state": "fdcanusb.can11.current_state", "can11__current_config": "fdcanusb.can11.current_config",
    "can11__diagnostics": "fdcanusb.can11.diagnostics", "can11__request": "fdcanusb.can11.request",
    "can11__response": "fdcanusb.can11.response", "can11__depth": "fdcanusb.can11.depth"},
    "components": {
        "fdcanusb.self": {"impl": "x:CanBusComponent", "params": {"utilities": [["check_comms", "Check", "once", "query"]]},
                          "ports": {"current_state": {"dir": "out"}, "diagnostics": {"dir": "out"}}},
        "fdcanusb.can11": {"impl": "x:ServoComponent", "params": {"utilities": [["check_comms", "Check", "once", "query"],
                                                                                ["reset", "Reset…", "restart", "interrupts"]]},
                           # WHY a depth INPUT here: an input port must never be read as one of the row's outputs
                           "ports": {"current_state": {"dir": "out"}, "current_config": {"dir": "out"}, "diagnostics": {"dir": "out"},
                                     "request": {"dir": "in"}, "response": {"dir": "out"}, "depth": {"dir": "in"}}}}}


def test_owner_rows_skip_input_ports_and_carry_utilities_and_request(subscriber):
    rows = {row["path"]: row for row in subscriber.owner_rows(SHEET, {"CanBusComponent": "can_bus", "ServoComponent": "servo"})}
    assert rows["can11"]["ports"] == {"state": "can11__current_state", "settings": "can11__current_config",
                                      "diagnostics": "can11__diagnostics"}, "the depth input is not an output to read"
    assert rows["can11"]["request"] == "can11__request" and rows[""]["request"] is None
    assert rows["can11"]["utilities"] == [
        {"name": "check_comms", "title": "Check", "summary": "once", "side_effect": "query"},
        {"name": "reset", "title": "Reset…", "summary": "restart", "side_effect": "interrupts"}]


def test_utilities_record_per_row(subscriber):
    row = {"path": "can11", "contract": "servo", "utilities": [{"name": "check_comms", "title": "Check", "summary": "",
                                                                 "side_effect": "query"}]}
    line = subscriber.utilities_line(row, source="moteus_servo")
    assert line["record"] == "utilities" and line["path"] == "can11" and line["contract"] == "servo"
    assert line["utilities"] == row["utilities"] and isinstance(line["stamp"], float)
    assert subscriber.utilities_line({"path": "", "contract": "can_bus", "utilities": None}, source="x") is None


def test_utility_reply_decoded_like_utility_result(subscriber):
    done = {"status": "done", "text": "CAN 11 answered in 2.1 ms",
            "header": {"meta": {"utility": "check_comms", "ok": "true", "dry_run": "true", "value.ms": "2.1"}}}
    assert subscriber.decode_reply(done) == {"name": "check_comms", "ok": True, "message": "CAN 11 answered in 2.1 ms",
                                             "dry_run": True, "values": {"ms": 2.1}}
    refused = {"status": "refused", "text": "no utility 'x'", "header": {"meta": {"utility": "x"}}}
    assert subscriber.decode_reply(refused) == {"name": "x", "ok": False, "message": "no utility 'x'", "dry_run": False, "values": {}}


def test_registry_page_note_and_owner_down_ui_source(tmp_path):
    """contract-page.js: a registry page says where it comes from, in one line (checked by text, the JS suite draws it)."""

    text = (ROOT / "io_diagnostics" / "web" / "detail" / "contract-page.js").read_text()
    assert "From the contract — no owner attached; values appear when it runs." in text
