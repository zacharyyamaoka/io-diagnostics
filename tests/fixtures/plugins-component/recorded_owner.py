"""A plugged fdcanusb's like_keras deployment that opens NOTHING, for the "Open in Rerun / Open in Foxglove" proof
(tests/test_component_viewers.py, tools/prove_component_viewers.sh): the adapter itself (`self`) and one board (`can1`, the
fixture F1's CAN 1), each a component publishing on the standard ports (`current_state`, `diagnostics`). Only like_keras and
robot_msgs are imported, so it runs in like_keras' own env, the one that has its recorder's rerun-sdk and foxglove-sdk:

    lk run recorded_owner:deployment --name usb:0483:5740:272813EF --record rerun,foxglove

WHY not robot_drivers' IdealServo (fake_owner.py): that env has no recorder backends; what RobotDx reads here is only the
deployment's datasheet (its `recorder` section, like_keras A87), never a port value.
"""

from __future__ import annotations

import math

import numpy as np
from robot_msgs.control import CanBusStatus, ServoState
from robot_msgs.std import DiagnosticRecord, Header

import like_keras as lk


class Adapter(lk.Component):
    current_state = lk.Out(CanBusStatus)
    diagnostics = lk.Out(DiagnosticRecord)

    def forward(self):
        header = Header(stamp=self.now(), frame_id="fdcanusb")
        return (CanBusStatus(state="active", tx_frame_count=int(self.now() * 100), header=header),
                DiagnosticRecord(header=header, path="self", level="ok", message="bus active", mode="operational"))


class Board(lk.Component):
    current_state = lk.Out(ServoState)
    diagnostics = lk.Out(DiagnosticRecord)

    def forward(self):
        t = self.now()
        header = Header(stamp=t, frame_id="can1")
        state = ServoState(name=("can1",), position=np.array([0.4 * math.sin(t)]), velocity=np.array([0.4 * math.cos(t)]),
                           header=header)
        return state, DiagnosticRecord(header=header, path="can1", level="ok", message="servo position mode",
                                       mode="operational")


def deployment() -> lk.Deployment:
    system = lk.System("fixture_fdcanusb")
    parts = {"self": system.add(Adapter(), "self"), "can1": system.add(Board(), "can1")}
    system.expose(**{f"{name}__{port}": getattr(part.o, port) for name, part in parts.items()
                     for port in ("current_state", "diagnostics")})
    built = lk.Deployment(system)
    built.place(system, hz=20)
    return built
