"""Runs IN driver_realsense's env (its dev group): the RealSense console's camera selection on the DRIVER'S OWN fake SDK and fake
sysfs (driver_realsense tests/_fake_rs.py, test_diagnostics_plugin.FakeHost), two D435s on 6-1 and 6-2. Prints one JSON object:
{case: selected RealSense serial or "refused: <why>"}, plus how many pipelines the fake SDK saw (must be 0). Opens nothing.

    uv run --project /home/bam/driver_realsense --group dev python select_on_fake_sdk.py <io-diagnostics root> <scratch dir>
"""

import json
import sys
from pathlib import Path

root, scratch = Path(sys.argv[1]), Path(sys.argv[2])
sys.path[:0] = ["/home/bam/driver_realsense/tests", str(root / "io_diagnostics" / "consoles")]
from _fake_rs import FakeRs, d435  # noqa: E402
from test_diagnostics_plugin import FakeHost  # noqa: E402

import realsense_console  # noqa: E402

OVERHEAD = {"port": "6-1", "usb_serial": "F1A00001", "realsense_serial": "042222070792", "devnum": 2, "videos": (0, 1, 2)}
SIDE = {"port": "6-2", "usb_serial": "F1A00002", "realsense_serial": "044322072026", "devnum": 3, "videos": (3, 4, 5)}
host = FakeHost(scratch)
sdk = FakeRs()
D435 = {"product_id": "0b07", "product": "Intel(R) RealSense(TM) Depth Camera 435 "}
sdk.devices = [d435(sdk, camera["realsense_serial"], host.plug(camera, **D435)) for camera in (OVERHEAD, SIDE)]
cases = {
    "overhead by its RealSense serial": ("042222070792", "usb:6-1"),
    "side by its RealSense serial": ("044322072026", "usb:6-2"),
    "unpaired row on 6-2 (by port)": ("", "usb:6-2"),
    "a serial not attached": ("099999999999", "usb:6-1"),
}
out = {}
for name, (serial, device) in cases.items():
    try:
        out[name] = realsense_console.select_real(serial, device, rs=sdk, sys_root=host.sys_root).serial
    except SystemExit as refused:
        out[name] = f"refused: {refused}"
out["pipelines"] = getattr(sdk, "pipelines", 0)
print(json.dumps(out))
