"""The RealSense Command-tab console: one depth camera, driver_realsense's Python calls in, its frames out (docs/command-v1.md).

Run by the host (``io_diagnostics.command``) in driver_realsense's own env, never imported by it:

    uv run --quiet --project /home/bam/driver_realsense --with pillow python <io-diagnostics>/io_diagnostics/consoles/realsense_console.py \
        --entity . --device usb:8086:0b07:... --backend firmware_twin

Lines are ``rs_probe``'s (proposal B "Probe the frame": the driver's own calls, so a line pastes into a script). The camera is
``open_camera(backend)`` (driver_realsense.driver): ``start`` / ``stop`` / ``capture`` / ``conf_get`` / ``conf_set`` /
``conf_options`` / ``read_back`` / ``hardware_reset`` go straight to it. ``f.point`` / ``f.roi`` / ``f.depth_m`` read the frame
on screen (``f``: the frozen capture, else the stream's latest) with the colour intrinsics (``cam.description``).

Out, besides replies: a sample at 10 Hz (streaming, frame number, the exposure and gain the device used, laser, depth fill,
frozen) and, while streaming and watched, two pictures at 5 Hz: ``rgb`` (the colour stream) and ``depth`` (depth aligned to
colour, coloured near = warm .. far = cool, holes black). WHY not streaming at open: a stream holds the camera, and the rig's
rule is that nothing outside an arm session opens it unasked (plugins.d/intel_rgbd.toml pause_while); Start is the person's word.

Backends: ``firmware_twin`` (driver_realsense's firmware twin: the D4xx option table and ISP loops over its packaged scene;
nothing opens) and ``real`` (``RealSenseCamera`` through pyrealsense2; NOT RUN on hardware yet).
"""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rs_probe  # noqa: E402  (the shared parser, a sibling file)
from camera_console import Loop, finite  # noqa: E402

MODELS = {"0b07": "D435", "0b3a": "D435i", "0b5b": "D405", "0b5c": "D455"}  # driver_realsense.diagnostics KNOWN_MODELS
NEAR_M, FAR_M = 0.1, 2.0  # the depth picture's colour scale


def model_of(device_id: str, usb_id: str = "", model_id: str = "") -> str:
    """The model: the driver's robotparts id (``realsense-d405``), else the USB product id (the host's ``IO_DIAGNOSTICS_USB_ID``,
    "8086:0b5b"), else a ``usb:8086:0b5b:...`` device id."""

    named = model_id.rsplit("-", 1)[-1].upper() if model_id.startswith("realsense-") else ""
    if named in MODELS.values():
        return named
    if ":" in usb_id:
        return MODELS.get(usb_id.split(":")[1].lower(), "D435")
    parts = str(device_id).split(":")
    return MODELS.get(parts[2].split("@")[0].lower() if len(parts) > 2 else "", "D435")


def turbo(x):
    """Google's Turbo colour map (the polynomial fit, Mikhailov 2019), x in 0..1 -> uint8 RGB. numpy only."""

    import numpy as np

    x = np.clip(x, 0.0, 1.0)
    r = 0.13572138 + x * (4.61539260 + x * (-42.66032258 + x * (132.13108234 + x * (-152.94239396 + x * 59.28637943))))
    g = 0.09140261 + x * (2.19418839 + x * (4.84296658 + x * (-14.18503333 + x * (4.27729857 + x * 2.82956604))))
    b = 0.10667330 + x * (12.64194608 + x * (-60.58204836 + x * (110.36276771 + x * (-89.90310912 + x * 27.34824973))))
    return (np.clip(np.stack([r, g, b], axis=-1), 0.0, 1.0) * 255).astype(np.uint8)


def depth_rgb(depth_m):
    import numpy as np

    # near = warm (red), far = cool (blue), as realsense-viewer's default "Jet"-like scale reads
    scaled = 1.0 - (np.asarray(depth_m, dtype=np.float32) - NEAR_M) / (FAR_M - NEAR_M)
    pixels = turbo(scaled)
    pixels[np.asarray(depth_m) <= 0] = 0
    return pixels


def jpeg(rgb) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.fromarray(rgb, "RGB").save(out, "JPEG", quality=85)
    return out.getvalue()


def fmt(value) -> str:
    value = float(value)
    return f"{value:.1f}" if value.is_integer() else format(value, ".6g")


