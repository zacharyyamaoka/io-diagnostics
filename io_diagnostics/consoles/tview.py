"""tview's console syntax (moteus_tool --console), parsed: the lines the Command tab sends (docs/command-v1.md).

Pure stdlib and imported from two places: the host (``io_diagnostics.command``) refuses a line before it reaches a
device, and the console process (``moteus_console.py``, in the driver's own env) parses the same line again to build
the driver's command. WHY one parser for both (docs/peps/0011): a line the host accepted can never mean something else
on the other side of the pipe.

Units are the board's: output revolutions, rev/s and N.m. Accepted:

    d pos <position> <velocity> <max_torque> [p<kp scale> d<kd scale> i<ilimit scale> f<N.m> t<timeout s> v<rev/s>
          a<rev/s^2> b<0|1>]                  position nan = hold / track the velocity; max_torque nan = the board's
    d stop
    conf get <key> | conf set <key> <value> | conf enumerate
    tel get servo_stats | tel get servo_cmd | tel list
    gen <step|square|sine|chirp> <amplitude rev> <frequency Hz> <max_torque> [c<centre rev>]   this console's own verb, not the
          board's: a signal the console process streams as d pos at its 50 Hz (docs/peps/0011); centre = where the joint is
    gen stop                                  the signal off, then d stop

Where this is stricter than the board (each a refusal, never a silent change): a motion number that does not parse is
refused (the board's strtof reads "abc" as 0, which would move a joint to 0); ``inf`` is refused; a negative gain scale,
a max torque <= 0, a timeout < 0 and a position beyond the firmware's +-32768 rev are out of range. ``conf write`` is the
Configuration tab's Save (it backs up first), never a console line here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

# WHY: the firmware refuses position bounds beyond this (kInvalidLimits, moteus bldc_servo.cc), so no real target is past it
MAX_POSITION_REV = 32768.0
# WHY 3600 s for tnan: driver_moteus' MoteusCommand takes a finite watchdog only; an hour is "none" for a person at a page,
# and the host's lease still stops the board within a second of the page going away (docs/peps/0011)
TNAN_WATCHDOG_S = 3600.0
DPOS_OPTIONS = "p<kp scale> d<kd scale> i<ilimit scale> f<feedforward N.m> t<timeout s> v<velocity limit rev/s> a<accel limit rev/s2> b1"
VERBS = ("d pos", "d stop", "conf get", "conf set", "conf enumerate", "tel get", "tel list", "gen", "gen stop")
# what the host's command.py asks every console syntax (docs/command-v1.md): the verbs a GUI may stream (resent by the console at its
# rate), and the verbs the console itself turns into a stream (logged once, as a stream)
STREAM_VERBS = ("d pos",)
SIGNAL_VERBS = ("gen",)
SIGNAL_NOTE = "a signal the console streams as d pos"
WAVES = ("step", "square", "sine", "chirp")
MAX_GEN_HZ = 20.0  # WHY: a 50 Hz stream draws a 20 Hz sine with 2.5 samples a period; past that it is aliasing, not a signal
# the console's words a person may know from tview that this driver cannot carry yet: refused with the reason
NOT_SUPPORTED = {
    "d brake": "d brake is not in driver_moteus' command API yet (MoteusCommand is position mode only)",
    "d rezero": "d rezero is not in driver_moteus' API yet",
    "d exact": "d exact is not in driver_moteus' API yet",
    "d cfg-set-output": "d cfg-set-output is not in driver_moteus' API yet",
    "d index": "d index is not in driver_moteus' API yet",
    "conf load": "conf load (flash -> RAM) is not in driver_moteus' API yet",
    "conf default": "conf default is not in driver_moteus' API yet",
    "conf write": "conf write is the Configuration tab's Save (it backs the board's config up first)",
    "tel stop": "tel stop: this console polls telemetry itself; nothing to stop",
    "tel fmt": "tel fmt: this console reads telemetry through the driver, not as raw channels",
}
TEL_CHANNELS = ("servo_stats", "servo_cmd")


class Refused(ValueError):
    """A line the host never sends: ``code`` (UnknownCommand, BadArgument, OutOfRange, NotSupported) and the words."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message

    def reply(self) -> list[str]:
        return [f"ERR {self.message}"]


@dataclass(frozen=True)
class DPos:
    """One ``d pos`` line, in board units. ``position`` None = nan (hold / track velocity); ``max_torque`` None = nan (the
    board's default); ``timeout`` None = the board's ``servo.default_timeout_s``, ``math.inf`` = tnan (no watchdog)."""

    position: float | None
    velocity: float
    max_torque: float | None
    kp_scale: float = 1.0
    kd_scale: float = 1.0
    ilimit_scale: float = 1.0
    feedforward: float = 0.0
    timeout: float | None = None
    velocity_limit: float | None = None  # None: the board's default; a negative number: no limit
    accel_limit: float | None = None
    ignore_bounds: bool = False
    notes: tuple[str, ...] = field(default=())


