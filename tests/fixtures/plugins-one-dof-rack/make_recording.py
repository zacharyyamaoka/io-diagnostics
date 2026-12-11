"""Writes moteus_recording.json beside it: driver_moteus' RobotDx plugin (``describe`` + ``diagnose``) on that repo's fake bus (no
port is opened) with the one-DOF test rack's six boards answering on its fdcanusb 272813EF, each reporting its own board type as
its firmware does: CAN 1, 14, 15 family 2 (moteus c1), CAN 11-13 family 0 hwrev 8 (moteus r4.11), each answering ``conf get`` with
its board type's real dump (driver_moteus ``conf_table.image_for_model``).

WHY the options come from the SHIPPED config (lane rack-pages, 2026-12-11): the plugin's argv is read out of
plugins.d/moteus_servo.toml and parsed by driver_moteus' own ``build_parser`` + ``_options``, so every --hardware-folder it pins
(pendulum_can11@8259aa9da, bam_fb_v2@20202ff94, one_dof_test_rack@8259aa9da) and the rack's per-joint --description-parts map
(one_dof_test_rack_parts:JOINT_PARTS @ 8259aa9da) reach diagnose exactly as
the host passes them, unedited (no copy, no re-bus: the rack's folders already name 272813EF). Only this machine's files are swapped
for the test rig's (inventory off, so no board is "expected" from an old snapshot; firmware cache, bus lock, moteus_tool, config
dir), and the path root is ``<ROOT>`` (moteus_replay.py swaps in the device row). Run it inside driver_moteus' env:

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --frozen --project /home/bam/driver_moteus --group dev pytest -q --rootdir /home/bam/driver_moteus/tests -p no:cacheprovider /home/bam/io-diagnostics/tests/fixtures/plugins-one-dof-rack/make_recording.py

(MOTEUS_SERVO_TOML=<path> reads another copy of the config, e.g. a worktree's.)
"""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, f"{os.environ.get('DRIVER', '/home/bam/driver_moteus')}/tests")  # DRIVER=<a driver_moteus checkout or worktree at the commit to record>

from test_diagnostics_contract_page import motion_bus  # noqa: E402
from test_diagnostics_plugin import SERIAL, no_real_hardware, options_for, rig, seams_for, short_reply_bounds  # noqa: E402, F401

from driver_moteus import diagnostics  # noqa: E402
from driver_moteus.conf_table import ConfTable, image_for_model  # noqa: E402

HERE = Path(__file__).resolve().parent
SHIPPED = Path(os.environ.get("MOTEUS_SERVO_TOML", HERE.parents[2] / "plugins.d" / "moteus_servo.toml"))
OUT = HERE / "moteus_recording.json"
RACK = "/home/bam/.local/share/io-diagnostics/hardware/one_dof_test_rack@8259aa9da/one_dof_test_rack"
# WHY a second run with two boards silent (lane rack-gaps, 2026-12-11; driver_moteus 61c9ae7): the boards a hardware folder wires
# to 272813EF are expected by it, so a silent one says "expected by hardware folder <name> (<its can_id citation>)". CAN 12 (a
# one_dof_test_rack child) and CAN 11 (pendulum_can11) cover both folders. Written as "diagnose_silent" (moteus_replay.py --silent).
SILENT = (11, 12)
SIGNS = {1: (1, "measured"), 11: (1, "nominal"), 12: (-1, "measured"), 13: (-1, "measured"), 14: (-1, "measured"), 15: (1, "nominal")}
R4_11, C1 = (0, 8), (2, 0)  # (family, hwrev) as each board's firmware reports it (driver_moteus diagnostics.MODEL_IDS)
# WHY each board answers its folder entry's uuid (lane uuid-check, 2026-12-11; driver_moteus 691f0f6): the driver compares a board's uuid with
# the uuid_prefix its folder joint pins and drops the folder's rows from a board that contradicts it; the fake bus's default uuid would flag all six.
PREFIX = {1: "32bb145a", 11: "e68d08fb", 12: "3beb3655", 13: "2c4971e7", 14: "c3414184", 15: "3d5b7053"}
C1_IDS, R4_IDS = (1, 14, 15), (11, 12, 13)
JOINTS = {1: "wrist_hardstop", 11: "can11_hinge", 12: "shoulder_free", 13: "shoulder_hardstop", 14: "wrist_free", 15: "wrist_pendulum"}


