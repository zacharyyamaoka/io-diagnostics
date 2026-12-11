"""The cell's sorting belt as a conveyor part (lane three-parts, 2026-12-10; driver_moteus 055e17c, hardware off).

plugins.d/moteus_servo.toml passes ``--conveyor 12038DC8:51`` (the belt's adapter, driver_moteus eb0b49a): driver_moteus then adds, under CAN 51's board row, a conveyor part reached via
the board, read on robot_models' CONVEYOR page (State: Belt + Drive plots and Now; Command; Settings). Proved here on
tests/fixtures/plugins-conveyor, driver_moteus' plugin replayed from its fake bus (make_recording.py); the page is drawn by
tests/test_conveyor_part_pages.js."""

from __future__ import annotations

import tomllib

import json
import math
from pathlib import Path

import pytest
from test_host_support import FakeOs, SetClock, standard_skeleton, usb_device

from contract.record import from_dict, validate
from io_diagnostics.host import Host
from io_diagnostics.plugins import load_plugin

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "plugins-conveyor"
RECORDING = json.loads((FIXTURE / "conveyor_recording.json").read_text())


def test_the_shipped_moteus_declaration_no_longer_passes_the_belt():
    """Retired 2026-12-11 (PEP 0012; Zach: "from now on robotdx should only communicate to component via like keras component"): the
    shipped moteus declaration is a component declaration, and the driver_moteus.diagnostics flags this pinned (--conveyor 12038DC8:51) went with
    its subprocess. The export tool stays (tests below); the flags come back as component part args or an attach target."""

    declared = tomllib.loads((ROOT / "plugins.d" / "moteus_servo.toml").read_text())
    assert declared["kind"] == "component"
    assert not {"--hardware-folder", "--description-parts", "--description-path", "--conveyor"} & set(declared["command"])


def test_the_recorded_describe_declares_the_conveyor_page():
    page = RECORDING["describe"]["pages"]["conveyor"]
    assert page["title"] == "Conveyor" and [section["title"] for section in page["sections"]] == ["State", "Command", "Settings"]
    state = page["sections"][0]["panels"]
    assert [(panel["kind"], panel["title"]) for panel in state] == [("plot", "Belt"), ("plot", "Drive"), ("values", "Now")]
    assert page["sections"][1]["panels"][0]["side_effect"] == "moves"


def test_every_recorded_line_is_a_valid_record():
    for line in RECORDING["diagnose"]:
        assert validate(from_dict(line)) == [], line


FDCANUSB = usb_device("9-1", "0483", "5740", "272813EF", label="fdcanusb")
BOARD = "host/usb9/port-9-1/usb-9-1/can/51"


@pytest.fixture(scope="module")
def host():
    host = Host(plugins_dir=FIXTURE, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton(FDCANUSB)))
    host.run_all_once()
    return host


def test_the_belt_is_a_part_row_via_its_board_on_the_conveyor_page(host):
    node = host.node(f"{BOARD}/conveyor")
    assert node["entity"]["kind"] == "part" and node["entity"]["via"] == BOARD
    page = node["contract_page"]
    assert page["id"] == "conveyor" and page["problem"] == ""
    assert [section["title"] for section in page["page"]["sections"]] == ["State", "Command", "Settings"]
    value = page["value"]
    assert value["name"] == ["can51_conveyor"] and value["velocity"] == [pytest.approx(0.255 * 0.15708, rel=1e-4)]  # m/s: 40 mm/s
    assert value["effort"] == [pytest.approx(0.4 / (0.15708 / (2 * math.pi)), rel=1e-4)]  # N of belt force
    assert host.node(BOARD)["contract_page"]["id"] == "servo"  # the board keeps its own servo page