@dataclass(frozen=True)
class Gen:
    """One ``gen`` line: the wave, its amplitude (rev), frequency (Hz), the max torque of every d pos it sends (None = nan, the
    board's default), and its centre (rev; None = wherever the joint is when it starts)."""

    wave: str
    amplitude: float
    frequency: float
    max_torque: float | None
    centre: float | None = None


@dataclass(frozen=True)
class Line:
    """A parsed line: ``verb`` (one of VERBS), its ``dpos`` for ``d pos``, ``key`` / ``value`` for conf, ``channel`` for tel."""

    verb: str
    text: str
    dpos: DPos | None = None
    gen: Gen | None = None
    key: str = ""
    value: str = ""
    channel: str = ""

    @property
    def moves(self) -> bool:
        """True for a line that commands motion (or its end): the ones that take over from a GUI stream."""
        return self.verb in ("d pos", "d stop", "gen", "gen stop")


def _number(word: str, what: str, *, allow_nan: bool) -> float:
    text = word.strip().lower()
    if text in ("nan", "+nan", "-nan"):
        if allow_nan:
            return math.nan
        raise Refused("BadArgument", f"{what} cannot be nan")
    try:
        value = float(text)
    except ValueError:
        raise Refused("BadArgument", f"{what} {word!r} is not a number") from None
    if math.isinf(value):
        raise Refused("OutOfRange", f"{what} {word} is not finite")
    return value


def _dpos(words: list[str]) -> DPos:
    names = ("position", "velocity", "max torque")
    if len(words) < 3:
        raise Refused("BadArgument", f"missing {names[len(words)]}: d pos <position> <velocity> <max_torque> [{DPOS_OPTIONS}]")
    position = _number(words[0], "position", allow_nan=True)
    velocity = _number(words[1], "velocity", allow_nan=True)
    max_torque = _number(words[2], "max torque", allow_nan=True)
    if not math.isnan(position) and abs(position) > MAX_POSITION_REV:
        raise Refused("OutOfRange", f"position {words[0]} rev is beyond the firmware's +-{MAX_POSITION_REV:g} rev")
    if not math.isnan(max_torque) and max_torque <= 0.0:
        raise Refused("OutOfRange", f"max torque {words[2]} must be > 0 N.m (nan = the board's default)")
    fields: dict = {}
    notes: list[str] = []
    for option in words[3:]:
        letter, rest = option[:1], option[1:]
        if letter in ("p", "d", "i"):
            scale = _number(rest, f"{letter} (gain scale)", allow_nan=False)
            if scale < 0.0:
                raise Refused("OutOfRange", f"{option}: a gain scale is >= 0")
            fields[{"p": "kp_scale", "d": "kd_scale", "i": "ilimit_scale"}[letter]] = scale
        elif letter == "f":
            fields["feedforward"] = _number(rest, "f (feedforward N.m)", allow_nan=False)
        elif letter == "t":
            timeout = _number(rest, "t (timeout s)", allow_nan=True)
            if math.isnan(timeout):
                fields["timeout"] = math.inf
                notes.append(f"tnan: sent as a {TNAN_WATCHDOG_S:g} s watchdog (driver_moteus takes a finite one); the page's lease still stops it")
            elif timeout < 0.0:
                raise Refused("OutOfRange", f"{option}: a timeout is >= 0 s (0 = the board's default)")
            else:
                fields["timeout"] = None if timeout == 0.0 else timeout
        elif letter in ("v", "a"):
            limit = _number(rest, f"{letter} (limit)", allow_nan=True)
            fields["velocity_limit" if letter == "v" else "accel_limit"] = None if math.isnan(limit) else limit
        elif letter == "b":
            fields["ignore_bounds"] = _number(rest or "1", "b (ignore bounds)", allow_nan=False) != 0.0
        elif letter == "s":
            raise Refused("NotSupported", "s (stop position) is no longer supported by the firmware (fault 45)")
        elif letter in ("o", "c"):
            raise Refused("NotSupported", f"{letter} (fixed voltage / current override) is not in driver_moteus' API")
        else:
            raise Refused("BadArgument", f"unknown d pos option {option!r}: {DPOS_OPTIONS}")
    return DPos(position=None if math.isnan(position) else position, velocity=0.0 if math.isnan(velocity) else velocity,
                max_torque=None if math.isnan(max_torque) else max_torque, notes=tuple(notes), **fields)


