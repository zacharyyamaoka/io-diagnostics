"""Fixture plugin: replays what driver_moteus' RobotDx plugin printed on its test bus for the five-bar arm (moteus_recording.json,
written by make_recording.py), so RobotDx draws the arm's seven boards with no hardware: CAN 11-13 moteus r4.11 with their JMC
60ASM400 motors, CAN 14-17 moteus c1 with their SteadyWin GIM4305-10 motors (rows via each board, from the bam_fb_v2 hardware
folder), each board's joint (j1 j2 c1 w1 w2 w3 claw) and its servo page, its Settings with the board's values. A copy of ../plugins-pendulum-m1/moteus_replay.py with
this directory's recording. Stdlib only.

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
    for record in RECORDING["diagnose"]:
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
