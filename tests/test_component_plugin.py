"""RobotDx reaches a part only through its like_keras component (Zach, 2026-12-11: "from now on robotdx should only communicate to
component via like keras component"). docs/component-plugins.md, docs/peps/0012.

Two halves:

- the declaration rules, stdlib only: ``kind = "component"`` becomes the host's own subscriber (plugins/component_subscriber.py) with
  ``via = "like_keras"``; a ``kind = "driver"`` that runs a component-having driver's diagnostics (driver_moteus) is refused with the
  fix named; a part names exactly one of ``driver`` / ``attach``;
- end to end, the SHIPPED plugins.d/moteus_servo.toml through a real Host: the subscriber runs robot_drivers.component(
  MoteusServoPart(..., backend="firmware_twin")) (robot_components.ServoComponent) in a like_keras deployment, subscribes to its
  exposed ports over the attach socket, and the board's node answers with the SERVO page, its ServoState and ServoSettings, and the
  component's own diagnostics verdict. Nothing opens a serial port or a CAN adapter. Skipped only where the component's env (uv,
  robot_components, driver_moteus checkouts) is not on the machine.

Oracle for the values: driver_moteus' firmware twin at rest on its shipped r4.11 CAN 11 image reads position 0, 30 degC, 24 V, no
fault, and settings max_velocity 500 rev/s (3141.59 rad/s), watchdog 0.1 s: tests/test_d3_like_keras.py's twin, read directly
through the component's update() in this lane before this test existed.
"""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import pytest
from test_host_support import ROOT, FakeOs, SetClock, standard_skeleton

from io_diagnostics.host import Host
from io_diagnostics.plugins import COMPONENT_DRIVERS, PluginConfigError, SUBSCRIBER, load_plugin

SHIPPED = ROOT / "plugins.d" / "moteus_servo.toml"
PART = '[[component.parts]]\nentity = "can/11"\ndriver = "driver_moteus.part:MoteusServoPart"\nargs_list = ["hinge"]\n'


def declare(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "plugin.toml"
    path.write_text(text)
    return path


# ---------------------------------------------------------------------------------------------------- the declaration


def test_a_component_declaration_runs_the_hosts_subscriber_over_like_keras():
    spec, notes = load_plugin(SHIPPED)
    assert notes == [] and spec.kind == "driver" and spec.via == "like_keras" and spec.enabled
    cut = spec.command.index(str(SUBSCRIBER))
    table = json.loads(spec.command[cut + 2])
    assert spec.command[cut + 1] == "--component" and table["contract"] == "servo" and table["plugin"] == "moteus_servo"
    assert [part["driver"] for part in table["parts"]] == ["driver_moteus.part:MoteusServoPart"]
    # WHY pinned: the shipped parts are the firmware twin; a real board is a word in this file, never a default
    assert all(part["args"]["backend"] == "firmware_twin" for part in table["parts"])
    assert not any("driver_moteus.diagnostics" in word for word in spec.command), "the retired subprocess is back"
    assert spec.console is not None and spec.console.backend == "firmware_twin"


def test_the_retired_subprocess_of_a_component_driver_is_refused_naming_the_fix(tmp_path):
    assert "driver_moteus" in COMPONENT_DRIVERS
    path = declare(tmp_path, 'name = "moteus_servo"\nmatches = ["usb:0483:5740"]\n'
                             'command = ["uv", "run", "--project", "/home/bam/driver_moteus", "python", "-m", "driver_moteus.diagnostics"]\n')
    with pytest.raises(PluginConfigError) as refused:
        load_plugin(path)
    assert "like_keras component" in str(refused.value) and 'kind = "component"' in str(refused.value)


def test_a_driver_without_a_component_keeps_its_subprocess(tmp_path):
    spec, _ = load_plugin(declare(tmp_path, 'name = "cam"\nmatches = ["usb:8086:0b07"]\n'
                                            'command = ["uv", "run", "python", "-m", "driver_realsense.diagnostics"]\n'))
    assert spec.via == "subprocess" and spec.kind == "driver"


@pytest.mark.parametrize("bad, said", [
    ('kind = "component"\n', "[component] table"),
    ('kind = "component"\n[component]\ncontract = "servo"\n', "[[component.parts]]"),
    ('kind = "component"\n[component]\ncontract = "servo"\n[[component.parts]]\nentity = "a"\n', "exactly one of driver"),
    ('kind = "component"\n[component]\ncontract = "servo"\n[[component.parts]]\nentity = "a"\ndriver = "m:X"\nattach = "unix:/x"\n',
     "exactly one of driver"),
    ('[component]\ncontract = "servo"\n' + PART, 'needs kind = "component"'),
])
def test_a_bad_component_declaration_is_refused(tmp_path, bad, said):
    with pytest.raises(PluginConfigError) as refused:
        load_plugin(declare(tmp_path, f'name = "x"\nmatches = ["host"]\ncommand = ["python"]\n{bad}'))
    assert said in str(refused.value)


# ---------------------------------------------------------------------------------------------------- end to end


def component_env_missing() -> str:
    for path in ("/home/bam/robot_components", "/home/bam/driver_moteus/src/driver_moteus"):
        if not Path(path).is_dir():
            return f"{path} is not on this machine"
    return "" if shutil.which("uv") else "no uv"


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    if why := component_env_missing():
        pytest.skip(f"the component's env: {why}")
    directory = tmp_path_factory.mktemp("plugins.d")
    shutil.copy(SHIPPED, directory / SHIPPED.name)
    running = Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton()))
    running.run_all_once()
    return running


