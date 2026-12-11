"""An OBSBOT on ANOTHER computer, reached through its obsbot-net door, with the camera API the Command console already uses.

Zach (2026-12-07): each robot is self-contained with its camera on itself, and moving the camera should be "just change the host in
the system description". The arm mini PC (cell-3lf70284) owns the OBSBOT and opens a LAN door to it: driver_obsbot's gateway, which
speaks obsbot-net/1 (newline JSON over TCP; ``driver_obsbot.net.protocol``). This class is that door dressed as the camera
``obsbot_console.ObsbotConsole`` drives (``ptz``, ``limits``, ``move_to`` / ``move_by`` / ``center``, ``read``), so the console,
the page and the host are the same for a camera on this computer's USB and one behind a door. Where the door is = the plugin's
``OBSBOT_NET_TCP`` (obsbot-net's own variable): configuration, never code.

Runs in driver_obsbot's env (``driver_obsbot.net.client``, stdlib only). What the door cannot say is not invented: the gimbal's
slew is not reported (``now`` is what it was told, as for a real USB camera), nor its step sizes (``None``).

WHY last-writer-wins and no lease: the door has none (protocol.py's module docstring: a wrong aim costs a picture, not a part, and
the kernel shares the controls anyway); every move is logged on the box with our sender name.
"""

from __future__ import annotations

import os
import socket
import time
from dataclasses import dataclass

REPLY_S = 4.0  # a move's reply; the box answers after the V4L2 write (its control thread)
STATUS_S = 4.0  # the cached state and health the gateway sends at connect
SNAPSHOT_S = 8.0
FIRST_PICTURE_S = 5.0
PUMP_MAX = 64  # lines drained per call at most, so a burst of pictures never starves a reply


class DoorRefused(RuntimeError):
    """The camera, through the door, said no (the box's reason), or the door did not answer."""


@dataclass(frozen=True)
class Pose:
    pan_deg: float
    tilt_deg: float
    zoom: int


@dataclass(frozen=True)
class Limits:
    pan_min_deg: float
    pan_max_deg: float
    tilt_min_deg: float
    tilt_max_deg: float
    zoom_min: int
    zoom_max: int
    pan_step_deg: float | None = None  # the door does not report the steps
    tilt_step_deg: float | None = None


class DoorFrame:
    """A picture from the door: its JPEG as the box sent it (never re-encoded unless the page needs it smaller)."""

    def __init__(self, meta: dict, jpeg: bytes):
        self.meta, self.jpeg = meta, jpeg
        self.width, self.height = int(meta.get("width") or 0), int(meta.get("height") or 0)

    @property
    def pixels(self):
        import cv2  # the [hardware] extra, as for the USB camera: only when the picture must be resized
        import numpy

        decoded = cv2.imdecode(numpy.frombuffer(self.jpeg, dtype=numpy.uint8), cv2.IMREAD_COLOR)
        if decoded is None:
            raise RuntimeError("the door's JPEG does not decode")
        return decoded


def door_address(text: str = "") -> tuple[str, int]:
    """``host:port`` (the plugin's ``OBSBOT_NET_TCP`` when ``text`` is empty) -> ``(host, port)``."""

    spec = (text or os.environ.get("OBSBOT_NET_TCP") or "").strip()
    host, _, port = spec.rpartition(":")
    if not host or not port.isdigit():
        raise SystemExit(f"no OBSBOT door: give --door HOST:PORT or OBSBOT_NET_TCP (got {spec!r})")
    return host, int(port)


def sender_name() -> str:
    return os.environ.get("OBSBOT_SENDER") or f"robotdx@{socket.gethostname()}"


