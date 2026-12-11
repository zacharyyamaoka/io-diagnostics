"""The pilot cell's two D435s as a FAKE world the SHIPPED intel_rgbd plugin and its console run against (hardware off).

driver_realsense's own fakes, unchanged: ``tests/_fake_rs.py`` (a pyrealsense2 with sensors, options and ranges) and
``test_diagnostics_plugin.FakeHost`` (a sysfs / dev / proc tree). This file only makes them a WORLD several processes share:

- ``build(world)`` once (the test): the fake sysfs with the overhead D435 042222070792 on 6-1 and the side D435 044322072026 on
  6-2, matching ``tests/fixtures/plugins-two-realsense/machine.json`` (USB serials F1A00001/2, video0-1 and video2-3);
- every option value lives in ``world/options.json``, read and written under a lock, so a ``set_config`` run by one process
  is what the next ``diagnose`` and the Command-tab console read (a camera keeps its options in RAM: so does the world);
- a console that STARTS a stream holds its camera's video nodes in the fake /proc (``world/root/proc/<pid>/fd``) until it
  stops, which is what the driver's own ``camera_free`` check reads: a streaming camera refuses a write, as on the rig.

Run only through ``sitecustomize.py`` (``IO_DIAGNOSTICS_FAKE_REALSENSE=<world>`` + ``PYTHONPATH=<this dir>``), in driver_realsense's
env (its dev group: pytest, numpy). Nothing here can open a device.
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

WORLD_ENV = "IO_DIAGNOSTICS_FAKE_REALSENSE"
DRIVER_TESTS = Path("/home/bam/driver_realsense/tests")
D435 = {"product_id": "0b07", "product": "Intel(R) RealSense(TM) Depth Camera 435 "}
# The pilot cell (memory realsense-camera-placement): overhead D435 042222070792 on the rack centreline, the side-rail D435
# 044322072026. Ports, USB serials and video nodes are machine.json's (invented there, unlike the RealSense serials on purpose).
CAMERAS = (
    {"port": "6-1", "usb_serial": "F1A00001", "realsense_serial": "042222070792", "devnum": 2, "videos": (0, 1), "where": "overhead"},
    {"port": "6-2", "usb_serial": "F1A00002", "realsense_serial": "044322072026", "devnum": 3, "videos": (2, 3), "where": "side rail"},
)


def d435_rows() -> dict[str, dict]:
    """The fake D435's sensors: ``_fake_rs``'s rows plus every row of the driver's own D435 table read from the live D435
    (``options.MODELS["D435"]``, ``verified``), as (min, max, step, default, read_only). WHY more than ``_fake_rs``: a streaming
    ``RealSenseCamera`` reads the colour sensor's white balance, brightness, ... back, which a real D435 has (RGB Camera)."""

    _fake_rs, _ = _driver_fakes()
    from driver_realsense.options import MODELS

    rows = {"Stereo Module": dict(_fake_rs.D435_DEPTH), "RGB Camera": dict(_fake_rs.D435_COLOR)}
    for spec in MODELS["D435"].rows:
        if spec.verified:
            sensor = "RGB Camera" if spec.sensor == "color" else "Stereo Module"
            rows[sensor].setdefault(spec.name, (spec.minimum, spec.maximum, spec.step, spec.default, spec.read_only))
    return rows


def _driver_fakes():
    if str(DRIVER_TESTS) not in sys.path:
        sys.path.insert(0, str(DRIVER_TESTS))
    import _fake_rs
    import test_diagnostics_plugin

    return _fake_rs, test_diagnostics_plugin


# ----- the world on disk ---------------------------------------------------------------------------------------------------
def build(world: Path) -> Path:
    """A fresh world: the fake host tree with both cameras plugged, every option at its device default."""

    world = Path(world)
    if world.exists() and any(world.iterdir()) and not (world / "ports.json").exists():
        raise SystemExit(f"{world} is not empty and is not a fake world: refusing to replace it")
    if world.exists():
        shutil.rmtree(world)
    world.mkdir(parents=True)
    _fake_rs, plugin_tests = _driver_fakes()
    host = plugin_tests.FakeHost(world / "root")
    ports = {camera["realsense_serial"]: host.plug(camera, **D435) for camera in CAMERAS}
    (world / "ports.json").write_text(json.dumps(ports, indent=1))
    rows = d435_rows()
    defaults = {serial: {sensor: {k: float(r[3]) for k, r in table.items()} for sensor, table in rows.items()} for serial in ports}
    (world / "options.json").write_text(json.dumps(defaults, indent=1, sort_keys=True))
    return world