class RealsenseConsole(Loop):
    def __init__(self, camera, backend: str, model: str, lease_s: float = 1.0, write=None, idle=None):
        super().__init__(lease_s, write)
        self.camera, self.backend, self.model = camera, backend, model
        # a REAL camera's options while it does not stream: driver_realsense.device.open_device (its sensors, no pipeline). A
        # callable, opened on first use; None on the twin (the twin answers its options itself)
        self.idle_factory, self._idle = idle, None
        self.streaming = False
        self.latest = None
        self.frozen = None
        self.last_error = ""
        self.fps = 0.0
        self.frames_seen: list[float] = []

    # ---- the frame on screen
    def f(self):
        frame = self.frozen or self.latest
        if frame is None:
            raise NameError("name 'f' is not defined (start the camera: cam.start(), then click the frame)")
        return frame

    def intrinsics(self):
        return self.camera.description.color_intrinsics

    def point(self, frame, u: int, v: int) -> dict:
        height, width = frame.depth_m.shape
        if u >= width or v >= height:
            raise IndexError(f"({u}, {v}) is outside the {width}x{height} frame")
        k = self.intrinsics()
        z = float(frame.depth_m[v, u]) * 1000.0
        ray = (math.degrees(math.atan((u - k.ppx) / k.fx)), math.degrees(math.atan((v - k.ppy) / k.fy)))
        if z <= 0:
            return {"u": u, "v": v, "z": None, "ray": ray}
        return {"u": u, "v": v, "x": (u - k.ppx) / k.fx * z, "y": (v - k.ppy) / k.fy * z, "z": z, "ray": ray}

    def roi(self, frame, box) -> dict:
        import numpy as np

        u0, v0, u1, v1 = box
        height, width = frame.depth_m.shape
        patch = np.asarray(frame.depth_m[min(v0, height):min(v1, height), min(u0, width):min(u1, width)], dtype=np.float64) * 1000.0
        valid = patch[patch > 0]
        total = int(patch.size)
        if not valid.size:
            return {"n": 0, "total": total, "fill": 0.0}
        return {"n": int(valid.size), "total": total, "fill": 100.0 * valid.size / max(1, total), "mean": float(valid.mean()),
                "std": float(valid.std()), "min": float(valid.min()), "max": float(valid.max())}

    def options(self):
        """Where conf_* go: the streaming camera, else (real) the idle device, so options read and set before Start."""

        if self.streaming or self.idle_factory is None:
            return self.camera
        if self._idle is None:
            self._idle = self.idle_factory()
        return self._idle

    def ready(self) -> dict:
        options = {}
        try:
            for key, row in self.options().conf_options().items():
                options[key] = {"min": row.minimum, "max": row.maximum, "step": row.step, "default": row.default, "ro": row.read_only}
        except Exception:  # noqa: BLE001 - a twin lists its options only once started; an idle real camera's refusal stays out
            options = {}
        return {"backend": self.backend, "model": self.model, "options": options,
                "serial": getattr(self.camera, "serial", "") or "", "streaming": False}

    # ---- one line
    def run(self, text: str) -> list[str]:
        line = rs_probe.parse(text)
        camera = self.camera
        if line.verb == "start":
            camera.start()
            self.streaming, self.frozen, self.latest = True, None, None
            config = camera.read_back()
            return [f"# streaming · colour {config.color.width}×{config.color.height} @{config.color.fps} · depth aligned to colour"]
        if line.verb == "stop":
            camera.stop()
            self.streaming = False
            return ["# stopped"]
        if line.verb == "hardware_reset":
            camera.hardware_reset()
            self._idle = None  # the device re-enumerates: open it again on the next idle read
            self.streaming, self.frozen, self.latest = False, None, None
            return ["# stream dropped, options at their defaults; cam.start() again"]
        if line.verb == "capture":
            frame = camera.capture()
            self.frozen = frame
            self.picture_pair(frame)
            return [f"RgbdFrame(frame_number={frame.frame_number}, rgb=uint8{list(frame.rgb.shape)}, depth_m=float32{list(frame.depth_m.shape)}, "
                    f"actual_exposure={fmt(frame.actual_exposure or 0)}, actual_gain={fmt(frame.actual_gain or 0)})"]
        if line.verb == "live":
            self.frozen = None
            return ["# f follows the stream again (nothing sent to the camera)"]
        if line.verb in ("conf_get", "conf_set", "conf_options"):
            camera = self.options()
        if line.verb == "conf_get":
            return [fmt(camera.conf_get(line.option))]
        if line.verb == "conf_set":
            spec = camera.conf_options().get(line.option)
            kept = camera.conf_set(line.option, line.value)
            out = [fmt(kept)]
            if spec is not None and not math.isclose(kept, line.value, abs_tol=1e-9):
                out.append(f"# the device keeps {fmt(kept)} (asked {fmt(line.value)}; step {fmt(spec.step)})")
            name = line.option.split(".")[-1]
            sensor = line.option.split(".")[0]
            if name in ("exposure", "gain") and sensor in ("color", "depth", "stereo"):
                try:
                    if camera.conf_get(f"{sensor}.enable_auto_exposure") >= 1:
                        out.append("# auto exposure is on: the device ignores this value until it is off")
                except Exception:  # noqa: BLE001 - an option this model lacks
                    pass
            return out
        if line.verb == "conf_options":
            rows = camera.conf_options()
            return [f"{key:<36} [{fmt(row.minimum)} … {fmt(row.maximum)}] step {fmt(row.step)} · default {fmt(row.default)}"
                    + (" · read-only" if row.read_only else "") for key, row in rows.items()]
        if line.verb == "read_back":
            return [repr(camera.read_back())]
        frame = self.f()
        if line.verb == "point":
            found = self.point(frame, *line.pixels)
            ray = f"ray {found['ray'][0]:.1f}°, {found['ray'][1]:.1f}°"
            if found["z"] is None:
                return [f"None  # no depth at {line.pixels}: a hole (shadow beside an edge, no texture, or IR saturated) · {ray}",
                        json.dumps({"point": found})]
            return [f"Point(x={found['x']:.1f}, y={found['y']:.1f}, z={found['z']:.1f})  # mm, camera frame · {ray}", json.dumps({"point": found})]
        if line.verb == "roi":
            stats = self.roi(frame, line.pixels)
            if not stats["n"]:
                return [f"RoiStats(fill=0.0%)  # no depth in the box ({stats['total']} px)", json.dumps({"roi": {**stats, "box": line.pixels}})]
            return [f"RoiStats(fill={stats['fill']:.1f}%, mean={stats['mean']:.1f}, std={stats['std']:.2f}, min={stats['min']:.0f}, "
                    f"max={stats['max']:.0f})  # mm, {stats['n']}/{stats['total']} px", json.dumps({"roi": {**stats, "box": line.pixels}})]
        if line.verb == "depth":
            u, v = line.pixels
            return [f"{float(frame.depth_m[v, u]):.3f}"]
        return [f"ERR {line.verb} is not handled"]

    def picture_pair(self, frame) -> None:
        meta = {"frame_number": int(frame.frame_number), "width": int(frame.rgb.shape[1]), "height": int(frame.rgb.shape[0]),
                "frozen": frame is self.frozen}
        self.picture("rgb", jpeg(frame.rgb), **meta)
        self.picture("depth", jpeg(depth_rgb(frame.depth_m)), **meta, near_m=NEAR_M, far_m=FAR_M)

    def stop(self) -> list[str]:
        """STOP ends the stream (the camera is free again). WHY: a depth camera's only "motion" is holding the device."""

        if self.camera is None or not self.streaming:
            return ["OK", "# not streaming"]
        try:
            self.camera.stop()
        except Exception as error:  # noqa: BLE001 - a stop answers even when the camera does not
            return [f"ERR {error}"]
        self.streaming = False
        return ["OK", "# stream stopped"]

    def lease_lost(self) -> None:
        if self.streaming:
            self.stop()
            self.note(f"no word from the host for {self.lease_s:g} s: stream stopped (the camera is free)", "lease")

    def tick(self, now: float) -> None:
        import numpy as np

        latest = self.latest
        if self.streaming and self.watched and now >= self.next_frame:
            self.next_frame = now + 1.0 / self.frame_hz
            try:
                latest = self.latest = self.camera.capture()
                self.frames_seen = [*[t for t in self.frames_seen if now - t < 2.0], now]
                self.fps = (len(self.frames_seen) - 1) / max(1e-6, self.frames_seen[-1] - self.frames_seen[0]) if len(self.frames_seen) > 1 else 0.0
                if self.frozen is None:
                    self.picture_pair(latest)
                self.last_error = ""
            except Exception as error:  # noqa: BLE001 - say it once
                if str(error) != self.last_error:
                    self.last_error = str(error)
                    self.note(f"no frame: {type(error).__name__}: {error}")
        laser = None
        if self.streaming:
            try:
                laser = self.camera.conf_get("depth.laser_power") if self.model != "D405" else None
            except Exception:  # noqa: BLE001 - a model without a projector
                laser = None
        shown = self.frozen or latest
        fill = float(np.count_nonzero(shown.depth_m > 0) / shown.depth_m.size * 100.0) if shown is not None else None
        self.write({"sample": {"t": round(now, 3), "streaming": self.streaming, "frozen": self.frozen is not None,
                               "frame": int(shown.frame_number) if shown is not None else None,
                               "exposure": finite(shown.actual_exposure) if shown is not None else None,
                               "gain": finite(shown.actual_gain) if shown is not None else None,
                               "laser": finite(laser), "fill": finite(fill), "fps": round(self.fps, 1)}})

    def close(self) -> None:
        if self.camera is not None and self.streaming:
            try:
                self.camera.stop()
            except Exception:  # noqa: BLE001
                pass


