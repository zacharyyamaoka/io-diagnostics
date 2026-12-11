"""Writes conveyor_recording.json beside it: driver_moteus' RobotDx plugin (``describe`` + ``diagnose``, driver_moteus main @ 055e17c
as it is, unmodified) on that repo's fake bus (no port is opened) with ONE board answering, CAN 51, run with ``--conveyor 51`` as
plugins.d/moteus_servo.toml passes it: the cell's sorting belt (a moteus behind its 20:1 gearmotor, a 50 mm roller, 0.15708 m per
output revolution). The fake board turns at 0.255 rev/s, the belt's 40 mm/s idle forward (hyper_rgb belt protocol), against 0.4 N.m.
WHY expect_ids=(51,): driver_moteus scans CAN 1-32 (SCAN_RANGE) and queries a board above that only when the rack inventory or
the expected setup names it on that adapter; ``--conveyor`` alone does not (a gap reported to driver_moteus, 2026-12-10). The real
12038DC8 adapter needs the same: its expected setup naming board 51. The replay (conveyor_replay.py) draws it on fixture F1's fdcanusb 272813EF. Run it inside driver_moteus' env:

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/arm_motion_bench/scripts/no_device_run.py -- uv run --frozen --project /home/bam/driver_moteus --group dev pytest -q --rootdir /home/bam/driver_moteus/tests -p no:cacheprovider /home/bam/io-diagnostics/tests/fixtures/plugins-conveyor/make_recording.py

WHY the fake bus and not the firmware twin: diagnose's records are what this page shows, and driver_moteus' own conveyor tests
(tests/test_diagnostics_conveyor_page.py) prove them on this same fake bus; hardware is off (2026-12-10).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "/home/bam/driver_moteus/tests")

import test_diagnostics_contract_page as motion  # noqa: E402
from test_diagnostics_contract_page import motion_bus  # noqa: E402
from test_diagnostics_plugin import SERIAL, no_real_hardware, options_for, rig, seams_for, short_reply_bounds  # noqa: E402, F401

from driver_moteus import diagnostics  # noqa: E402

OUT = Path(__file__).resolve().parent / "conveyor_recording.json"
BELT = 51


def test_write_the_recording(rig):
    assert SERIAL == "272813EF"
    motion.MOTION[BELT] = (2.0, 0.255, 0.4)  # output rev, rev/s, N.m
    records = diagnostics.diagnose(SERIAL, options_for(rig, conveyors=(str(BELT),), expect_ids=(BELT,), path_root="<ROOT>", inventory=None),
                                   seams_for(rig, motion_bus(BELT)))
    OUT.write_text(json.dumps({"describe": diagnostics.describe(), "diagnose": records}, indent=1) + "\n")
    paths = {record["path"] for record in records if record.get("record") == "entity"}
    assert f"<ROOT>/can/{BELT}/conveyor" in paths
    (belt,) = [r for r in records if r.get("record") == "reading" and r.get("page") == "conveyor"]
    assert abs(belt["value"]["velocity"][0] - 0.04) < 0.001  # m/s
