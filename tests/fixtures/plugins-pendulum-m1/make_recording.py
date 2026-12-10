"""Writes moteus_recording.json beside it: driver_moteus' RobotDx plugin (``describe`` + ``diagnose``) on that repo's fake bus
(tests/test_diagnostics_plugin.py: no port is opened) with CAN 11 answering and the REAL pendulum_can11 hardware folder, paths
rooted at ``<ROOT>`` (moteus_replay.py swaps in the device row). Run it as a pytest file inside driver_moteus' env:

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --frozen --project /home/bam/driver_moteus --group dev pytest -q --rootdir /home/bam/driver_moteus/tests -p no:cacheprovider /home/bam/io-diagnostics/tests/fixtures/plugins-pendulum-m1/make_recording.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "/home/bam/driver_moteus/tests")

from test_diagnostics_contract_page import motion_bus  # noqa: E402
from test_diagnostics_plugin import no_real_hardware, options_for, rig, seams_for, short_reply_bounds  # noqa: E402, F401

from driver_moteus import diagnostics  # noqa: E402

FOLDER = Path("/home/bam/bam_ws/src/core/bam_robot_descriptions/hardware/pendulum_can11")
OUT = Path(__file__).resolve().parent / "moteus_recording.json"


def test_write_the_recording(rig):
    records = diagnostics.diagnose("272813EF", options_for(rig, hardware_folder=FOLDER, path_root="<ROOT>", inventory=None),
                                   seams_for(rig, motion_bus(11)))
    described = diagnostics.describe()
    OUT.write_text(json.dumps({"describe": described, "diagnose": records}, indent=1) + "\n")
    assert any(record.get("kind") == "joint" for record in records)
    assert any(record["record"] == "reading" and record["page"] == "can_bus" for record in records)
