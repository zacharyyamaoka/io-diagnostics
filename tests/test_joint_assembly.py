"""A joint and the parts it is built from (docs/peps/0008, amending PEP 0007), host side: the record's ``Entity.assembly`` and
``Entity.declared_by``; the host rebasing an assembly's paths onto the device row; a contract page's Link ("→ joint can11_hinge")
resolving to the joint's row; and an entity a hardware folder declares carrying no borrowed link badge. The drawing is
tests/test_pendulum_m1_pages.js.

    uv run --project /home/bam/io-diagnostics --group dev pytest -q tests/test_joint_assembly.py
"""

from __future__ import annotations

import json
import sys
import textwrap

from test_host_support import FakeOs, SetClock, standard_skeleton, usb_device

from contract.record import AssemblyPart, Entity, from_dict, to_dict, validate
from io_diagnostics.host import Host

FOLDER = "/home/bam/bam_ws/src/core/bam_robot_descriptions/hardware/pendulum_can11"
FDCANUSB = usb_device("9-1", "0483", "5740", "272813EF", label="fdcanusb")
DEVICE = "host/usb9/port-9-1/usb-9-1"  # where the host places it
BOARD, MOTOR, JOINT = f"{DEVICE}/can/11", f"{DEVICE}/can/11/motor", f"{DEVICE}/can/11/can11_hinge"
SERVO_PAGE = {"schema": "contract-page/0", "title": "Servo", "sections": [
    {"title": "State", "panels": [{"kind": "link", "title": "Joint", "source": "state", "side_effect": "query", "field": "name",
                                   "to": "joint"}]}]}

PLUGIN = textwrap.dedent('''
    import json, os, sys
    PAGES = json.loads(sys.argv[1])
    FOLDER = sys.argv[2]
    verb = next(word for word in sys.argv[3:] if word in ("describe", "diagnose"))
    root = os.environ.get("IO_DIAGNOSTICS_DEVICE_PATH", "")
    at = lambda rel: f"{root}/{rel}" if root else rel
    line = lambda **r: print(json.dumps({"schema": "diagnostics-record/0", **r}))
    if verb == "describe":
        print(json.dumps({"name": "moteus_servo", "schema": "diagnostics-record/0", "matches": ["usb:0483:5740"], "actions": [],
                          "contract": "servo", "pages": PAGES}))
    elif "272813EF" in " ".join(sys.argv) + os.environ.get("IO_DIAGNOSTICS_DEVICE", ""):
        line(record="entity", path=at("can"), name="CAN bus", kind="bus", part_of=root)
        line(record="entity", path=at("can/11"), name="CAN 11", kind="node", via=at("can"), identity={"model_id": "mjbots-moteus-r4-11"})
        line(record="entity", path=at("can/11/motor"), name="motor jmc-60asm200-5-1024c", kind="part", via=at("can/11"),
             identity={"model_id": "jmc-60asm200-5-1024c"}, declared_by=FOLDER)
        line(record="entity", path=at("can/11/can11_hinge"), name="can11_hinge", kind="joint", via=at("can/11"), declared_by=FOLDER,
             assembly=[{"role": "driver", "model_id": "mjbots-moteus-r4-11", "path": at("can/11")},
                       {"role": "motor", "model_id": "jmc-60asm200-5-1024c", "path": at("can/11/motor")},
                       {"role": "gearbox", "model_id": "stepperonline-ad60-g10-d14"}])
        line(record="status", path=at("can/11"), name="CAN 11: servo", level="ok", message="answers", expected_period_s=10)
        line(record="reading", path=at("can/11"), page="servo", expected_period_s=10, value={"name": ["can11_hinge"]})
''')


# ------------------------------------------------------------------------------------------------- the record
def test_an_assembly_and_declared_by_round_trip_and_validate():
    joint = Entity(path="can/11/can11_hinge", name="can11_hinge", kind="joint", via="can/11", declared_by=FOLDER,
                   assembly=(AssemblyPart("driver", "mjbots-moteus-r4-11", "can/11"), AssemblyPart("gearbox", "stepperonline-ad60-g10-d14")))
    line = json.loads(json.dumps(to_dict(joint)))
    assert line["assembly"] == [{"role": "driver", "model_id": "mjbots-moteus-r4-11", "path": "can/11"},
                                {"role": "gearbox", "model_id": "stepperonline-ad60-g10-d14"}]
    assert line["declared_by"] == FOLDER
    back = from_dict(line)
    assert back == joint and validate(back) == []


def test_a_plain_entity_line_is_unchanged():
    """Additive: an entity without an assembly writes neither new key, so every old line reads and writes as before."""

    line = to_dict(Entity(path="can/11", name="CAN 11", kind="node", via="can"))
    assert "assembly" not in line and "declared_by" not in line


def test_an_assembly_part_needs_a_role_and_a_model_id_and_is_not_its_own_assembly():
    problems = validate(Entity(path="j", kind="joint", assembly=(AssemblyPart("", "x"),)))
    assert any("needs a role and a model_id" in problem for problem in problems)
    assert any("needs a role and a model_id" in problem for problem in validate(Entity(path="j", assembly=(AssemblyPart("gearbox", ""),))))
    assert any("lists itself" in problem for problem in validate(Entity(path="j", assembly=(AssemblyPart("motor", "m", "j"),))))


def test_a_wired_part_from_the_hardware_folder_keeps_its_identity_beside_via():
    """The motor: its own product (model_id) reached via its board, declared by the folder; the via edge allows identity."""

    motor = Entity(path="can/11/motor", kind="part", via="can/11", identity={"model_id": "jmc-60asm200-5-1024c"}, declared_by=FOLDER)
    assert validate(motor) == []