@contextmanager
def _locked(world: Path):
    with open(world / "options.lock", "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def read_options(world: Path) -> dict:
    return json.loads((Path(world) / "options.json").read_text())


class FileValues(dict):
    """A sensor's option values, kept in ``world/options.json``: every read and write goes to the file, under its lock."""

    def __init__(self, world: Path, serial: str, sensor: str):
        super().__init__()
        self.world, self.serial, self.sensor = Path(world), serial, sensor

    def _all(self) -> dict:
        return read_options(self.world)

    def __getitem__(self, name):
        return self._all()[self.serial][self.sensor][name]

    def get(self, name, default=None):
        return self._all()[self.serial][self.sensor].get(name, default)

    def __contains__(self, name):
        return name in self._all()[self.serial][self.sensor]

    def __setitem__(self, name, value):
        with _locked(self.world):
            everything = self._all()
            everything[self.serial][self.sensor][name] = float(value)
            temporary = self.world / f"options.json.{os.getpid()}"
            temporary.write_text(json.dumps(everything, indent=1, sort_keys=True))
            temporary.replace(self.world / "options.json")


def load_host(world: Path):
    _fake_rs, plugin_tests = _driver_fakes()
    host = plugin_tests.FakeHost.__new__(plugin_tests.FakeHost)
    root = Path(world) / "root"
    host.root = root
    host.sys_root, host.dev_root, host.proc_root = root / "sys", root / "dev", root / "proc"
    host.lock_path, host.cache_path = root / "rack" / "bus.lock", root / "cache" / "aliases.json"
    host.firmware_dir, host.udev_dir = root / "firmware", root / "udev"
    host.commands, host.command_result, host.spawned, host.denied = [], (0, ""), [], set()
    _prune_dead_holders(host.proc_root)
    return host


def _prune_dead_holders(proc_root: Path) -> None:
    """A console killed without its ``stop`` leaves its fake /proc entry: drop entries whose real process is gone."""

    for entry in list(proc_root.iterdir()) if proc_root.exists() else []:
        if not entry.name.isdigit():
            continue
        try:
            os.kill(int(entry.name), 0)
        except ProcessLookupError:
            shutil.rmtree(entry, ignore_errors=True)
        except PermissionError:
            pass


# ----- the SDK: driver_realsense's FakeRs, its values in the world, and a stream that holds the camera --------------------
def load_sdk(world: Path, host):
    _fake_rs, _ = _driver_fakes()
    from driver_realsense.firmware_twin import COLOR_OPTIONS, DEPTH_OPTIONS

    world = Path(world)
    ports = json.loads((world / "ports.json").read_text())
    sdk = StreamingRs(world, host)
    # every option name the streaming camera's RgbdConfig push asks about (a sensor without the row just says no)
    names = {name for _, name in COLOR_OPTIONS + DEPTH_OPTIONS} | set(_fake_rs.OPTION_NAMES)
    sdk.option = SimpleNamespace(**{name: _fake_rs.Option(name) for name in sorted(names)})
    devices, rows = [], d435_rows()
    for camera in CAMERAS:
        serial = camera["realsense_serial"]
        device = _fake_rs.d435(sdk, serial, ports[serial])
        for sensor in device.sensors:
            sensor.rows = dict(rows[sensor.sensor_name])
            sensor.options = sdk.option
            sensor.values = FileValues(world, serial, sensor.sensor_name)
            sensor.get_depth_scale = lambda: 0.001
        device.videos = tuple(camera["videos"])
        devices.append(device)
    sdk.devices = devices
    return sdk


def _base():
    _fake_rs, _ = _driver_fakes()
    return _fake_rs.FakeRs


class StreamingRs:
    """Made a ``FakeRs`` subclass at first use (the driver's tests dir is on sys.path only then): see ``_streaming_class``."""

    def __new__(cls, world, host):
        return _streaming_class()(world, host)


_CLASS = None


def _streaming_class():
    global _CLASS
    if _CLASS is not None:
        return _CLASS
    import numpy as np

    base = _base()

    class Intrinsics(SimpleNamespace):
        pass

    class Profile:
        def __init__(self, device, streams):
            self.device, self.streams = device, streams

        def get_device(self):
            return self.device

        def get_stream(self, stream):
            width, height, fps = self.streams[stream]
            return SimpleNamespace(as_video_stream_profile=lambda: SimpleNamespace(
                width=lambda: width, height=lambda: height, fps=lambda: fps,
                get_intrinsics=lambda: Intrinsics(width=width, height=height, fx=width * 0.94, fy=width * 0.94, ppx=width / 2 - 1.5,
                                                  ppy=height / 2 + 0.75, model="inverse_brown_conrady", coeffs=[0.0] * 5)))

    class Frame:
        def __init__(self, data, number, stamp_ms, metadata):
            self.data, self.number, self.stamp_ms, self.metadata = data, number, stamp_ms, metadata

        def __bool__(self):
            return True

        def get_data(self):
            return self.data

        def get_timestamp(self):
            return self.stamp_ms

        def get_frame_number(self):
            return self.number

        def supports_frame_metadata(self, key):
            return key in self.metadata

        def get_frame_metadata(self, key):
            return self.metadata[key]

    class FrameSet:
        def __init__(self, color, depth):
            self.color, self.depth = color, depth

        def get_color_frame(self):
            return self.color

        def get_depth_frame(self):
            return self.depth

    class Pipeline:
        """Frames at the asked rate; while it runs, this process holds the camera's video nodes in the fake /proc."""

        def __init__(self, sdk):
            self.sdk, self.config, self.number, self.profile = sdk, None, 0, None

        def start(self, config):
            device = next((d for d in self.sdk.devices if d.info["serial_number"] == config.serial), None)
            if device is None:
                raise RuntimeError(f"No device connected with serial {config.serial}")
            self.config, self.device = config, device
            self.sdk.hold(device)
            self.profile = Profile(device, config.streams)
            self.started = time.monotonic()
            return self.profile

        def get_active_profile(self):
            return self.profile

        def stop(self):
            if self.config is None:
                raise RuntimeError("stop() cannot be called before start()")
            self.sdk.release(self.device)
            self.config = None

        def wait_for_frames(self, timeout_ms=5000):
            if self.config is None:
                raise RuntimeError("wait_for_frames cannot be called before start()")
            width, height, fps = self.config.streams[self.sdk.stream.color]
            time.sleep(1.0 / max(1, fps))
            self.number += 1
            serial = self.device.info["serial_number"]
            tint = (40, 90, 200) if serial == CAMERAS[0]["realsense_serial"] else (60, 170, 80)  # overhead blue, side green
            ramp = np.linspace(0.35, 1.0, width, dtype=np.float32)[None, :, None]
            rgb = (np.array(tint, dtype=np.float32)[None, None, :] * ramp * np.ones((height, 1, 1), np.float32)).astype(np.uint8)
            floor_mm = 880 if serial == CAMERAS[0]["realsense_serial"] else 1150
            depth = np.full((height, width), floor_mm, np.uint16)
            depth[height // 3: 2 * height // 3, width // 3: 2 * width // 3] = floor_mm - 120  # an item on the belt
            depth[:6, :] = 0  # a strip of holes, as at a real frame's edge
            color_sensor = self.device.color
            metadata = {self.sdk.frame_metadata_value.actual_exposure: color_sensor.values["exposure"],
                        self.sdk.frame_metadata_value.gain_level: color_sensor.values["gain"]}
            stamp = time.time() * 1000.0
            return FrameSet(Frame(rgb, self.number, stamp, metadata), Frame(depth, self.number, stamp, {}))

    class Config:
        def __init__(self):
            self.serial, self.streams = None, {}

        def enable_device(self, serial):
            self.serial = serial

        def enable_stream(self, stream, width, height, _format, fps):
            self.streams[stream] = (int(width), int(height), int(fps))

    class Align:
        def __init__(self, _to):
            pass

        def process(self, frames):
            return frames

    class Streaming(base):
        """driver_realsense's ``FakeRs`` (sensors, options, ranges), able to stream: ``rs.pipeline`` / ``rs.config`` /
        ``rs.align`` / ``rs.stream`` / ``rs.format`` / ``rs.frame_metadata_value``, the slice ``RealSenseCamera`` calls."""

        stream = SimpleNamespace(color="stream.color", depth="stream.depth")
        format = SimpleNamespace(rgb8="format.rgb8", z16="format.z16")
        frame_metadata_value = SimpleNamespace(actual_exposure="actual_exposure", gain_level="gain_level")

        def __init__(self, world, host):
            super().__init__()
            self.world, self.host = Path(world), host

        def pipeline(self, *_args, **_kwargs):
            self.pipelines += 1
            return Pipeline(self)

        def config(self):
            return Config()

        def align(self, to):
            return Align(to)

        def hold(self, device) -> None:
            process = self.host.proc_root / str(os.getpid())
            (process / "fd").mkdir(parents=True, exist_ok=True)
            (process / "cmdline").write_bytes(b"\0".join(part.encode() for part in sys.orig_argv) + b"\0")
            (process / "comm").write_text("python3\n")
            for number, index in enumerate(device.videos, start=3):
                link = process / "fd" / str(number)
                if not link.is_symlink():
                    link.symlink_to(self.host.dev_root / f"video{index}")

        def release(self, _device) -> None:
            shutil.rmtree(self.host.proc_root / str(os.getpid()), ignore_errors=True)

    _CLASS = Streaming
    return _CLASS


# ----- the two programs the shipped declaration runs ------------------------------------------------------------------------
def run_diagnostics(world: Path, argv: list[str]) -> int:
    """``python -m driver_realsense.diagnostics <argv>`` with the world's sysfs, /proc, lock, cache and SDK."""

    from driver_realsense import diagnostics

    host = load_host(world)
    sdk = load_sdk(world, host)
    env = host.environment(sdk, clock=time.time, own_pid=os.getpid())
    return diagnostics.main(argv, env=env)


def patch_for_console(world: Path) -> None:
    """The console's ``select_device`` / ``open_device`` / ``RealSenseCamera`` reach the world's SDK and sysfs."""

    import driver_realsense.device as device
    import driver_realsense.real as real

    host = load_host(world)
    sdk = load_sdk(world, host)
    original = device._devices
    device._devices = lambda rs, sys_root: original(sdk, host.sys_root)  # noqa: ARG005 - the world's, whatever is asked
    real._load_pyrealsense2 = lambda: sdk
    sys.modules["pyrealsense2"] = sdk
    import atexit

    atexit.register(lambda: sdk.release(None))
