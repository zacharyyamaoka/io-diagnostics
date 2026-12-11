"""Writes moteus_recording.json beside it: driver_moteus' RobotDx plugin (``describe`` + ``diagnose``) on that repo's fake bus (no
port is opened) with the five-bar arm's seven boards answering, each reporting its own board type as its firmware does: CAN 11-13
family 0 hwrev 8 (moteus r4.11), CAN 14-17 family 2 (moteus c1), and each answering ``conf get`` with its board type's real dump
(driver_moteus ``conf_table.image_for_model``: the r4.11's CAN 11 of 2026-11-15, the c1's W1 of 2026-11-22), so the Settings form
has the values those make. The hardware folder is the REAL one: bam_robot_descriptions hardware/bam_fb_v2 at bam_dev_pkgs
20202ff94, as plugins.d/moteus_servo.toml pins it (tools/export_description.py --hardware bam_fb_v2 --sha 20202ff94), copied with
its bus moved from the arm's fdcanusb 0607623A to the F1 fixture's 272813EF in the parent and every child (the replay draws it on
F1's adapter row) and re-locked; the records' ``declared_by`` is put back to the pinned folder's path. Run it inside driver_moteus'
env (lane fivebar-wire: driver_moteus at the sha in the recording's ``made_with``):

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --frozen --project /home/bam/driver_moteus --group dev pytest -q --rootdir /home/bam/driver_moteus/tests -p no:cacheprovider /home/bam/io-diagnostics/tests/fixtures/plugins-fivebar/make_recording.py

WHY a copy and not the arm's own adapter serial: hardware is off (dispatcher, 2026-12-10), F1 is the fixture with an fdcanusb, and
its serial is 272813EF; the folder applies to the adapter its bus names, so the copy names F1's.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, f"{os.environ.get('DRIVER', '/home/bam/driver_moteus')}/tests")  # DRIVER=<a driver_moteus checkout or worktree at the commit to record>

from robot_msgs.control.hardware_folder import write_lock  # noqa: E402
from test_diagnostics_contract_page import motion_bus  # noqa: E402
from test_diagnostics_plugin import SERIAL, no_real_hardware, options_for, rig, seams_for, short_reply_bounds  # noqa: E402, F401

from driver_moteus import diagnostics  # noqa: E402
from driver_moteus.conf_table import ConfTable, image_for_model  # noqa: E402

PINNED = "/home/bam/.local/share/io-diagnostics/hardware/bam_fb_v2@20202ff94/bam_fb_v2"
FOLDER = Path(os.environ.get("FIVEBAR_FOLDER", PINNED))
SHOWN_FOLDER = PINNED
OUT = Path(__file__).resolve().parent / "moteus_recording.json"
# WHY each board answers its folder entry's uuid (lane uuid-check, 2026-12-11; driver_moteus 691f0f6): the driver now compares a board's uuid
# with the uuid_prefix its folder joint pins and drops the folder's rows from a board that contradicts it; the fake bus's default uuid would
# flag all seven. The prefixes are the pinned folder's own (hardware/bam_fb_v2/<joint>/hardware.py identity.uuid_prefix).
PREFIX = {11: "e00da862", 12: "d9ec7ed3", 13: "192551cb", 14: "9cd166fc", 15: "d28a8925", 16: "023d17cd", 17: "77379398"}
R4_11, C1 = (0, 8), (2, 0)  # (family, hwrev) as each board's firmware reports it (driver_moteus diagnostics.MODEL_IDS)


def board_config(model_id: str, can_id: int) -> dict[str, str]:
    """What a board of this type answers to the plugin's ``conf get``: its type's real dump, its own id."""

    table = ConfTable.from_image(image_for_model(model_id))
    values = {key.moteus: repr(float(table[key.moteus])) for key in diagnostics.CONFIG_KEYS if key.moteus in table.keys()}
    return {**values, "id.id": str(can_id)}


def test_write_the_recording(rig, tmp_path):
    assert SERIAL == "272813EF"
    folder = tmp_path / "bam_fb_v2"
    shutil.copytree(FOLDER, folder)
    for source in folder.rglob("hardware.py"):
        source.write_text(source.read_text().replace('BUS = "fdcanusb:0607623A"', f'BUS = "fdcanusb:{SERIAL}"'))
    write_lock(folder)
    bus = motion_bus(11, 12, 13, 14, 15, 16, 17)
    for can_id, board in bus.boards.items():
        board.family, board.hwrev = R4_11 if can_id <= 13 else C1
        board.config = {**board.config, **board_config("mjbots-moteus-r4-11" if can_id <= 13 else "mjbots-moteus-c1", can_id)}
        board.uuid = bytes.fromhex(PREFIX[can_id]) + bytes(range(1, 13))
    records = diagnostics.diagnose(SERIAL, options_for(rig, hardware_folder=folder, path_root="<ROOT>", inventory=None),
                                   seams_for(rig, bus))
    records = json.loads(json.dumps(records).replace(str(folder), SHOWN_FOLDER))
    made_with = subprocess.run(["git", "-C", str(Path(diagnostics.__file__).resolve().parent), "rev-parse", "--short", "HEAD"],
                               capture_output=True, text=True).stdout.strip()
    OUT.write_text(json.dumps({"made_with": f"driver_moteus {made_with}", "describe": diagnostics.describe(), "diagnose": records},
                              indent=1) + "\n")
    entities = {record["path"]: record for record in records if record.get("record") == "entity"}
    assert [entities[f"<ROOT>/can/{i}"]["identity"]["model_id"] for i in range(11, 18)] == ["mjbots-moteus-r4-11"] * 3 + ["mjbots-moteus-c1"] * 4
    assert [entities[f"<ROOT>/can/{i}/motor"]["identity"]["model_id"] for i in range(14, 18)] == ["steadywin-gim4305-10"] * 4
    assert [entities[f"<ROOT>/can/{i}/motor"]["identity"]["model_id"] for i in range(11, 14)] == ["jmc-60asm400-5-1024c"] * 3
    assert entities["<ROOT>/can/14/motor"]["name"] == "SteadyWin GIM4305-10 motor"
    assert [f"<ROOT>/can/{i}/{name}" in entities for i, name in zip(range(11, 18), ("j1", "j2", "c1", "w1", "w2", "w3", "claw"))] == [True] * 7
    readings = {record["path"]: record for record in records if record.get("record") == "reading"}
    assert readings["<ROOT>/can/14"]["sources"]["settings"]["max_effort"] > 0
    assert not [record for record in records if record.get("code") == "HardwareFolderUnreadable"]