def shipped_argv() -> list[str]:
    """The diagnose options plugins.d/moteus_servo.toml passes, everything after ``-m driver_moteus.diagnostics``."""

    command = tomllib.loads(SHIPPED.read_text())["command"]
    return command[command.index("driver_moteus.diagnostics") + 1:]


def board_config(model_id: str, can_id: int) -> dict[str, str]:
    table = ConfTable.from_image(image_for_model(model_id))
    values = {key.moteus: repr(float(table[key.moteus])) for key in diagnostics.CONFIG_KEYS if key.moteus in table.keys()}
    return {**values, "id.id": str(can_id)}


def test_write_the_recording(rig):
    assert SERIAL == "272813EF"
    argv = shipped_argv()
    assert RACK in argv, "the shipped config no longer pins one_dof_test_rack@8259aa9da"
    shipped = diagnostics._options(diagnostics.build_parser().parse_args([*argv, "diagnose", "--device", SERIAL]), {})
    test_rig = options_for(rig, inventory=None)
    options = dataclasses.replace(shipped, path_root="<ROOT>", inventory=None, firmware_cache=test_rig.firmware_cache,
                                  bus_lock=test_rig.bus_lock, moteus_tool=test_rig.moteus_tool,
                                  firmware_updater=test_rig.firmware_updater, config_dir=test_rig.config_dir,
                                  queries=test_rig.queries, timeout_s=test_rig.timeout_s)
    def run(*answering):
        bus = motion_bus(*answering)
        for can_id, board in bus.boards.items():
            model = "mjbots-moteus-c1" if can_id in C1_IDS else "mjbots-moteus-r4-11"
            board.family, board.hwrev = C1 if can_id in C1_IDS else R4_11
            board.config = {**board.config, **board_config(model, can_id)}
            board.uuid = bytes.fromhex(PREFIX[can_id]) + bytes(range(1, 13))
        return diagnostics.diagnose(SERIAL, options, seams_for(rig, bus))

    records = run(*C1_IDS, *R4_IDS)
    silent = run(*[can_id for can_id in (*C1_IDS, *R4_IDS) if can_id not in SILENT])
    made_with = subprocess.run(["git", "-C", str(Path(diagnostics.__file__).resolve().parent), "rev-parse", "--short", "HEAD"],
                               capture_output=True, text=True).stdout.strip()
    OUT.write_text(json.dumps({"made_with": f"driver_moteus {made_with}", "options": argv, "describe": diagnostics.describe(),
                               "diagnose": records, "silent": list(SILENT), "diagnose_silent": silent}, indent=1) + "\n")
    entities = {record["path"]: record for record in records if record.get("record") == "entity"}
    assert [entities[f"<ROOT>/can/{i}"]["identity"]["model_id"] for i in (1, 14, 15)] == ["mjbots-moteus-c1"] * 3
    assert [entities[f"<ROOT>/can/{i}"]["identity"]["model_id"] for i in (11, 12, 13)] == ["mjbots-moteus-r4-11"] * 3
    for can_id, joint in JOINTS.items():
        assert f"<ROOT>/can/{can_id}/motor" in entities, can_id
        assert f"<ROOT>/can/{can_id}/{joint}" in entities, can_id
    assert not [record for record in records + silent if record.get("code") in ("HardwareFolderUnreadable", "DescriptionPartsUnreadable")]
    readings = {record["path"]: record for record in records if record.get("record") == "reading" and record.get("page") == "servo"}
    for can_id, (sign, provenance) in SIGNS.items():
        joint = readings[f"<ROOT>/can/{can_id}"]["sources"]["joint"]
        assert (joint["name"], joint["sign"], joint["sign_provenance"]) == (JOINTS[can_id], sign, provenance), (can_id, joint)
    assert entities["<ROOT>/can/15/motor"]["name"] == "SteadyWin GIM motor (model unidentified)"
    for can_id in SILENT:
        board = next(record for record in silent if record.get("record") == "status" and record.get("path") == f"<ROOT>/can/{can_id}"
                     and record.get("code") == "BoardNotAnswering")
        assert "expected by hardware folder " in board["message"], board["message"]
