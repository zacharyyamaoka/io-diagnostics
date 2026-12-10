"""Fixture plugin: replays what driver_moteus' RobotDx plugin printed on its test bus (moteus_recording.json), so RobotDx draws
a moteus board's contract page (robot_models SERVO: State / Command / Settings) with no hardware. Stdlib only.

    <python> moteus_replay.py describe
    <python> moteus_replay.py diagnose --device usb:1-3        (paths rooted at $IO_DIAGNOSTICS_DEVICE_PATH)

The recording is driver_moteus abb7a42's ``diagnose`` on tests/test_diagnostics_contract_page.py's fake bus: CAN 11 with the
pendulum_can11 hardware folder (bam_robot_descriptions hardware/pendulum_can11), so the board's joint is ``can11_hinge`` and its
motor (jmc-60asm200-5-1024c) is a row reached via the board (io-diagnostics PEP 0007). Each run restamps the records to now and
swings the position on a slow sine, so the Motion plot draws a line. Never touches hardware.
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
    for record in RECORDING["diagnose"]:
        record = json.loads(rooted(json.dumps(record)))
        if "stamp" in record:
            record["stamp"] = NOW
        if record["record"] == "reading":
            value = record["value"]
            value["position"] = [0.8 * math.sin(phase)]  # rad: the page shows degrees
            value["velocity"] = [0.8 * 2 * math.pi / 20.0 * math.cos(phase)]
            value["header"]["stamp"] = NOW
            value["seq"] = int(NOW) % 100000
        sys.stdout.write(json.dumps(record) + "\n")
elif VERB == "act":
    print(json.dumps({"record": "action-result", "message": "the replay registers no actions"}))
    sys.exit(2)
