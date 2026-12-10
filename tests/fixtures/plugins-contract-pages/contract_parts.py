"""Fixture plugin for contract pages (docs/contract-pages.md): a servo behind the F1 fixture's fdcanusb and the F1 RealSense, each
reported with a ``reading`` drawn with robot_models' own page (contract_pages.json, made by tools/contract_page_fixtures.py from
SERVO and CAMERA_RGBD). Stdlib only; never touches hardware.

    <python> contract_parts.py --role servo  describe
    <python> contract_parts.py --role servo  diagnose --device usb:1-3
    <python> contract_parts.py --role camera diagnose --device usb:6-1

``servo``: the adapter ``""``, a ``can`` bus and the board ``can/11`` (joint j2), whose reading moves on a slow sine every run so
the Motion plot draws a line. ``camera``: the RealSense itself (``""``), its reading the RGBD frame's metadata (the pixels are a
payload: shape and type only); its page carries a Custom "Gimbal pad" panel no RobotDx plugin draws (skipped by the renderer).
"""

from __future__ import annotations

import copy
import json
import math
import os
import sys
import time
from pathlib import Path

SCHEMA = "diagnostics-record/0"
ARGS = sys.argv[1:]
ROLE = ARGS[ARGS.index("--role") + 1] if "--role" in ARGS else "servo"
VERB = next((word for word in ARGS if word in ("describe", "diagnose", "act")), "")
DATA = json.loads((Path(__file__).resolve().parent / "contract_pages.json").read_text())
NOW = float(os.environ.get("IO_DIAGNOSTICS_NOW") or time.time())


def emit(**record) -> None:
    sys.stdout.write(json.dumps({"schema": SCHEMA, **record}) + "\n")


if VERB == "describe":
    page = "servo" if ROLE == "servo" else "camera/rgbd"
    print(json.dumps({"name": f"contract_{ROLE}", "version": "0.1", "schema": SCHEMA, "record_version": "0.2", "actions": [],
                      "matches": ["usb:0483:5740"] if ROLE == "servo" else ["usb:8086:0b5b"],
                      "contract": page, "pages": {page: DATA["pages"][page]}}))
elif VERB == "diagnose" and ROLE == "servo":
    value = copy.deepcopy(DATA["readings"]["servo"])
    phase = (time.time() % 20.0) / 20.0 * 2 * math.pi
    value["position"] = [0.6 * math.sin(phase)]  # rad: the page shows degrees
    value["velocity"] = [0.6 * 2 * math.pi / 20.0 * math.cos(phase)]
    value["temperature"], value["voltage"], value["fault"], value["seq"] = 38.5, 24.1, 0, int(time.time()) % 100000
    value["header"]["stamp"] = NOW
    emit(record="entity", path="can", name="CAN bus", kind="bus", via="")
    emit(record="entity", path="can/11", name="CAN 11 · j2", kind="node", via="can")
    emit(record="status", path="can/11", name="CAN 11: comms", level="ok", message="answers (fixture)", stamp=NOW, expected_period_s=30,
         source="contract_servo")
    emit(record="reading", path="can/11", page="servo", stamp=NOW, expected_period_s=30, source="contract_servo", value=value)
elif VERB == "diagnose":
    value = copy.deepcopy(DATA["readings"]["camera/rgbd"])
    emit(record="status", path="", name="D405: comms", level="ok", message="answers (fixture)", stamp=NOW, expected_period_s=30,
         source="contract_camera")
    emit(record="reading", path="", page="camera/rgbd", stamp=NOW, expected_period_s=30, source="contract_camera", value=value)
elif VERB == "act":
    print(json.dumps({"record": "action-result", "message": "the fixture registers no actions"}))
    sys.exit(2)
sys.stdout.flush()
