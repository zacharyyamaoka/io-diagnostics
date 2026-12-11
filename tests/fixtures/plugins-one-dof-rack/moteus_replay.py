"""Fixture plugin: replays what driver_moteus' RobotDx plugin printed on its test bus for the one-DOF test rack (moteus_recording.json,
written by make_recording.py with plugins.d/moteus_servo.toml's own options), so RobotDx draws the rack's six boards on fdcanusb
272813EF with no hardware: CAN 1, 14, 15 moteus c1 (wrist_hardstop, wrist_free, wrist_pendulum), CAN 11-13 moteus r4.11
(can11_hinge, shoulder_free, shoulder_hardstop), each board's motor row and joint from the pinned hardware folders. A copy of
../plugins-fivebar/moteus_replay.py with this directory's recording. Stdlib only.

    <python> moteus_replay.py describe
    <python> moteus_replay.py diagnose --device usb:1-3        (paths rooted at $IO_DIAGNOSTICS_DEVICE_PATH)

Each run restamps the records to now and swings the servo's position on a slow sine, so the Motion plot draws a line. Never
touches hardware.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path

RECORDING = json.loads((Path(__file__).resolve().parent / "moteus_recording.json").read_text())
VERB = next((word for word in sys.argv[1:] if word in ("describe", "diagnose", "act")), "")
ROOT = os.environ.get("IO_DIAGNOSTICS_DEVICE_PATH", "fdcanusb-272813EF")
NOW = float(os.environ.get("IO_DIAGNOSTICS_NOW") or time.time())


def rooted(text: str) -> str:
    return text.replace("<ROOT>/", f"{ROOT}/" if ROOT else "").replace("<ROOT>", ROOT)


if VERB == "describe":
    print(json.dumps({**RECORDING["describe"], "name": "moteus_replay", "record_version": "0.2"}))
elif VERB == "diagnose" and "272813EF" not in os.environ.get("IO_DIAGNOSTICS_DEVICE", "") + " ".join(sys.argv):
    pass  # WHY: the recording is adapter 272813EF's; F1's other fdcanusb (28B3A25D) gets no rows from it
elif VERB == "diagnose":
    phase = (NOW % 20.0) / 20.0 * 2 * math.pi
    # --silent (tests/fixtures/plugins-one-dof-rack-silent): the same rack with RECORDING["silent"] (CAN 11, 12) not answering
    for record in RECORDING["diagnose_silent" if "--silent" in sys.argv else "diagnose"]:
        record = json.loads(rooted(json.dumps(record)))
        if "stamp" in record:
            record["stamp"] = NOW
        if record["record"] == "reading" and record["page"] == "can_bus":
            record["value"]["header"]["stamp"] = NOW
        elif record["record"] == "reading":
            value = record["value"]
            value["position"] = [0.8 * math.sin(phase)]  # rad: the page shows degrees
            value["velocity"] = [0.8 * 2 * math.pi / 20.0 * math.cos(phase)]
            value["header"]["stamp"] = NOW
            value["seq"] = int(NOW) % 100000
        sys.stdout.write(json.dumps(record) + "\n")
elif VERB == "act":
    print(json.dumps({"record": "action-result", "message": "the replay registers no actions"}))
    sys.exit(2)
