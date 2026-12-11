"""The OBSBOT console's syntax: the obsbot-agent / obsbot-net verbs agents already type, parsed (docs/command-v1.md).

Pure stdlib and imported from two places, like ``tview``: the host (``io_diagnostics.command``) refuses a line before it
reaches the camera, and the console process (``obsbot_console.py``, in driver_obsbot's own env) parses the same line again
to drive the camera. WHY these verbs (proposal A "Aim the picture", reports/command-page-obsbot-2026-12-10.html): every
click on the picture prints the exact line an agent would type, so the page teaches the agents' language.

Degrees in the picture's frame: +pan aims right, +tilt aims up, zoom 0 (wide) to 100 (tight). Accepted (a leading
``obsbot-agent`` or ``obsbot-net`` is dropped, so a line pasted from a shell works):

    status                                         pose, ranges and the move counter; sends nothing
    snapshot                                       a fresh picture
    goto [--pan DEG] [--tilt DEG] [--zoom 0-100]   absolute aim; an axis left out holds
    look left|right|up|down [--degrees N]          a relative turn, default 20 degrees
    zoom in|out|N                                  in / out = +-20; N absolute
    center                                         pan 0, tilt 0, widest zoom
    center-on --x X --y Y [--image-width W --image-height H]   the pixel (in a W x H picture, default 1920 x 1080) to the middle
    scan [--steps 5] [--span 120] [--tilt T]       a pan sweep, one picture per step, then home

Where it is stricter than the camera (each a refusal, never a silent change): a number that does not parse, ``nan`` and
``inf``, a non-integer zoom, a pixel outside the picture, ``--steps`` outside 1..25. Out-of-range ANGLES are not refused:
the camera clamps them at its stops (driver_obsbot ``move_to``), and the reply says which axis held at its stop.
``--out FILE`` is refused: the console's pictures go to the page, never to a file the host would have to clean.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

PREFIXES = ("obsbot-agent", "obsbot-net")
DIRECTIONS = ("left", "right", "up", "down")
LOOK_DEFAULT_DEG = 20.0
ZOOM_STEP = 20  # driver_obsbot.net.cli ZOOM_STEP
PICTURE = (1920, 1080)  # the capture the pixel coordinates of center-on are in (obsbot-agent's snapshot)
MAX_SCAN_STEPS = 25
VERBS = ("status", "snapshot", "goto", "look", "zoom", "center", "center-on", "scan")
# what command.py asks every syntax: no line is streamed by the page; scan is the console's own sweep (logged once)
STREAM_VERBS: tuple[str, ...] = ()
SIGNAL_VERBS = ("scan",)
SIGNAL_NOTE = "a sweep the console runs: one picture per step, then home"
OPTIONS = {
    "status": (), "snapshot": (), "center": (),
    "goto": ("--pan", "--tilt", "--zoom"),
    "look": ("--degrees",),
    "zoom": (),
    "center-on": ("--x", "--y", "--image-width", "--image-height"),
    "scan": ("--steps", "--span", "--tilt"),
}
USAGE = {
    "status": "status",
    "snapshot": "snapshot",
    "goto": "goto [--pan DEG] [--tilt DEG] [--zoom 0-100]",
    "look": "look left|right|up|down [--degrees N]",
    "zoom": "zoom in|out|N",
    "center": "center",
    "center-on": "center-on --x X --y Y [--image-width W --image-height H]",
    "scan": "scan [--steps 5] [--span 120] [--tilt T]",
}


class Refused(ValueError):
    """A line the host never sends: ``code`` (UnknownCommand, BadArgument, OutOfRange, NotSupported) and the words."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message

    def reply(self) -> list[str]:
        return [f"ERR {self.message}"]


