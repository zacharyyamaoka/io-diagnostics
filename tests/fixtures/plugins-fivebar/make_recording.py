"""Writes moteus_recording.json beside it: driver_moteus' RobotDx plugin (``describe`` + ``diagnose``, driver_moteus main as it is,
unmodified) on that repo's fake bus (no port is opened) with the five-bar arm's seven boards answering, each reporting its own
board type as its firmware does: CAN 11-13 family 0 hwrev 8 (moteus r4.11), CAN 14-17 family 2 (moteus c1). The hardware folder
is bam_robot_descriptions hardware/fivebar_arm (bam_dev_pkgs, lane/fivebar-hardware-folder 9f72e90d8), copied with its bus moved
from the arm's fdcanusb 0607623A to the F1 fixture's 272813EF (the replay draws it on F1's adapter row) and re-locked; the records'
``declared_by`` is put back to the real folder's path. Nothing else is changed. Run it inside driver_moteus' env:

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --frozen --project /home/bam/driver_moteus --group dev pytest -q --rootdir /home/bam/driver_moteus/tests -p no:cacheprovider /home/bam/io-diagnostics/tests/fixtures/plugins-fivebar/make_recording.py

WHY a copy and not the arm's own adapter serial: hardware is off until 2026-12-11 (dispatcher), F1 is the fixture with an
fdcanusb, and its serial is 272813EF; the folder applies to the adapter its bus names, so the copy names F1's.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, "/home/bam/driver_moteus/tests")

from robot_msgs.control.hardware_folder import write_lock  # noqa: E402
from test_diagnostics_contract_page import motion_bus  # noqa: E402
from test_diagnostics_plugin import SERIAL, no_real_hardware, options_for, rig, seams_for, short_reply_bounds  # noqa: E402, F401

from driver_moteus import diagnostics  # noqa: E402

FOLDER = Path(os.environ.get("FIVEBAR_FOLDER",
                             "/home/bam/bam_ws/src/dev/bam_dev_pkgs/.claude/worktrees/fivebar-hw/src/core/bam_robot_descriptions/hardware/fivebar_arm"))
SHOWN_FOLDER = "/home/bam/bam_ws/src/core/bam_robot_descriptions/hardware/fivebar_arm"
OUT = Path(__file__).resolve().parent / "moteus_recording.json"
R4_11, C1 = (0, 8), (2, 0)  # (family, hwrev) as each board's firmware reports it (driver_moteus diagnostics.MODEL_IDS)


def test_write_the_recording(rig, tmp_path):
    assert SERIAL == "272813EF"
    folder = tmp_path / "fivebar_arm"
    shutil.copytree(FOLDER, folder)
    source = (folder / "hardware.py").read_text()
    (folder / "hardware.py").write_text(source.replace('BUS = "fdcanusb:0607623A"', f'BUS = "fdcanusb:{SERIAL}"'))
    write_lock(folder)
    bus = motion_bus(11, 12, 13, 14, 15, 16, 17)
    for can_id, board in bus.boards.items():
        board.family, board.hwrev = R4_11 if can_id <= 13 else C1
    records = diagnostics.diagnose(SERIAL, options_for(rig, hardware_folder=folder, path_root="<ROOT>", inventory=None),
                                   seams_for(rig, bus))
    records = json.loads(json.dumps(records).replace(str(folder), SHOWN_FOLDER))
    OUT.write_text(json.dumps({"describe": diagnostics.describe(), "diagnose": records}, indent=1) + "\n")
    entities = {record["path"]: record for record in records if record.get("record") == "entity"}
    assert [entities[f"<ROOT>/can/{i}"]["identity"]["model_id"] for i in range(11, 18)] == ["mjbots-moteus-r4-11"] * 3 + ["mjbots-moteus-c1"] * 4
    assert [entities[f"<ROOT>/can/{i}/motor"]["identity"]["model_id"] for i in range(14, 18)] == ["aifitlab-8541438771336"] * 4
    assert [entities[f"<ROOT>/can/{i}/motor"]["identity"]["model_id"] for i in range(11, 14)] == ["jmc-60asm400-5-1024c"] * 3
    assert not [record for record in records if record.get("code") == "HardwareFolderUnreadable"]
