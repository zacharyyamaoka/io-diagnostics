"""Run by a driver's OWN interpreter (``<project>/.venv/bin/python -I registry_probe.py``): every driver registered in that
environment under ``robotparts.drivers``, and the device patterns its ``discovery`` module claims, as JSON on stdout.

Stdlib only, and nothing of io-diagnostics: it runs in someone else's env. Importing a driver's ``discovery`` module is
passive by that module's own contract (it reads sysfs files when called, never on import); this only reads two names:

- ``MATCHES``: robot_msgs ``DeviceAddress`` patterns, written as their ``address_key`` (strings are kept as they are);
- ``MATCH_STRINGS`` (optional, no driver has one yet): ``{pattern key: (substring, ...)}``, a USB manufacturer / product
  string the driver also checks, so a generic vid:pid (0483:5740 is ST's generic Virtual COM Port) claims only its device.
"""

import argparse
import importlib
import json
import sys
from importlib import metadata

GROUP = "robotparts.drivers"


def _key(address) -> str:
    if isinstance(address, str):
        return address
    from robot_msgs.control import address_key  # the driver's env has robot_msgs: its MATCHES are made of it

    return address_key(address)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", action="append", default=[], help="put this folder first on sys.path (tests)")
    args = parser.parse_args()
    sys.path[:0] = args.path
    found = []
    for entry in sorted(metadata.entry_points(group=GROUP), key=lambda ep: ep.name):
        module = entry.value.split(":")[0]
        item = {"name": entry.name, "module": module, "patterns": [], "strings": {}, "error": None}
        try:
            # WHY both places: driver_moteus keeps MATCHES in its discovery module, driver_computer exports it from the package
            try:
                discovery = importlib.import_module(f"{module}.discovery")
            except ModuleNotFoundError as missing:
                if missing.name != f"{module}.discovery":
                    raise
                discovery = None
            source = discovery if discovery is not None and hasattr(discovery, "MATCHES") else importlib.import_module(module)
            item["patterns"] = [_key(pattern) for pattern in getattr(source, "MATCHES", ())]
            strings = getattr(source, "MATCH_STRINGS", {}) or {}
            item["strings"] = {_key(pattern): [str(text) for text in texts] for pattern, texts in strings.items()}
            if not hasattr(source, "MATCHES"):
                item["error"] = f"declares no MATCHES ({module}.discovery or {module}): it claims no device"
        except Exception as error:  # noqa: BLE001 - one broken driver is a row that says so, not a blank registry
            item["error"] = f"{module}'s MATCHES not read: {type(error).__name__}: {error}"
        found.append(item)
    json.dump(found, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
