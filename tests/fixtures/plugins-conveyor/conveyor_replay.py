"""Fixture plugin: replays what driver_moteus' RobotDx plugin printed with ``--conveyor 51`` on its fake bus (conveyor_recording.json,
written by make_recording.py), so RobotDx draws the cell's sorting belt with no hardware: CAN 51's board row and, via it, the
conveyor part on robot_models' CONVEYOR page (State: Belt and Drive plots, Now; Command; Settings). Stdlib only.

    <python> conveyor_replay.py describe
    <python> conveyor_replay.py diagnose --device usb:1-3        (paths rooted at $IO_DIAGNOSTICS_DEVICE_PATH)

Each run restamps the records to now and moves the belt on at its recorded 40 mm/s (the board's output turning at 0.255 rev/s), so
the Belt plot draws a rising travel line and a flat speed. Never touches hardware.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path

RECORDING = json.loads((Path(__file__).resolve().parent / "conveyor_recording.json").read_text())
VERB = next((word for word in sys.argv[1:] if word in ("describe", "diagnose", "act")), "")
ROOT = os.environ.get("IO_DIAGNOSTICS_DEVICE_PATH", "fdcanusb-272813EF")
NOW = float(os.environ.get("IO_DIAGNOSTICS_NOW") or time.time())
M_PER_RAD = math.pi * 0.050 / (2 * math.pi)  # the cell belt: 0.15708 m per output revolution


def rooted(text: str) -> str:
    return text.replace("<ROOT>/", f"{ROOT}/" if ROOT else "").replace("<ROOT>", ROOT)


if VERB == "describe":
    print(json.dumps({**RECORDING["describe"], "name": "conveyor_replay", "record_version": "0.2"}))
elif VERB == "diagnose" and "272813EF" not in os.environ.get("IO_DIAGNOSTICS_DEVICE", "") + " ".join(sys.argv):
    pass  # WHY: the recording is adapter 272813EF's; F1's other fdcanusb gets no rows from it
elif VERB == "diagnose":
    for record in RECORDING["diagnose"]:
        record = json.loads(rooted(json.dumps(record)))
        if "stamp" in record:
            record["stamp"] = NOW
        if record["record"] == "reading":
            value = record["value"]
            if isinstance(value.get("header"), dict):
                value["header"]["stamp"] = NOW
            velocity = (value.get("velocity") or [None])[0]
            if record["page"] in ("servo", "conveyor") and velocity is not None:
                value["position"] = [velocity * (NOW % 600.0)]  # rad or m: the travel keeps rising at the recorded speed
        sys.stdout.write(json.dumps(record) + "\n")
elif VERB == "act":
    print(json.dumps({"record": "action-result", "message": "the replay registers no actions"}))
    sys.exit(2)
