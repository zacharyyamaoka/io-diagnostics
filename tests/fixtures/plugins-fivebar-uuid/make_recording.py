"""Writes moteus_recording.json beside it: driver_moteus' RobotDx plugin (``describe`` + ``diagnose``) on that repo's fake bus (no
port is opened) with the five-bar arm's seven boards answering, two of them NOT the board the folder expects:

  - CAN 15 (the folder's w2, uuid_prefix d28a8925) answers with the rack's wrist_pendulum uuid 3d5b7053-3d4b-4ec5-82a6-5e78b8e27973:
    driver_moteus flags it ``BoardUuidMismatch`` (warn) and gives it NONE of the folder's motor / joint rows;
  - CAN 14 (w1, uuid_prefix 9cd166fc) answers with no readable uuid (no UUID registers, an empty ``conf enumerate uuid``): ``BoardUuidUnread``
    (unknown), and it KEEPS the folder's rows (nothing contradicts it);
  - the other five boards answer the uuid their folder entry pins (so they carry no uuid status at all).

WHY the options come from the SHIPPED config (lane uuid-check, 2026-12-11): the plugin's argv is read out of plugins.d/moteus_servo.toml
and parsed by driver_moteus' own ``build_parser`` + ``_options``, so the options reach diagnose exactly as the host passes them (the
--description-parts map and path, --conveyor, --loaded-ids ...). Only the --hardware-folder list differs: the shipped one pins three
folders (pendulum_can11, bam_fb_v2, one_dof_test_rack); the rack's two name this fixture's fdcanusb 272813EF and CAN 11-15 as well, so
beside them CAN 15 could not say which unit it is. The five-bar folder is the pinned bam_fb_v2@20202ff94 copied with its bus moved
from the arm's fdcanusb 0607623A to 272813EF (the fixture F1's adapter), re-locked, its ``declared_by`` put back to the pinned path
(as plugins-fivebar does). Machine files (inventory, firmware cache, bus lock, moteus_tool) are the test rig's.

Run it inside driver_moteus' env, at the driver commit the recording names (DRIVER=<a checkout or worktree of driver_moteus>):

    env -u VIRTUAL_ENV DRIVER=/home/bam/driver_moteus /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --frozen --project $DRIVER --group dev pytest -q --rootdir $DRIVER/tests -p no:cacheprovider /home/bam/io-diagnostics/tests/fixtures/plugins-fivebar-uuid/make_recording.py

(the env var is read by this file: DRIVER_TESTS=<driver>/tests; MOTEUS_SERVO_TOML=<path> reads another copy of the config.)
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

DRIVER = os.environ.get("DRIVER", "/home/bam/driver_moteus")
sys.path.insert(0, f"{DRIVER}/tests")

from robot_msgs.control.hardware_folder import write_lock  # noqa: E402
from test_diagnostics_contract_page import motion_bus  # noqa: E402
from test_diagnostics_plugin import SERIAL, no_real_hardware, options_for, rig, seams_for, short_reply_bounds  # noqa: E402, F401

from driver_moteus import diagnostics  # noqa: E402
from driver_moteus.conf_table import ConfTable, image_for_model  # noqa: E402

HERE = Path(__file__).resolve().parent
SHIPPED = Path(os.environ.get("MOTEUS_SERVO_TOML", HERE.parents[2] / "plugins.d" / "moteus_servo.toml"))
PINNED = "/home/bam/.local/share/io-diagnostics/hardware/bam_fb_v2@20202ff94/bam_fb_v2"
FOLDER = Path(os.environ.get("FIVEBAR_FOLDER", PINNED))
OUT = HERE / "moteus_recording.json"
R4_11, C1 = (0, 8), (2, 0)  # (family, hwrev) as each board's firmware reports it (driver_moteus diagnostics.MODEL_IDS)
JOINTS = {11: "j1", 12: "j2", 13: "c1", 14: "w1", 15: "w2", 16: "w3", 17: "claw"}
# each joint's uuid_prefix in the pinned folder (identity={"uuid_prefix": ...}); a board answering it carries no uuid status
PREFIX = {11: "e00da862", 12: "d9ec7ed3", 13: "192551cb", 14: "9cd166fc", 15: "d28a8925", 16: "023d17cd", 17: "77379398"}
WRIST_PENDULUM_UUID = bytes.fromhex("3d5b70533d4b4ec582a65e78b8e27973")  # the rack's CAN 15, uuid_prefix 3d5b7053
WRONG, UNREAD = 15, 14


def board_config(model_id: str, can_id: int) -> dict[str, str]:
    table = ConfTable.from_image(image_for_model(model_id))
    values = {key.moteus: repr(float(table[key.moteus])) for key in diagnostics.CONFIG_KEYS if key.moteus in table.keys()}
    return {**values, "id.id": str(can_id)}


def shipped_argv() -> list[str]:
    command = tomllib.loads(SHIPPED.read_text())["command"]
    return command[command.index("driver_moteus.diagnostics") + 1:]


def test_write_the_recording(rig, tmp_path):
    assert SERIAL == "272813EF"
    folder = tmp_path / "bam_fb_v2"
    shutil.copytree(FOLDER, folder)
    for source in folder.rglob("hardware.py"):
        source.write_text(source.read_text().replace('BUS = "fdcanusb:0607623A"', f'BUS = "fdcanusb:{SERIAL}"'))
    write_lock(folder)
    argv = shipped_argv()
    assert PINNED in argv, "the shipped config no longer pins bam_fb_v2@20202ff94"
    shipped = diagnostics._options(diagnostics.build_parser().parse_args([*argv, "diagnose", "--device", SERIAL]), {})
    test_rig = options_for(rig, inventory=None)
    options = dataclasses.replace(shipped, path_root="<ROOT>", inventory=None, hardware_folder=folder,
                                  firmware_cache=test_rig.firmware_cache, bus_lock=test_rig.bus_lock, moteus_tool=test_rig.moteus_tool,
                                  firmware_updater=test_rig.firmware_updater, config_dir=test_rig.config_dir,
                                  queries=test_rig.queries, timeout_s=test_rig.timeout_s)
    bus = motion_bus(*JOINTS)
    for can_id, board in bus.boards.items():
        board.family, board.hwrev = R4_11 if can_id <= 13 else C1
        board.config = {**board.config, **board_config("mjbots-moteus-r4-11" if can_id <= 13 else "mjbots-moteus-c1", can_id)}
        board.uuid = bytes.fromhex(PREFIX[can_id]) + bytes(range(1, 13))
    bus.boards[WRONG].uuid = WRIST_PENDULUM_UUID
    bus.boards[UNREAD].uuid, bus.boards[UNREAD].uuid_registers = b"", False  # no register answers, ``conf enumerate uuid`` lists nothing
    records = diagnostics.diagnose(SERIAL, options, seams_for(rig, bus))
    records = json.loads(json.dumps(records).replace(str(folder), PINNED))
    made_with = subprocess.run(["git", "-C", str(Path(diagnostics.__file__).resolve().parent), "rev-parse", "--short", "HEAD"],
                               capture_output=True, text=True).stdout.strip()
    OUT.write_text(json.dumps({"made_with": f"driver_moteus {made_with}", "options": argv, "describe": diagnostics.describe(),
                               "diagnose": records}, indent=1) + "\n")
    entities = {record["path"]: record for record in records if record.get("record") == "entity"}
    checks = {record["path"]: record for record in records if record.get("record") == "status" and record["name"].endswith(": uuid")}
    assert set(checks) == {f"<ROOT>/can/{WRONG}", f"<ROOT>/can/{UNREAD}"}, sorted(checks)
    assert (checks[f"<ROOT>/can/{WRONG}"]["level"], checks[f"<ROOT>/can/{WRONG}"]["code"]) == ("warn", "BoardUuidMismatch")
    assert (checks[f"<ROOT>/can/{UNREAD}"]["level"], checks[f"<ROOT>/can/{UNREAD}"]["code"]) == ("unknown", "BoardUuidUnread")
    assert not [path for path in entities if path.startswith(f"<ROOT>/can/{WRONG}/")], "the wrong board kept the folder's rows"
    assert f"<ROOT>/can/{UNREAD}/motor" in entities and f"<ROOT>/can/{UNREAD}/w1" in entities
    for can_id in (11, 12, 13, 16, 17):
        assert f"<ROOT>/can/{can_id}/motor" in entities and f"<ROOT>/can/{can_id}/{JOINTS[can_id]}" in entities
    assert not [record for record in records if record.get("code") == "HardwareFolderUnreadable"]