class DoorCamera:
    """The camera behind an obsbot-net door, with ``driver_obsbot``'s camera API (the parts the Command console calls)."""

    def __init__(self, address: tuple[str, int], name: str = "", client=None):
        from driver_obsbot.net.client import CameraClient

        self.address, self.name = address, name or address[0]
        self.client = client or CameraClient(sender=sender_name(), address=("tcp", address))
        self.subscribed = False
        self.replied_moves = -1  # the moves_seq of our last move's reply: the 2 Hz state is older until it reaches it
        if not self.client.wait_status(STATUS_S):
            raise DoorRefused(f"the door at {self.where} sent no state within {STATUS_S:g} s")
        self._pose = self._state_pose()

    @property
    def where(self) -> str:
        return f"{self.address[0]}:{self.address[1]}"

    # ---- reading the door
    def pump(self) -> None:
        for _ in range(PUMP_MAX):
            before = len(self.client.buf)
            self.client.pump(0.0)
            if b"\n" not in self.client.buf and len(self.client.buf) == before:
                return

    def _state_pose(self) -> Pose:
        state = self.client.state or {}
        if state.get("pan_deg") is None:
            health = self.client.health or {}
            raise DoorRefused(f"the door at {self.where} reports no pose: {health.get('message') or 'no camera'}")
        return Pose(float(state["pan_deg"]), float(state["tilt_deg"]), int(state.get("zoom") or 0))

    @property
    def ptz(self) -> Pose:
        self.pump()
        # WHY not always the state: it comes at 2 Hz, so right after a move it still shows the pose before it; a move's reply
        # carries the pose the camera reported after the write, and the state takes over once it has seen that move
        if self.moves_seq >= self.replied_moves:
            try:
                self._pose = self._state_pose()
            except DoorRefused:
                pass  # keep the last pose; health says why
        return self._pose

    @property
    def limits(self) -> Limits:
        state = self.client.state or {}
        pan = state.get("pan_range_deg") or [None, None]
        tilt = state.get("tilt_range_deg") or [None, None]
        zoom = state.get("zoom_range") or [0, 100]
        if None in pan or None in tilt:
            raise DoorRefused(f"the door at {self.where} reports no travel limits (its camera is not open)")
        return Limits(float(pan[0]), float(pan[1]), float(tilt[0]), float(tilt[1]), int(zoom[0]), int(zoom[1]))

    @property
    def health(self) -> dict:
        return dict(self.client.health or {})

    @property
    def moves_seq(self) -> int:
        return int((self.client.state or {}).get("moves_seq") or 0)

    # ---- moving
    def _move(self, op: str, **fields) -> Pose:
        reply = self.client.request(op, timeout=REPLY_S, **fields)
        if reply is None:
            raise DoorRefused(f"no reply from the door at {self.where} within {REPLY_S:g} s")
        if not reply.accepted:
            raise DoorRefused(reply.reason or f"{op} refused")
        if reply.pan_deg is not None:
            self._pose = Pose(float(reply.pan_deg), float(reply.tilt_deg), int(reply.zoom or 0))
            self.replied_moves = int(reply.moves_seq if reply.moves_seq is not None else self.moves_seq + 1)
        return self._pose

    def move_to(self, pan_deg=None, tilt_deg=None, zoom=None) -> Pose:
        if pan_deg is None and tilt_deg is None and zoom is None:
            return self.ptz
        return self._move("goto", pan_deg=None if pan_deg is None else float(pan_deg),
                          tilt_deg=None if tilt_deg is None else float(tilt_deg), zoom=None if zoom is None else int(zoom))

    def move_by(self, pan_deg: float = 0.0, tilt_deg: float = 0.0, zoom: int = 0) -> Pose:
        return self._move("move_by", pan_deg=float(pan_deg), tilt_deg=float(tilt_deg), zoom=int(zoom))

    def center(self) -> Pose:
        return self._move("center")

    # ---- pictures
    def watch(self, on: bool) -> None:
        """Images only while someone looks: the box streams its image topic only while a client subscribes (its lease)."""

        if on != self.subscribed:
            self.client._send_line('{"subscribe": ["image"]}' if on else '{"subscribe": []}')
            self.subscribed = on
            self.subscribed_at = time.monotonic()

    @property
    def picture_ready(self) -> bool:
        """False only while the first picture is on its way after subscribing (WHY: no "no picture" note for a normal start;
        after FIRST_PICTURE_S a missing picture is said, with the box's health)."""

        self.pump()
        return self.client.latest_image is not None or time.monotonic() - getattr(self, "subscribed_at", 0.0) > FIRST_PICTURE_S

    def read(self) -> DoorFrame:
        self.pump()
        latest = self.client.latest_image
        if latest is None:
            raise DoorRefused(f"no picture from the door at {self.where} yet ({(self.client.health or {}).get('message') or 'waiting'})")
        return DoorFrame(*latest)

    def read_full(self) -> DoorFrame:
        """One fresh picture at the capture resolution (obsbot-net ``snapshot --full``)."""

        try:
            # WHY no after_wall: it is on the box's clock; the node already waits for a frame newer than its own now
            meta, jpeg = self.client.snapshot(full=True, timeout=SNAPSHOT_S)
        except (TimeoutError, RuntimeError) as error:
            raise DoorRefused(str(error)) from error
        return DoorFrame(meta, jpeg)

    def close(self) -> None:
        self.client.close()