def test_the_board_row_comes_from_the_components_ports(host):
    node = host.node("host/can/11")
    checks = {check["name"]: check for check in node["checks"]}
    status = checks["CAN 11 · can11_hinge: component"]
    assert status["level"] == "ok" and status["source"] == "moteus_servo"
    assert "diagnostics" in status["message"] and "like_keras component ports at unix:" in json.dumps(status)
    assert not [check for check in node["checks"] if check["level"] == "error"], node["checks"]


def test_the_board_answers_with_the_servo_page_filled_from_the_twin(host):
    page = host.node("host/can/11")["contract_page"]
    assert page["id"] == "servo" and page["page"]["title"] == "Servo" and page["problem"] == ""
    assert [section["title"] for section in page["page"]["sections"]] == ["State", "Command", "Settings"]
    state, settings = page["value"], page["sources"]["settings"]
    assert state["name"] == ["can11_hinge"] and state["position"] == [0.0] and state["fault"] == [0]
    assert state["temperature"] == [30.0] and state["voltage"] == [24.0] and state["seq"] >= 1
    assert math.isclose(settings["max_velocity"], 500 * 2 * math.pi) and math.isclose(settings["watchdog_timeout"], 0.1, rel_tol=1e-6)


def test_every_state_and_settings_field_on_the_page_fills(host):
    """D4's bar: every tab FILLS (no panel field the page names is empty), judged by the subscriber's own checker."""

    import importlib.util

    spec = importlib.util.spec_from_file_location("component_subscriber", SUBSCRIBER)
    subscriber = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(subscriber)
    page = host.node("host/can/11")["contract_page"]
    assert subscriber.empty_fields(page["page"], {"value": page["value"], "sources": page["sources"]}) == []
    # the checker can say no: a reading without settings leaves the Settings form empty
    assert subscriber.empty_fields(page["page"], {"value": page["value"]}) == ["Settings / Settings: no settings at all"]


def test_the_plugins_api_says_how_the_host_reaches_it(host):
    listed = {plugin["name"]: plugin for plugin in host.plugins()["plugins"]}
    assert listed["moteus_servo"]["via"] == "like_keras" and listed["moteus_servo"]["kind"] == "driver"


def test_every_entity_the_subscriber_writes_has_one_parent_edge():
    """2026-12-11: every subscriber entity said ``via: "like_keras"`` beside its ``part_of``, so the host row carried "2 contract
    problems (entity host/can: has both via and part_of; an entity has one parent edge)". How a part is reached is the
    component status's ``via`` value, never the tree's parent edge."""

    import importlib.util

    from contract.record import from_dict, validate

    spec = importlib.util.spec_from_file_location("component_subscriber", SUBSCRIBER)
    subscriber = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(subscriber)
    lines = [*subscriber.diagnose({"plugin": "moteus_servo", "contract": "servo", "groups": {"can": "CAN bus"}, "parts": []}),
             *subscriber.records_for("can/11", "CAN 11", "servo", {}, {}, source="moteus_servo", period_s=10.0, address="unix:x",
                                     parent="can"),
             *subscriber.error_lines("can/12", "CAN 12", "NoComponent", "none", source="moteus_servo", period_s=10.0, parent="can")]
    entities = [line for line in lines if line["record"] == "entity"]
    assert len(entities) == 3
    for line in entities:
        assert validate(from_dict(line)) == [], line
    assert [line.get("part_of") for line in entities] == [None, "can", "can"]