@dataclass(frozen=True)
class Line:
    """One parsed line: ``text`` (canonical, what the host logs and the console runs), ``verb`` and its arguments."""

    text: str
    verb: str
    pan: float | None = None  # goto: absolute; look: the signed relative turn; scan: unused
    tilt: float | None = None
    zoom: int | None = None  # goto / zoom N: absolute
    zoom_by: int | None = None  # zoom in / out
    x: float | None = None
    y: float | None = None
    width: int = PICTURE[0]
    height: int = PICTURE[1]
    steps: int = 5
    span: float = 120.0
    notes: tuple[str, ...] = field(default=())

    @property
    def moves(self) -> bool:
        return self.verb not in ("status", "snapshot")


def _number(word: str | None, what: str) -> float:
    if word is None:
        raise Refused("BadArgument", f"argument {what}: expected one argument")
    try:
        value = float(word)
    except ValueError:
        raise Refused("BadArgument", f"argument {what}: invalid float value: {word!r}") from None
    if not math.isfinite(value):
        raise Refused("OutOfRange", f"argument {what}: {word} is not a finite number")
    return value


def _integer(word: str | None, what: str) -> int:
    value = _number(word, what)
    if not float(value).is_integer() or "." in str(word) or "e" in str(word).lower():
        raise Refused("BadArgument", f"argument {what}: invalid int value: {word!r}")
    return int(value)


def _options(verb: str, words: list[str], positional: int = 0) -> tuple[dict[str, str], list[str]]:
    allowed = OPTIONS[verb]
    found: dict[str, str] = {}
    rest: list[str] = []
    index = 0
    while index < len(words):
        word = words[index]
        if word.startswith("--"):
            name, _, inline = word.partition("=")
            if name == "--out":
                raise Refused("NotSupported", "--out: the console's pictures go to this page, never to a file")
            if name not in allowed:
                raise Refused("BadArgument", f"unrecognized arguments: {word} (usage: {USAGE[verb]})")
            if inline:
                found[name] = inline
            else:
                index += 1
                if index >= len(words):
                    raise Refused("BadArgument", f"argument {name}: expected one argument")
                found[name] = words[index]
        else:
            rest.append(word)
        index += 1
    if len(rest) > positional:
        raise Refused("BadArgument", f"unrecognized arguments: {' '.join(rest[positional:])} (usage: {USAGE[verb]})")
    return found, rest


def _fmt(value: float) -> str:
    return format(value, "g")