# ------------------------------------------------------------------------------------------------- the host
def host_with_plugin(tmp_path) -> Host:
    script = tmp_path / "moteus_joint.py"
    script.write_text(PLUGIN)
    directory = tmp_path / "plugins.d"
    directory.mkdir()
    pages = json.dumps(json.dumps({"servo": SERVO_PAGE}))
    (directory / "moteus.toml").write_text(
        f'name = "moteus_servo"\ncommand = ["{sys.executable}", "{script}", {pages}, "{FOLDER}"]\n'
        'timeout_s = 10\nperiod_s = 10\nmatches = ["usb:0483:5740"]\n')
    return Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton(FDCANUSB)))


def test_the_joint_is_a_row_via_its_board_with_its_assembly_rebased(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    node = host.node(JOINT)
    assert node is not None, "the joint is a row of the tree"
    assert node["ancestors"][-1]["path"] == BOARD and node["ancestors"][-1]["edge"] == "via"
    entity = node["entity"]
    assert entity["kind"] == "joint" and entity["declared_by"] == FOLDER
    assert entity["assembly"] == [{"role": "driver", "model_id": "mjbots-moteus-r4-11", "path": BOARD},
                                  {"role": "motor", "model_id": "jmc-60asm200-5-1024c", "path": MOTOR},
                                  {"role": "gearbox", "model_id": "stepperonline-ad60-g10-d14"}]
    # a bolted part is a line on the joint's page, never a row: nothing in the tree is a gearbox
    assert not [path for path in host.read_view().merged.entities if "gearbox" in path or "ad60" in path]


def test_the_board_page_link_resolves_to_the_joint_row(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    board = host.node(BOARD)
    assert board["contract_page"]["value"]["name"] == ["can11_hinge"]
    assert board["links"] == {"joint:can11_hinge": JOINT}


def test_an_entity_the_hardware_folder_declares_borrows_no_link_badge(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    assert host.node(BOARD)["badge"]["kind"] == "can"  # a board keeps its "CAN 11 · fdcanusb" badge
    for path in (MOTOR, JOINT):
        node = host.node(path)
        assert node["badge"] is None, f"{path} borrowed {node['badge']}"
        assert node["entity"]["declared_by"] == FOLDER


# ------------------------------------------------------------------------------- PEP 0009: every part, two sources
DESCRIPTION = "bam_robot_descriptions.pendulum:PARTS (/x/bam_robot_descriptions@0dc597f7c/bam_robot_descriptions/pendulum.py)"
ALL_PARTS = PLUGIN.replace(
    '''{"role": "gearbox", "model_id": "stepperonline-ad60-g10-d14"}])''',
    '''{"role": "gearbox", "model_id": "stepperonline-ad60-g10-d14"},
                       {"role": "CAN-FD adapter", "model_id": "mjbots-fdcanusb", "path": root, "declared_by": DESCRIPTION},
                       {"role": "arm plate", "model_id": "bam-robotics-1-dof-arm-plate", "declared_by": DESCRIPTION}])''').replace(
    "FOLDER = sys.argv[2]", f"FOLDER = sys.argv[2]\nDESCRIPTION = {DESCRIPTION!r}")


def test_an_assembly_line_names_where_it_is_written_down():
    """Record 0.2 addendum (PEP 0009): a line the robot description adds says so on the line; the hardware folder's lines keep the
    joint's own declared_by (no key), so an old line reads and writes as before."""

    joint = Entity(path="can/11/can11_hinge", kind="joint", declared_by=FOLDER, assembly=(
        AssemblyPart("gearbox", "stepperonline-ad60-g10-d14"), AssemblyPart("arm plate", "bam-robotics-1-dof-arm-plate", declared_by=DESCRIPTION)))
    line = json.loads(json.dumps(to_dict(joint)))
    assert line["assembly"] == [{"role": "gearbox", "model_id": "stepperonline-ad60-g10-d14"},
                                {"role": "arm plate", "model_id": "bam-robotics-1-dof-arm-plate", "declared_by": DESCRIPTION}]
    assert from_dict(line) == joint and validate(joint) == []
    assert any("declared_by must be a string" in problem
               for problem in validate(Entity(path="j", assembly=(AssemblyPart("plate", "p", declared_by=7),))))


def test_a_line_that_links_to_the_device_row_itself_keeps_its_link(tmp_path):
    """The CAN-FD adapter's line points at the adapter, which IS the device row: relative to its device that path is "", which an
    assembly reads as "no row". The host keeps it a link (rebased onto the device's current path), never a bolted line."""

    script = tmp_path / "moteus_joint.py"
    script.write_text(ALL_PARTS)
    directory = tmp_path / "plugins.d"
    directory.mkdir()
    pages = json.dumps(json.dumps({"servo": SERVO_PAGE}))
    (directory / "moteus.toml").write_text(
        f'name = "moteus_servo"\ncommand = ["{sys.executable}", "{script}", {pages}, "{FOLDER}"]\n'
        'timeout_s = 10\nperiod_s = 10\nmatches = ["usb:0483:5740"]\n')
    host = Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton(FDCANUSB)))
    host.run_all_once()
    assembly = host.node(JOINT)["entity"]["assembly"]
    assert assembly[3] == {"role": "CAN-FD adapter", "model_id": "mjbots-fdcanusb", "path": DEVICE, "declared_by": DESCRIPTION}
    assert assembly[4] == {"role": "arm plate", "model_id": "bam-robotics-1-dof-arm-plate", "declared_by": DESCRIPTION}
    assert host.node(DEVICE) is not None, "the adapter's line opens a row that exists"
