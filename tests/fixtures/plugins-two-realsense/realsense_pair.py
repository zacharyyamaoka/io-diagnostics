"""Fixture plugin: TWO D435s on one host, as the pilot cell has them, each row carrying its RealSense serial the way
driver_realsense's diagnose reports it (``identity.serial_number`` = the SDK's serial, paired to the USB device by physical port,
never the USB serial). Stdlib; never touches hardware. Its console (two_realsense.toml) is the REAL
io_diagnostics/consoles/realsense_console.py on driver_realsense's FIRMWARE TWIN.

    <python> realsense_pair.py describe | diagnose --device usb:6-1

The pairs: the rig's overhead D435 042222070792 and side D435 044322072026 (memory realsense-camera-placement). The USB serials
are INVENTED and deliberately unlike the RealSense ones, so a test can tell which of the two the console was handed.
"""

from __future__ import annotations

import json
import sys
import time

SCHEMA = "diagnostics-record/0"
# skeleton id -> (USB serial, RealSense serial, where it hangs)
PAIRS = {
    "usb:6-1": ("F1A00001", "042222070792", "overhead"),
    "usb:6-2": ("F1A00002", "044322072026", "side rail"),
}


def emit(**record) -> None:
    sys.stdout.write(json.dumps({"schema": SCHEMA, **record}) + "\n")


def main(argv: list[str]) -> int:
    if "describe" in argv:
        print(json.dumps({"name": "realsense_pair", "schema": SCHEMA, "matches": ["usb:8086:0b07"]}))
        return 0
    device = argv[argv.index("--device") + 1] if "--device" in argv else ""
    if device not in PAIRS:
        emit(record="event", code="DeviceNotFound", severity="warn", stamp=time.time(), message=f"no D435 at {device}")
        return 0
    usb_serial, serial, where = PAIRS[device]
    name = f"RealSense D435 {serial}"
    emit(record="entity", path="", name=name, kind="camera",
         identity={"manufacturer": "Intel", "model": "RealSense D435", "serial_number": serial, "model_id": "realsense-d435"})
    emit(record="status", path="", name="camera: identity", level="ok", stamp=time.time(), expected_period_s=30,
         message=f"{name} ({where}); USB serial {usb_serial} (not the RealSense serial)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