def parse(text: str) -> Line:
    """One console line -> ``Line``; raises ``Refused`` for anything this console never sends."""

    if not isinstance(text, str):
        raise Refused("BadArgument", "a line is text")
    words = text.split()
    if not words:
        raise Refused("BadArgument", "an empty line")
    if len(text) > 400:
        raise Refused("BadArgument", "a line is at most 400 characters")
    while words and words[0] in PREFIXES:
        words = words[1:]
    if not words:
        raise Refused("BadArgument", f"what should the camera do? {' | '.join(VERBS)}")
    verb, args = words[0], words[1:]
    if verb not in VERBS:
        raise Refused("UnknownCommand", f"argument command: invalid choice: {verb!r} (choose from {', '.join(VERBS)})")
    if verb in ("status", "snapshot", "center"):
        _options(verb, args)
        return Line(verb, verb)
    if verb == "goto":
        found, _ = _options(verb, args)
        pan = _number(found["--pan"], "--pan") if "--pan" in found else None
        tilt = _number(found["--tilt"], "--tilt") if "--tilt" in found else None
        zoom = _integer(found["--zoom"], "--zoom") if "--zoom" in found else None
        if pan is None and tilt is None and zoom is None:
            raise Refused("BadArgument", "goto needs at least one of --pan, --tilt, --zoom")
        parts = ["goto"] + (["--pan", _fmt(pan)] if pan is not None else []) + (["--tilt", _fmt(tilt)] if tilt is not None else []) \
            + (["--zoom", str(zoom)] if zoom is not None else [])
        return Line(" ".join(parts), verb, pan=pan, tilt=tilt, zoom=zoom)
    if verb == "look":
        found, rest = _options(verb, args, positional=1)
        if not rest or rest[0] not in DIRECTIONS:
            raise Refused("BadArgument", f"argument direction: invalid choice: {rest[0] if rest else ''!r} (choose from {', '.join(DIRECTIONS)})")
        degrees = _number(found["--degrees"], "--degrees") if "--degrees" in found else LOOK_DEFAULT_DEG
        if not 0 < degrees <= 360:
            raise Refused("OutOfRange", f"argument --degrees: {degrees:g} is not in (0, 360]")
        direction = rest[0]
        pan = degrees if direction == "right" else -degrees if direction == "left" else None
        tilt = degrees if direction == "up" else -degrees if direction == "down" else None
        canonical = f"look {direction}" + ("" if degrees == LOOK_DEFAULT_DEG else f" --degrees {_fmt(degrees)}")
        return Line(canonical, verb, pan=pan, tilt=tilt)
    if verb == "zoom":
        _found, rest = _options(verb, args, positional=1)
        amount = rest[0] if rest else ""
        if amount in ("in", "out"):
            return Line(f"zoom {amount}", verb, zoom_by=ZOOM_STEP if amount == "in" else -ZOOM_STEP)
        if not amount:
            raise Refused("BadArgument", "zoom takes in, out or an integer 0-100")
        zoom = _integer(amount, "amount")
        return Line(f"zoom {zoom}", verb, zoom=zoom)
    if verb == "center-on":
        found, _ = _options(verb, args)
        if "--x" not in found or "--y" not in found:
            raise Refused("BadArgument", "the following arguments are required: --x, --y")
        x, y = _number(found["--x"], "--x"), _number(found["--y"], "--y")
        width = _integer(found["--image-width"], "--image-width") if "--image-width" in found else PICTURE[0]
        height = _integer(found["--image-height"], "--image-height") if "--image-height" in found else PICTURE[1]
        if width <= 0 or height <= 0:
            raise Refused("OutOfRange", f"a {width}x{height} picture has no pixels")
        if not (0 <= x < width and 0 <= y < height):
            raise Refused("OutOfRange", f"pixel ({_fmt(x)}, {_fmt(y)}) is outside the {width}x{height} picture")
        canonical = f"center-on --x {_fmt(x)} --y {_fmt(y)}" + ("" if (width, height) == PICTURE else f" --image-width {width} --image-height {height}")
        return Line(canonical, verb, x=x, y=y, width=width, height=height)
    # scan
    found, _ = _options(verb, args)
    steps = _integer(found["--steps"], "--steps") if "--steps" in found else 5
    if not 1 <= steps <= MAX_SCAN_STEPS:
        raise Refused("OutOfRange", f"--steps must be 1..{MAX_SCAN_STEPS}")
    span = _number(found["--span"], "--span") if "--span" in found else 120.0
    if not 0 <= span <= 360:
        raise Refused("OutOfRange", f"--span {span:g} is not in [0, 360] degrees")
    tilt = _number(found["--tilt"], "--tilt") if "--tilt" in found else None
    canonical = f"scan --steps {steps} --span {_fmt(span)}" + (f" --tilt {_fmt(tilt)}" if tilt is not None else "")
    return Line(canonical, verb, tilt=tilt, steps=steps, span=span)


def scan_pans(steps: int, span: float) -> list[float]:
    """The pan of each scan step (obsbot-agent's sweep): evenly over ``span`` centred on 0."""

    if steps == 1:
        return [0.0]
    return [-span / 2 + span * index / (steps - 1) for index in range(steps)]


__all__ = ["DIRECTIONS", "Line", "PICTURE", "PREFIXES", "Refused", "SIGNAL_NOTE", "SIGNAL_VERBS", "STREAM_VERBS", "USAGE", "VERBS",
           "ZOOM_STEP", "parse", "scan_pans"]
