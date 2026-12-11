"""A stand-in for a driver's owner deployment (PEP 0015): what driver_moteus_owner:adapter_deployment builds for a plugged
fdcanusb, on parts that open nothing: robot_drivers' IdealCanBus as the adapter itself and its IdealServo as each board that "answered". The subscriber reads it exactly as it reads the real owner: through its attach socket and description only."""

from __future__ import annotations

import like_keras as lk
from robot_drivers.can_bus import IdealCanBus
from robot_drivers.component import component
from robot_drivers.ideal import IdealServo
from robot_msgs.control import Usb

PORTS = ("current_state", "current_config", "diagnostics")
BOARDS = (11, 12)


def adapter_deployment(serial: str, *, hz: float = 20.0) -> lk.Deployment:
    # WHY flat (Zach, 2026-12-11): "the bus doesn't really exist as a device. the only devices are the canfd adapter and the FOC
    # things". `self` is the adapter itself (its bus status is its page); each board is a child of it.
    with lk.System(f"fake_fdcanusb_{serial}") as system:
        parts = {"self": component(IdealCanBus("CAN-FD bus", adapter=Usb(0x1209, 0x2323, serial=serial)))}
        for can_id in BOARDS:
            parts[f"can{can_id}"] = component(IdealServo(f"CAN {can_id}"))
        for name, part in parts.items():
            system.add(part, name)
        system.expose(**{f"{name}__{port}": getattr(part.o, port) for name, part in parts.items() for port in PORTS})
    deployment = lk.Deployment(system)
    deployment.place(system, hz=hz)
    return deployment


def serve(serial: str, key: str) -> None:
    """Run the stand-in owner until stdin closes, reachable as ``<key>.sock`` (PEP 0013's owner rule), as the per-device
    systemd unit will run the real one. WHY a link: an lk system name cannot hold ``usb:1209:2323:...@1-3``."""

    import os
    import sys
    from pathlib import Path

    deployment = adapter_deployment(serial)
    deployment.start()
    try:
        target = Path(deployment.describe()["attach"]["socket"].removeprefix("unix:"))
        link = target.parent / f"{key}.sock"
        if link.is_symlink() or link.exists():
            link.unlink()
        os.symlink(target, link)
        print("ready", flush=True)
        sys.stdin.read()
    finally:
        deployment.stop()


if __name__ == "__main__":
    import sys

    serve(sys.argv[1], sys.argv[2])