def camera_id(serial: str, device: str) -> str:
    """What names this row's camera to driver_realsense's ``select_device``: the RealSense serial the host handed over (the
    row's identity.serial_number, plugins.ConsoleSpec.serial_from), else the row's USB port from the host's device id
    (``usb:6-2`` -> ``6-2``). WHY the driver selects, not us: ``select_device`` pairs the USB device with its SDK device only
    through the SDK's physical_port and sysfs, never by elimination, and refuses a name that matches none or two
    (driver_realsense.device, d4d98f4)."""

    return serial or device.removeprefix("usb:")


def select_real(serial: str, device: str, **where):
    """The connected camera this row names (driver_realsense.device.select_device; ``where``: its ``rs`` / ``sys_root``, for
    tests on the driver's fake SDK). None or two match: ``SystemExit`` with the driver's reason; the wrong camera never opens."""

    from driver_realsense.device import DeviceAmbiguousError, DeviceNotFoundError, select_device

    try:
        return select_device(camera_id(serial, device), **where)
    except (DeviceNotFoundError, DeviceAmbiguousError) as error:
        raise SystemExit(f"{type(error).__name__}: {error}") from error


def build_camera(args):
    from driver_realsense import open_camera

    model = model_of(args.device, os.environ.get("IO_DIAGNOSTICS_USB_ID", ""), args.model_id)
    if args.backend == "real":
        return open_camera("real", serial=select_real(args.serial, args.device).serial, model=model), model
    # the twin takes the row's serial when the host names one, so two rows are two cameras (and say which in their ready)
    return open_camera("firmware_twin", model=model, **({"serial": args.serial} if args.serial else {})), model


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--entity", default=".", help="the entity's path under its device (the camera itself)")
    parser.add_argument("--device", default="", help="the host's device id (usb:8086:<pid>:...; the pid names the model)")
    parser.add_argument("--backend", choices=("firmware_twin", "real"), required=True)
    parser.add_argument("--serial", default="", help="the camera's RealSense serial (the row's identity.serial_number); empty: by its USB port")
    # WHY accepted: the host passes every console the entity's robotparts id (identity.model_id) and, on a twin with a declared
    # board image, --image (lane moteus-parts); a camera's twin takes no image
    parser.add_argument("--model-id", default="", help="the entity's robotparts id (identity.model_id), from the host")
    parser.add_argument("--image", default="", help="a board image for the twin (unused by this console)")
    parser.add_argument("--lease-s", type=float, default=1.0, help="stop the stream after this long without a host line")
    args = parser.parse_args(argv)
    camera, model = build_camera(args)
    idle = None
    if args.backend == "real":
        from driver_realsense.device import open_device

        idle = lambda: open_device(camera.serial)  # noqa: E731 - the same camera, by its RealSense serial, with no pipeline
    console = RealsenseConsole(camera, args.backend, model, args.lease_s, idle=idle)
    try:
        return console.serve()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
