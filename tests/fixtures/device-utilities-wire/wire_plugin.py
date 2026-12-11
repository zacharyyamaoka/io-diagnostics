"""Fixture plugin for tests/test_device_utilities_wire.py: a stand-in for the component subscriber of an fdcanusb's owner. Stdlib only;
never touches hardware. ``act`` answers one action-result naming the argv it got, so a test sees which utility ran and how.

    <python> wire_plugin.py describe | diagnose --device usb:1-3 | act --device usb:1-3 --action check_comms --path "" [--dry-run]

``$WIRE_LOG`` (a file) gets one JSON line per verb (verb, argv) so a test can see what ran.
"""

from __future__ import annotations

import json
import os
import sys
import time

SCHEMA = "diagnostics-record/0"
ARGS = sys.argv[1:]
VERB = next((word for word in ARGS if word in ("describe", "diagnose", "act", "probe")), "")


def log(verb: str) -> None:
    if os.environ.get("WIRE_LOG"):
        with open(os.environ["WIRE_LOG"], "a", encoding="utf-8") as stream:
            stream.write(json.dumps({"verb": verb, "argv": ARGS}) + "\n")


def value(flag: str) -> str | None:
    return ARGS[ARGS.index(flag) + 1] if flag in ARGS[:-1] else None


log(VERB)
if VERB == "describe":
    print(json.dumps({"schema": SCHEMA, "name": "wire_owner", "actions": []}))
elif VERB == "act":
    action = value("--action") or ""
    print(json.dumps({"schema": SCHEMA, "record": "action-result", "action": action, "ok": True, "dry_run": "--dry-run" in ARGS,
                      "message": f"{action} answered ({'dry run' if '--dry-run' in ARGS else 'ran'})", "values": {"argv": ARGS},
                      "stamp": time.time()}))
else:
    print(json.dumps({"schema": SCHEMA, "record": "status", "path": "", "name": "wire_owner: owner", "level": "unknown",
                      "code": "NoOwner", "message": "claimed; no owner answers", "stamp": time.time()}))
