"""The RealSense console's syntax: driver_realsense's own Python calls, parsed (docs/command-v1.md).

Pure stdlib and imported from two places, like ``tview``: the host (``io_diagnostics.command``) refuses a line before it
reaches the camera, and the console process (``realsense_console.py``, in driver_realsense's own env) parses it again.
WHY Python calls (proposal B "Probe the frame", reports/command-page-realsense-2026-12-10.html): the lines the GUI echoes
are the driver's API (``RealSenseCamera`` / ``FirmwareTwin``), so they paste straight into a script. ``cam`` is the open
camera; ``f`` is the frame on screen (the frozen capture, else the stream's latest). Accepted:

    cam.start()  cam.stop()  cam.hardware_reset()     stream on / off; power-cycle (options back to defaults)
    f = cam.capture()                                 freeze: f is this capture until f = None
    f = None                                          follow the stream again (sends nothing to the camera)
    cam.conf_get("depth.laser_power")                 one option, as the device holds it
    cam.conf_set("depth.laser_power", 210)            one option; the device refuses, snaps to its step, or keeps it
    cam.conf_options()  cam.read_back()               the option table; what the device is really doing
    f.point(u, v)                                     the 3D point (mm, camera frame) at a pixel of the colour stream
    f.roi(u0, v0, u1, v1)                             depth statistics over a box
    f.depth_m[v, u]                                   one depth, metres (numpy's row, column order)

``f.point`` / ``f.roi`` are this console's helpers on ``RgbdFrame`` (the mock's proposal; today the driver has
``f.depth_m[v, u]`` and ``cam.description.color_intrinsics``). Where it is stricter than Python: a value that is not a
plain number or True / False, ``nan`` / ``inf``, a negative pixel, a box with u0 >= u1 or v0 >= v1.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

MAX_PIXEL = 8192
CALLS = ("cam.start()", "cam.stop()", "cam.hardware_reset()", "f = cam.capture()", "f = None", "cam.conf_get(", "cam.conf_set(",
         "cam.conf_options()", "cam.read_back()", "f.point(", "f.roi(", "f.depth_m[")
STREAM_VERBS: tuple[str, ...] = ()
SIGNAL_VERBS: tuple[str, ...] = ()
OPTION = re.compile(r"^[a-z_]+(\.[a-z_0-9]+)?$")


class Refused(ValueError):
    """A line the host never sends: ``code`` (UnknownCommand, BadArgument, OutOfRange) and the words, Python-flavoured."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message

    def reply(self) -> list[str]:
        return [f"ERR {self.message}"]


@dataclass(frozen=True)
class Line:
    text: str
    verb: str  # start | stop | hardware_reset | capture | live | conf_get | conf_set | conf_options | read_back | point | roi | depth
    option: str = ""
    value: float | None = None
    pixels: tuple[int, ...] = ()

    @property
    def moves(self) -> bool:  # WHY the name (command.py asks it of every syntax): a line that changes the camera
        return self.verb in ("start", "stop", "hardware_reset", "conf_set")


def _pixels(args: str, count: int, what: str) -> tuple[int, ...]:
    words = [word.strip() for word in args.split(",")]
    if len(words) != count or not all(re.fullmatch(r"-?\d+", word) for word in words):
        raise Refused("BadArgument", f"TypeError: {what} takes {count} integer pixels")
    values = tuple(int(word) for word in words)
    if any(value < 0 or value >= MAX_PIXEL for value in values):
        raise Refused("OutOfRange", f"IndexError: pixel {values} is outside the frame")
    return values


def _value(word: str) -> float:
    word = word.strip()
    if word in ("True", "False"):
        return 1.0 if word == "True" else 0.0
    if not re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", word):
        raise Refused("BadArgument", f"NameError: {word!r} is not a number, True or False")
    value = float(word)
    if not math.isfinite(value):
        raise Refused("OutOfRange", f"ValueError: {word} is not finite")
    return value


def _number_text(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else format(value, "g")


def parse(text: str) -> Line:
    if not isinstance(text, str):
        raise Refused("BadArgument", "a line is text")
    line = re.sub(r"\s+", " ", text.split("#", 1)[0]).strip()
    if not line:
        raise Refused("BadArgument", "an empty line")
    if len(line) > 400:
        raise Refused("BadArgument", "a line is at most 400 characters")
    compact = line.replace(" ", "")
    simple = {"cam.start()": "start", "cam.start(RgbdConfig())": "start", "cam.stop()": "stop", "cam.hardware_reset()": "hardware_reset",
              "f=cam.capture()": "capture", "cam.capture()": "capture", "f=None": "live", "cam.conf_options()": "conf_options",
              "cam.read_back()": "read_back"}
    if compact in simple:
        verb = simple[compact]
        canonical = {"start": "cam.start()", "capture": "f = cam.capture()", "live": "f = None"}.get(verb, compact)
        return Line(canonical, verb)
    found = re.fullmatch(r"cam\.conf_get\(\s*[\"']([^\"']+)[\"']\s*\)", line)
    if found:
        option = found[1]
        if not OPTION.match(option):
            raise Refused("BadArgument", f"OptionNotSupportedError: {option!r} is not an option name (sensor.option)")
        return Line(f'cam.conf_get("{option}")', "conf_get", option=option)
    found = re.fullmatch(r"cam\.conf_set\(\s*[\"']([^\"']+)[\"']\s*,\s*(.*?)\s*\)", line)
    if found:
        option = found[1]
        if not OPTION.match(option):
            raise Refused("BadArgument", f"OptionNotSupportedError: {option!r} is not an option name (sensor.option)")
        value = _value(found[2])
        shown = found[2].strip() if found[2].strip() in ("True", "False") else _number_text(value)
        return Line(f'cam.conf_set("{option}", {shown})', "conf_set", option=option, value=value)
    found = re.fullmatch(r"f\.point\((.*)\)", compact)
    if found:
        u, v = _pixels(found[1], 2, "f.point(u, v)")
        return Line(f"f.point({u}, {v})", "point", pixels=(u, v))
    found = re.fullmatch(r"f\.roi\((.*)\)", compact)
    if found:
        box = _pixels(found[1], 4, "f.roi(u0, v0, u1, v1)")
        if box[2] <= box[0] or box[3] <= box[1]:
            raise Refused("OutOfRange", "ValueError: roi needs u0 < u1 and v0 < v1")
        return Line(f"f.roi({', '.join(map(str, box))})", "roi", pixels=box)
    found = re.fullmatch(r"f\.depth_m\[(.*)\]", compact)
    if found:
        v, u = _pixels(found[1], 2, "f.depth_m[v, u]")
        return Line(f"f.depth_m[{v}, {u}]", "depth", pixels=(u, v))
    if re.match(r"^(cam|f)\.\w+", compact):
        raise Refused("UnknownCommand", f"AttributeError: {compact.split('(')[0].split('[')[0]!r} is not a call this console makes; try help")
    raise Refused("UnknownCommand", "SyntaxError: not a driver call (try help)")


__all__ = ["CALLS", "Line", "Refused", "SIGNAL_VERBS", "STREAM_VERBS", "parse"]
