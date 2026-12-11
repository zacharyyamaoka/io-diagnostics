"""The OBSBOT Command-tab console: one PTZ camera, obsbot-agent's verbs in, its pose and picture out (docs/command-v1.md).

Run by the host (``io_diagnostics.command``) in driver_obsbot's own env, never imported by it:

    uv run --quiet --project /home/bam/driver_obsbot --extra hardware python <io-diagnostics>/io_diagnostics/consoles/obsbot_console.py \
        --entity . --backend firmware_twin

Lines are ``obsbot_agent``'s (the agents' verbs, degrees, +pan right, +tilt up); every move goes through driver_obsbot's own
camera API (``make_camera``: ``move_to`` / ``move_by`` / ``center``), so the camera clamps and quantises exactly as it does
for an agent. A reply is the agent's JSON: what the camera reports after the move.

Out, besides replies: a sample at 10 Hz (``pan``/``tilt``/``zoom`` = where the gimbal is now; ``cpan``/``ctilt``/``czoom`` =
what it was told, after the camera's clamp; ``moving``; ``moves``, the moves this console made) and the picture (``image``,
960 px wide, 5 Hz while the host beats). ``snapshot`` adds one ``snapshot`` picture at the capture size.

Backends: ``firmware_twin`` (driver_obsbot's firmware twin: the Tiny 4K's control table and slewing gimbal over a test card;
nothing opens) and ``real`` (the camera on this machine's USB, ``ObsbotPtzCamera``: V4L2 controls, OpenCV frames; NOT RUN
on hardware yet). ``real`` with ``--door`` is a camera on ANOTHER computer behind its obsbot-net door (``obsbot_door.DoorCamera``,
the arm mini PC's OBSBOT): the same lines, moves and pictures over the LAN; proven on a fake door (driver_obsbot's own gateway and
node on the twin, tests/fixtures/plugins-obsbot-door), NOT RUN against the box yet. WHY the backend is the host's word: driving hardware is a word in the plugin file (plugins.ConsoleSpec).
STOP holds the gimbal where it is and ends a scan; nothing on a gimbal needs a resend, so the host's lease only ends a scan.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import obsbot_agent  # noqa: E402  (the shared parser, a sibling file)
from camera_console import Loop, finite  # noqa: E402

STREAM_WIDTH = 960  # obsbot-net's image width (protocol.IMAGE_MAX_WIDTH): the page's picture
SETTLE_S = 1.5  # obsbot-agent's settle before a scan picture (the gimbal, then auto exposure)
AT_REST_DEG = 0.6


class ObsbotConsole(Loop):
    def __init__(self, camera, backend: str, lease_s: float = 1.0, write=None):
        super().__init__(lease_s, write)
        self.camera, self.backend = camera, backend
        self.moves = 0
        self.scan: dict | None = None
        self.shot = 0
        self.frames_ok = True
        self.last_error = ""

    # ---- the camera
    def cv2(self):
        import cv2  # the [hardware] extra (OpenCV): both backends' frames are BGR numpy arrays

        return cv2

    def told(self):
        return self.camera.ptz  # the control values: what the gimbal was told, after the firmware's clamp and step

    def now(self):
        """Where the gimbal is: the twin's slewing joints; a real camera reports only what it was told."""

        device = getattr(self.camera, "_device", None)
        if callable(device):
            twin = device()
            with twin.lock:
                twin.advance(time.monotonic())
                pose = twin.pose
            return pose.pan_deg, pose.tilt_deg, pose.zoom
        told = self.told()
        return told.pan_deg, told.tilt_deg, float(told.zoom)

    def pose_json(self) -> dict:
        told = self.told()
        return {"pan_deg": round(told.pan_deg, 3), "tilt_deg": round(told.tilt_deg, 3), "zoom": int(told.zoom)}

    def jpeg(self, pixels, width: int | None = None) -> bytes:
        cv2 = self.cv2()
        if width and pixels.shape[1] > width:
            height = round(pixels.shape[0] * width / pixels.shape[1])
            pixels = cv2.resize(pixels, (width, height), interpolation=cv2.INTER_AREA)
        ok, encoded = cv2.imencode(".jpg", pixels, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        if not ok:
            raise RuntimeError("JPEG encoding failed")
        return encoded.tobytes()

    def grab(self, name: str, width: int | None) -> dict:
        # a snapshot is a fresh full-size picture where the camera can take one apart from the stream (the door's snapshot --full)
        full = getattr(self.camera, "read_full", None) if name == "snapshot" else None
        frame = full() if full else self.camera.read()
        # WHY pass a JPEG through: a door sends the box's own JPEG; decoding and re-encoding it costs CPU and quality for nothing
        raw = getattr(frame, "jpeg", None)
        jpeg = raw if raw and (not width or frame.width <= width) else self.jpeg(frame.pixels, width)
        told = self.told()
        meta = {"width": int(frame.width if not width else min(width, frame.width)), "source_width": int(frame.width),
                "source_height": int(frame.height), "pan_deg": told.pan_deg, "tilt_deg": told.tilt_deg, "zoom": int(told.zoom),
                "wall": time.time()}
        self.picture(name, jpeg, **meta)
        return meta

    def ready(self) -> dict:
        limits = self.camera.limits
        door = getattr(self.camera, "where", "")
        return {"backend": self.backend, "model": getattr(getattr(self.camera, "model", None), "name", "OBSBOT"),
                # WHY say the route: a camera behind a door is on another computer; the page names it ("via")
                **({"via": f"{self.camera.name} through its obsbot-net door {door}"} if door else {}),
                "ranges": {"pan_deg": [limits.pan_min_deg, limits.pan_max_deg], "tilt_deg": [limits.tilt_min_deg, limits.tilt_max_deg],
                           "zoom": [limits.zoom_min, limits.zoom_max]},
                "steps": {"pan_deg": limits.pan_step_deg, "tilt_deg": limits.tilt_step_deg},
                "picture": list(obsbot_agent.PICTURE), "pose": self.pose_json()}

    # ---- one line
    def limited(self, asked: dict) -> list[str]:
        """Which asked axes the camera held at a stop (clamped, never refused)."""

        told, limits, held = self.told(), self.camera.limits, []
        bounds = {"pan": (limits.pan_min_deg, limits.pan_max_deg), "tilt": (limits.tilt_min_deg, limits.tilt_max_deg),
                  "zoom": (limits.zoom_min, limits.zoom_max)}
        for axis, value in asked.items():
            if value is None:
                continue
            low, high = bounds[axis]
            if value < low - 1e-9 or value > high + 1e-9:
                held.append(f"{axis} {value:g} -> {getattr(told, axis + ('_deg' if axis != 'zoom' else ''))}")
        return held

    def moved(self, verb: str, extra: dict | None = None, asked: dict | None = None) -> list[str]:
        self.moves += 1
        result = {"ok": True, "action": verb, **self.pose_json(), "moves": self.moves, **(extra or {})}
        held = self.limited(asked or {})
        if held:
            result["at_limit"] = True
        lines = [json.dumps(result)]
        if held:
            lines.append(f"# {', '.join(held)}: held at its stop (requests are clamped, not refused)")
        return lines

    def run(self, text: str) -> list[str]:
        line = obsbot_agent.parse(text)
        if line.moves and self.scan is not None and line.verb != "scan":
            self.scan = None
            self.note("scan ended: a new move took over")
        camera = self.camera
        if line.verb == "status":
            now_pan, now_tilt, now_zoom = self.now()
            limits = camera.limits
            return [json.dumps({"ok": True, **self.pose_json(), "now": {"pan_deg": round(now_pan, 2), "tilt_deg": round(now_tilt, 2),
                                "zoom": round(now_zoom, 1)}, "moving": self.moving(), "moves": self.moves,
                                "ranges": {"pan_deg": [limits.pan_min_deg, limits.pan_max_deg], "tilt_deg": [limits.tilt_min_deg, limits.tilt_max_deg],
                                           "zoom": [limits.zoom_min, limits.zoom_max]}, "backend": self.backend})]
        if line.verb == "snapshot":
            self.shot += 1
            meta = self.grab("snapshot", None)
            return [json.dumps({"ok": True, "action": "snapshot", "image": f"snapshot #{self.shot} (on this page)",
                                "width": meta["source_width"], "height": meta["source_height"], **self.pose_json()})]
        if line.verb == "goto":
            camera.move_to(pan_deg=line.pan, tilt_deg=line.tilt, zoom=line.zoom)
            return self.moved("goto", asked={"pan": line.pan, "tilt": line.tilt, "zoom": line.zoom})
        if line.verb == "look":
            before = self.told()
            camera.move_by(pan_deg=line.pan or 0.0, tilt_deg=line.tilt or 0.0)
            asked = {"pan": before.pan_deg + line.pan if line.pan else None, "tilt": before.tilt_deg + line.tilt if line.tilt else None}
            return self.moved("look", asked=asked)
        if line.verb == "zoom":
            if line.zoom_by is not None:
                before = self.told().zoom
                camera.move_by(zoom=line.zoom_by)
                return self.moved("zoom", asked={"zoom": before + line.zoom_by})
            camera.move_to(zoom=line.zoom)
            return self.moved("zoom", asked={"zoom": line.zoom})
        if line.verb == "center":
            camera.center()
            return self.moved("center")
        if line.verb == "center-on":
            from driver_obsbot.optics import aim_offset_deg

            told = self.told()
            # WHY the told pose's zoom: the picture the pixel came from was taken there (the gimbal settles onto it)
            pan, tilt = aim_offset_deg(line.x, line.y, frame_width=line.width, frame_height=line.height, zoom=told.zoom)
            camera.move_to(pan_deg=told.pan_deg + pan, tilt_deg=told.tilt_deg + tilt)
            return self.moved("center-on", {"moved_deg": {"pan": round(pan, 2), "tilt": round(tilt, 2)}},
                              asked={"pan": told.pan_deg + pan, "tilt": told.tilt_deg + tilt})
        if line.verb == "scan":
            pans = obsbot_agent.scan_pans(line.steps, line.span)
            tilt = line.tilt if line.tilt is not None else self.told().tilt_deg
            self.scan = {"pans": pans, "tilt": tilt, "index": -1, "since": 0.0, "line": line.text}
            self.advance_scan(time.monotonic())
            return ["OK", f"# scanning {len(pans)} steps over {line.span:g} deg at tilt {tilt:g}; a picture per step, then home. STOP ends it"]
        return [f"ERR {line.verb} is not handled"]

    def moving(self) -> bool:
        told = self.told()
        pan, tilt, zoom = self.now()
        return abs(pan - told.pan_deg) > AT_REST_DEG or abs(tilt - told.tilt_deg) > AT_REST_DEG or abs(zoom - told.zoom) > 0.5

    def advance_scan(self, now: float) -> None:
        scan = self.scan
        if scan is None:
            return
        if scan["index"] >= 0 and (self.moving() or now - scan["since"] < SETTLE_S):
            return
        if scan["index"] >= 0:
            step = scan["index"] + 1
            self.shot += 1
            self.grab("snapshot", None)
            told = self.told()
            self.note(json.dumps({"step": step, "pan_deg": told.pan_deg, "tilt_deg": told.tilt_deg, "image": f"snapshot #{self.shot}"}), "scan")
        scan["index"] += 1
        if scan["index"] < len(scan["pans"]):
            self.camera.move_to(pan_deg=scan["pans"][scan["index"]], tilt_deg=scan["tilt"])
            self.moves += 1
            scan["since"] = now
            return
        self.scan = None
        self.camera.move_to(pan_deg=0.0, tilt_deg=0.0)
        self.moves += 1
        self.note(json.dumps({"ok": True, "home": True}), "scan")

    def stop(self) -> list[str]:
        """Hold where the gimbal is now, and end a scan. WHY not a no-op: a gimbal still slewing to a far target stops there."""

        was = self.scan is not None
        self.scan = None
        if self.camera is None:
            return ["OK"]
        try:
            pan, tilt, _zoom = self.now()
            told = self.told()
            if abs(pan - told.pan_deg) > AT_REST_DEG or abs(tilt - told.tilt_deg) > AT_REST_DEG:
                self.camera.move_to(pan_deg=pan, tilt_deg=tilt)
                return ["OK", f"# held at pan {pan:.1f}, tilt {tilt:.1f}" + ("; scan ended" if was else "")]
        except Exception as error:  # noqa: BLE001 - a stop answers even when the camera does not
            return [f"ERR {error}"]
        return ["OK", "# scan ended" if was else "# nothing was moving"]

    def lease_lost(self) -> None:
        if self.scan is not None:
            self.scan = None
            self.note(f"no word from the host for {self.lease_s:g} s: scan ended", "lease")

    def tick(self, now: float) -> None:
        try:
            watch = getattr(self.camera, "watch", None)
            if watch is not None:  # a door streams its pictures only while someone looks
                watch(self.watched)
            self.advance_scan(now)
            pan, tilt, zoom = self.now()
            told = self.told()
            self.write({"sample": {"t": round(now, 3), "pan": finite(pan), "tilt": finite(tilt), "zoom": finite(zoom),
                                   "cpan": finite(told.pan_deg), "ctilt": finite(told.tilt_deg), "czoom": int(told.zoom),
                                   "moving": self.moving(), "moves": self.moves, "scan": self.scan["line"] if self.scan else None}})
            if self.watched and now >= self.next_frame and getattr(self.camera, "picture_ready", True):
                self.next_frame = now + 1.0 / self.frame_hz
                self.grab("image", STREAM_WIDTH)
                if not self.frames_ok:
                    self.frames_ok = True
                    self.note("pictures are back")
        except Exception as error:  # noqa: BLE001 - say it once, keep the console up (the pose still answers)
            if self.frames_ok or str(error) != self.last_error:
                self.frames_ok, self.last_error = False, str(error)
                self.note(f"no picture: {type(error).__name__}: {error}")

    def close(self) -> None:
        if self.camera is not None:
            self.camera.close()


def build_camera(args):
    if args.door is not None:
        # an OBSBOT on another computer, through its LAN door (consoles/obsbot_door.py); the address is the plugin's OBSBOT_NET_TCP
        from obsbot_door import DoorCamera, door_address

        return DoorCamera(door_address(args.door), name=args.door_name)
    from driver_obsbot import ObsbotConfig, make_camera

    # WHY 960x540 on the twin: it renders each frame in Python, 0.77 s at 1920x1080 vs 0.027 s at 960x540 (measured 2026-12-10),
    # and the page shows 960 px anyway; center-on's pixels stay in the 1920x1080 picture an agent's snapshot has
    camera = make_camera(ObsbotConfig(width=960, height=540) if args.backend == "firmware_twin" else None, backend=args.backend)
    if args.backend == "real":
        try:
            camera.open()
        except Exception:  # noqa: BLE001 - WHY: another app may hold the stream; the controls are shared (aim without a picture)
            camera.open_controls()
    else:
        camera.open()
    return camera


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--entity", default=".", help="the entity's path under its device (the camera itself)")
    parser.add_argument("--device", default="", help="the host's device id")
    parser.add_argument("--backend", choices=("firmware_twin", "real"), required=True)
    parser.add_argument("--serial", default="", help="real only: the camera's USB serial (unused: the driver resolves the OBSBOT)")
    # WHY accepted: the host passes every console the entity's robotparts id (identity.model_id) and, on a twin with a declared
    # board image, --image (lane moteus-parts); a camera's twin takes no image
    parser.add_argument("--model-id", default="", help="the entity's robotparts id (identity.model_id), from the host")
    parser.add_argument("--image", default="", help="a board image for the twin (unused by this console)")
    parser.add_argument("--lease-s", type=float, default=1.0, help="end a scan after this long without a host line")
    parser.add_argument("--door", nargs="?", const="", default=None,
                        help="real only: the camera is on another computer, behind its obsbot-net door HOST:PORT (no value: $OBSBOT_NET_TCP)")
    parser.add_argument("--door-name", default=os.environ.get("OBSBOT_DOOR_NAME", ""), help="that computer's name ($OBSBOT_DOOR_NAME)")
    args = parser.parse_args(argv)
    if args.door is not None and args.backend != "real":
        parser.error("--door is a real camera on another computer: --backend real")
    console = ObsbotConsole(build_camera(args), args.backend, args.lease_s)
    try:
        return console.serve()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