def _gen(words: list[str]) -> Gen:
    usage = f"gen {'|'.join(WAVES)} <amplitude rev> <frequency Hz> <max_torque> [c<centre rev>]"
    if not words or words[0] not in WAVES:
        raise Refused("BadArgument", usage)
    if len(words) < 4:
        raise Refused("BadArgument", f"missing {('amplitude', 'frequency', 'max torque')[len(words) - 1]}: {usage}")
    amplitude = _number(words[1], "amplitude", allow_nan=False)
    frequency = _number(words[2], "frequency", allow_nan=False)
    max_torque = _number(words[3], "max torque", allow_nan=True)
    if abs(amplitude) > MAX_POSITION_REV:
        raise Refused("OutOfRange", f"amplitude {words[1]} rev is beyond the firmware's +-{MAX_POSITION_REV:g} rev")
    if not 0.0 < frequency <= MAX_GEN_HZ:
        raise Refused("OutOfRange", f"frequency {words[2]} Hz: 0 < f <= {MAX_GEN_HZ:g} Hz (the stream is 50 Hz)")
    if not math.isnan(max_torque) and max_torque <= 0.0:
        raise Refused("OutOfRange", f"max torque {words[3]} must be > 0 N.m (nan = the board's default)")
    centre = None
    for option in words[4:]:
        if option[:1] != "c":
            raise Refused("BadArgument", f"unknown gen option {option!r}: c<centre rev>")
        centre = _number(option[1:], "c (centre rev)", allow_nan=False)
    return Gen(words[0], amplitude, frequency, None if math.isnan(max_torque) else max_torque, centre)


def setpoint(gen: Gen, t: float, centre: float) -> tuple[float, float]:
    """``(position rev, velocity rev/s)`` of the signal ``t`` s after it started, around ``centre``. A step rises at 0.3 s and holds;
    a square is +-amplitude/2; a chirp sweeps 0.2 Hz -> 2x the frequency over 10 s, then again."""

    a, f = gen.amplitude, gen.frequency
    if gen.wave == "step":
        return centre + (a if t >= 0.3 else 0.0), 0.0
    if gen.wave == "square":
        return centre + (-a / 2 if int(t * f * 2) % 2 else a / 2), 0.0
    if gen.wave == "sine":
        return centre + a * math.sin(2 * math.pi * f * t), a * 2 * math.pi * f * math.cos(2 * math.pi * f * t)
    f0, f1, period = 0.2, 2.0 * f, 10.0
    k, tt = (f1 - f0) / period, t % period
    phase = 2 * math.pi * (f0 * tt + k * tt * tt / 2)
    return centre + a * math.sin(phase), a * 2 * math.pi * (f0 + k * tt) * math.cos(phase)


def parse(text: str) -> Line:
    """One console line -> ``Line``; raises ``Refused`` for anything this console never sends."""

    if not isinstance(text, str):
        raise Refused("BadArgument", "a line is text")
    words = text.strip().split()
    if not words:
        raise Refused("BadArgument", "an empty line")
    if len(text) > 400:
        raise Refused("BadArgument", "a line is at most 400 characters")
    head = " ".join(words[:2])
    if head in NOT_SUPPORTED:
        raise Refused("NotSupported", NOT_SUPPORTED[head])
    clean = " ".join(words)
    if head == "d pos":
        return Line("d pos", clean, dpos=_dpos(words[2:]))
    if head == "d stop":
        return Line("d stop", clean)
    if head == "gen stop":
        return Line("gen stop", clean)
    if words[0] == "gen":
        return Line("gen", clean, gen=_gen(words[1:]))
    if head in ("conf get", "conf set"):
        if len(words) < 3:
            raise Refused("BadArgument", f"missing key: {head} <key>{' <value>' if head == 'conf set' else ''}")
        if head == "conf set" and len(words) < 4:
            raise Refused("BadArgument", f"missing value: conf set {words[2]} <value>")
        return Line(head, clean, key=words[2], value=" ".join(words[3:]))
    if head == "conf enumerate":
        return Line(head, clean)
    if head == "tel list":
        return Line(head, clean)
    if head == "tel get":
        if len(words) < 3 or words[2] not in TEL_CHANNELS:
            raise Refused("BadArgument", f"tel get {' | '.join(TEL_CHANNELS)}")
        return Line(head, clean, channel=words[2])
    if words[0] in ("d", "conf", "tel"):
        raise Refused("UnknownCommand", f"unknown command {head!r} (help lists what this console sends)")
    raise Refused("UnknownCommand", f"unknown command {words[0]!r}: d pos | d stop | conf get/set/enumerate | tel get/list")


__all__ = ["DPOS_OPTIONS", "DPos", "Gen", "Line", "WAVES", "setpoint", "MAX_POSITION_REV", "NOT_SUPPORTED", "Refused", "SIGNAL_NOTE", "SIGNAL_VERBS",
           "STREAM_VERBS", "TNAN_WATCHDOG_S", "VERBS", "parse"]
