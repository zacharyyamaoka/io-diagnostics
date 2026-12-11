"""Fixture plugin: replays what the shipped declarations plugins.d/driver_hikrobot.toml, driver_chnspec.toml and driver_iot_relay.toml
printed on their drivers' firmware twins (three_parts_recording.json, written by make_recording.py), so RobotDx draws the line-scan
camera, the hyperspectral camera and the workcell lamps with no driver installed. Stdlib only; never touches hardware.

    <python> three_parts_replay.py --plugin driver_iot_relay describe
    <python> three_parts_replay.py --plugin driver_iot_relay diagnose --device <host id>
    <python> three_parts_replay.py --plugin driver_iot_relay act --device <host id> --action switch_on (--dry-run | --confirm TOKEN)

Each diagnose restamps the records to now. An act answers what the driver answered on its twin, its exit code included
(all three lamp acts exit 0 since driver_iot_relay d0c2299; a driver crash would replay as its exit code and last stderr line).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

RECORDING = json.loads((Path(__file__).resolve().parent / "three_parts_recording.json").read_text())


def option(args: list[str], name: str) -> str | None:
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None


def rooted(records: list[dict], device: str) -> list[dict]:
    return json.loads(json.dumps(records).replace("@DEVICE@", device or "host"))


def main(argv: list[str]) -> int:
    entry = RECORDING[option(argv, "--plugin")]
    verb = next((word for word in argv if word in ("describe", "diagnose", "act")), "")
    device = option(argv, "--device") or ""
    if verb == "describe":
        print(json.dumps(entry["describe"]))
        return 0
    if verb == "diagnose":
        now = float(os.environ.get("IO_DIAGNOSTICS_NOW") or time.time())
        for record in rooted(entry["diagnose"], device):
            if "stamp" in record:
                record["stamp"] = now
            if record.get("record") == "reading" and isinstance(record["value"].get("header"), dict):
                record["value"]["header"]["stamp"] = now
            print(json.dumps(record))
        return 0
    if verb == "act":
        act = entry["act"].get(option(argv, "--action") or "")
        if act is None:
            print(json.dumps({"schema": "diagnostics-record/0", "record": "action-result", "ok": False, "code": "NoSuchAction",
                              "message": "the replay recorded no such action"}))
            return 3
        if "--dry-run" in argv:
            for record in rooted(act["dry_run"], device):
                print(json.dumps(record))
            return 0
        if option(argv, "--confirm") != act["confirm_token"]:
            print(json.dumps({"schema": "diagnostics-record/0", "record": "action-result", "ok": False, "code": "NotConfirmed",
                              "message": f"pass --confirm {act['confirm_token']}"}))
            return 3
        for record in rooted(act["run"], device):
            print(json.dumps(record))
        if act["stderr"]:
            print(act["stderr"], file=sys.stderr)
        return act["exit"]
    print("usage: three_parts_replay.py --plugin NAME describe|diagnose|act ...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
