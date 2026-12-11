"""The moteus Command-tab console: one board, tview's lines in, telemetry out, the 50 Hz resend owned here (docs/peps/0011).

Run by the host (``io_diagnostics.command``) in the DRIVER's env, never imported by it:

    uv run --quiet --project /home/bam/driver_moteus python <io-diagnostics>/io_diagnostics/consoles/moteus_console.py \
        --entity can/11 --backend firmware_twin

Speaks JSON lines. In (stdin, from the host):

    {"op": "line", "id": 3, "line": "d pos 0.1 0 2"}               one line, sent once (a typed line; ends a stream)
    {"op": "stream", "id": 4, "line": "d pos 0.1 0 2", "hz": 50}   sent now, then resent every 1/hz s until replaced
    {"op": "line", "id": 6, "line": "gen sine 0.1 1 2"}            a signal, streamed as d pos at 1/hz until replaced or stopped
    {"op": "stop", "id": 5, "why": "..."}                           stream off, then d stop
    {"op": "beat"}                                                  the host's lease (any line counts)
    {"op": "exit"}                                                  d stop, then exit

Out (stdout): one ``{"ready": ...}`` line, a ``{"id": n, "reply": [...]}`` per request, a telemetry sample per tick
(``{"sample": {...}}``, output revolutions, rev/s, N.m) and ``{"event": ...}`` lines (the lease ran out).

WHY the resend lives here (docs/peps/0011): moteus obeys a position command for ``servo.default_timeout_s`` (0.1 s), and
this process holds the driver, so its clock is the one next to the transport. It stops the board itself when the host
goes quiet for ``--lease-s`` or its stdin closes.

Backends: ``firmware_twin`` (driver_moteus' twin on a wall clock; nothing opens) and ``real`` (``--fdcanusb <serial>``:
the board through mjbots' SDK). WHY the backend is the host's word, never a default: driver_moteus' ``Servo`` has none.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tview  # noqa: E402  (the shared parser, a sibling file: this script never imports the io_diagnostics package)

TAU = 2.0 * math.pi
TORQUE_FACTOR = 1.5 / math.sqrt(3.0) * 60.0 / TAU  # firmware.py: Kt = TORQUE_FACTOR / Kv
CONTROL_MODES = (10, 11, 12, 15)
READY_KEYS = ("servopos.position_min", "servopos.position_max", "servo.default_timeout_s", "servo.timeout_mode",
              "motor_position.rotor_to_output_ratio", "servo.max_current_A", "motor.Kv", "servo.pid_position.kp",
              "servo.pid_position.kd", "servo.pid_position.ki", "servo.max_velocity")


def finite(value):
    """A number for JSON (the page's JSON.parse takes no NaN): NaN / inf -> None."""
    if value is None:
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def fmt(value) -> str:
    value = float(value)
    return "nan" if math.isnan(value) else format(value, ".6g")


class Console:
    def __init__(self, servo, backend: str, hz: float, lease_s: float, write, clock=None):
        self.servo, self.backend, self.hz, self.lease_s, self.write = servo, backend, hz, lease_s, write
        self.model_id, self.image = "", ""
        # WHY a virtual clock for the twin, stepped one tick per tick: the twin integrates the board's 30 kHz loop in Python at
        # ~0.6 of real time (measured 2026-12-10: 11 ms per 20 ms tick, spikes past 100 ms), so on the wall clock one slow
        # tick lets more than servo.default_timeout_s of board time pass with no command and the board drops to Timeout
        # for a reason the twin made up. On board time the resend is exactly every 1/hz s; when the host is slow the
        # twin runs slower than real time, and the sample says how much (``rt``).
        self.clock = clock
        self.board_t = 0.0
        self.rt_window: list[tuple[float, float]] = []
        self.lock = asyncio.Lock()  # WHY: one transport; a typed line and the resend tick must not interleave on it
        self.stream = None  # {"command", "line", "sent", "hz", "next"}
        self.last_dpos = None
        self.target_rev = None
        self.feedback = None
        self.last_host = time.monotonic()
        self.lease_out = False
        self.started = time.monotonic()
        self.info: dict = {}

    # ------------------------------------------------------------------ the driver
    def command_of(self, dpos: tview.DPos):
        from driver_moteus import MoteusCommand

        if dpos.timeout is None:
            watchdog = None
        elif math.isinf(dpos.timeout):
            watchdog = tview.TNAN_WATCHDOG_S
        else:
            watchdog = dpos.timeout

        def limit(value):  # tview: a negative limit is "none"; MoteusCommand: None = the board's default (firmware_limits)
            return None if value is None or value < 0 else value * TAU

        return MoteusCommand(
            position_rad=None if dpos.position is None else dpos.position * TAU, velocity_rad_s=dpos.velocity * TAU,
            feedforward_torque_nm=dpos.feedforward, kp_scale=dpos.kp_scale, kd_scale=dpos.kd_scale,
            ilimit_scale=dpos.ilimit_scale, maximum_torque_nm=dpos.max_torque, watchdog_timeout_s=watchdog,
            velocity_limit_rad_s=limit(dpos.velocity_limit), accel_limit_rad_s2=limit(dpos.accel_limit),
            # WHY firmware_limits unless b1: tview's d pos obeys servopos bounds and the board's default limits
            firmware_limits=not dpos.ignore_bounds)

    def gen_command(self, stream: dict, now: float):
        gen = stream["gen"]
        position, velocity = tview.setpoint(gen, now - stream["t0"], stream["centre"])
        self.target_rev = position
        dpos = tview.DPos(position=position, velocity=velocity, max_torque=gen.max_torque)
        self.last_dpos = dpos
        return self.command_of(dpos)

    async def send(self, command):
        async with self.lock:
            self.feedback = await self.servo.cycle(command)

    async def stop_board(self):
        self.stream = None
        self.target_rev = None
        async with self.lock:
            await self.servo.stop()

    async def ready(self):
        info = {"backend": self.backend, "can_id": self.servo.can_id if hasattr(self.servo, "can_id") else None, "hz": self.hz,
                "lease_s": self.lease_s}
        conf = {}
        for key in READY_KEYS:
            try:
                conf[key] = finite(await self.servo.conf_get(key))
            except Exception:  # noqa: BLE001 - a key this board lacks is simply absent
                conf[key] = None
        info["conf"] = conf
        kv, ratio, current = conf.get("motor.Kv"), conf.get("motor_position.rotor_to_output_ratio"), conf.get("servo.max_current_A")
        info["max_output_torque_nm"] = (current * (TORQUE_FACTOR / kv) / ratio) if kv and ratio and current else None
        keys = []
        if self.backend == "firmware_twin":  # WHY twin only: a real board's conf enumerate takes ~33 s
            keys = [line.split(" ", 1)[0] for line in await self.servo.conf_enumerate()]
        info["keys"] = keys
        info["model_id"] = self.model_id or None
        info["image"] = os.path.basename(self.image) if self.image else ("driver default" if self.backend == "firmware_twin" else None)
        self.info = info
        return info

    # ------------------------------------------------------------------ one request
    async def handle(self, message: dict) -> None:
        self.last_host = time.monotonic()
        if self.lease_out:
            self.lease_out = False
        op = message.get("op")
        ident = message.get("id")
        if op == "beat":
            return
        if op == "exit":
            await self.stop_board()
            raise SystemExit(0)
        if op == "stop":
            await self.stop_board()
            self.write({"id": ident, "reply": ["OK"], "line": "d stop"})
            return
        if op not in ("line", "stream"):
            self.write({"id": ident, "reply": [f"ERR unknown op {op!r}"]})
            return
        text = str(message.get("line") or "")
        try:
            line = tview.parse(text)
            reply = await self.run(line, stream=op == "stream", hz=float(message.get("hz") or self.hz))
        except tview.Refused as refused:
            reply = refused.reply()
        except Exception as error:  # noqa: BLE001 - the board's refusal or the driver's: the console shows it as ERR
            reply = [f"ERR {getattr(error, 'reply', None) or error}"]
        self.write({"id": ident, "reply": reply, "line": text})

    async def run(self, line: tview.Line, *, stream: bool, hz: float) -> list[str]:
        if line.verb == "d pos":
            dpos = line.dpos
            command = self.command_of(dpos)
            notes = [f"# {note}" for note in dpos.notes]
            low, high = self.info.get("conf", {}).get("servopos.position_min"), self.info.get("conf", {}).get("servopos.position_max")
            if dpos.position is not None and not dpos.ignore_bounds and (
                    (low is not None and dpos.position < low) or (high is not None and dpos.position > high)):
                bound = low if low is not None and dpos.position < low else high
                notes.append(f"# position {fmt(dpos.position)} rev is outside servopos ({fmt(low)} .. {fmt(high)} rev): the board holds it at {fmt(bound)}")
            if stream:
                hz = max(1.0, min(200.0, hz))
                start = self.board_t if self.clock is not None else time.monotonic()
                self.stream = {"command": command, "line": line.text, "sent": 0, "hz": hz, "next": start + 1.0 / hz}
            else:
                self.stream = None  # WHY: a typed d line takes over from the GUI's stream, so the two never fight
            self.last_dpos = dpos
            self.target_rev = dpos.position
            await self.send(command)
            if self.stream is not None:
                self.stream["sent"] += 1
            return ["OK", *notes]
        if line.verb in ("d stop", "gen stop"):
            await self.stop_board()
            return ["OK"]
        if line.verb == "gen":
            gen = line.gen
            measured = self.feedback.position_rad / TAU if self.feedback is not None else 0.0
            centre = gen.centre if gen.centre is not None else measured
            start = self.board_t if self.clock is not None else time.monotonic()
            # WHY the console generates the signal: it is a stream like the dial's, so the resend (and its watchdog) stays here
            self.stream = {"gen": gen, "centre": centre, "t0": start, "line": line.text, "sent": 0, "hz": self.hz, "next": start}
            self.last_dpos = None
            await self.send(self.gen_command(self.stream, start))
            self.stream["sent"] += 1
            return ["OK", f"# {gen.wave} around {fmt(centre)} rev, streamed as d pos at {self.hz:g} Hz; gen stop (or d stop) ends it"]
        if line.verb == "conf get":
            async with self.lock:
                return [fmt(await self.servo.conf_get(line.key))]
        if line.verb == "conf set":
            if self.backend == "real":
                # WHY: on a real board a setting goes through the Configuration tab (its safety keys need a stopped board and a second confirm)
                return ["ERR conf set on a real board is the Configuration tab's (Edit): it checks safety keys and keeps a backup"]
            async with self.lock:
                await self.servo.conf_set(line.key, line.value)
                kept = await self.servo.conf_get(line.key)
            if line.key in self.info.get("conf", {}):
                self.info["conf"][line.key] = finite(kept)
            return ["OK", f"# the board keeps {line.key} = {fmt(kept)}"]
        if line.verb == "conf enumerate":
            async with self.lock:
                return list(await self.servo.conf_enumerate())
        if line.verb == "tel list":
            return list(tview.TEL_CHANNELS)
        if line.verb == "tel get":
            return self.servo_cmd() if line.channel == "servo_cmd" else self.servo_stats()
        return [f"ERR {line.verb} is not handled"]

    def board_status(self):
        board = getattr(self.servo, "board", None)  # the firmware twin's simulated board; a real board reports less
        return getattr(board, "status", None)

    def servo_stats(self) -> list[str]:
        fb, status = self.feedback, self.board_status()
        if fb is None:
            return ["ERR no reading yet"]
        lines = [f"servo_stats.mode {fb.mode}", f"servo_stats.fault {fb.fault}",
                 f"servo_stats.position {fmt(fb.position_rad / TAU)}", f"servo_stats.velocity {fmt(fb.velocity_rad_s / TAU)}",
                 f"servo_stats.torque_Nm {fmt(fb.torque_nm)}", f"servo_stats.voltage {fmt(fb.voltage_v)}",
                 f"servo_stats.filt_fet_temp_C {fmt(fb.temperature_c)}"]
        if status is not None:
            cpos = status.control_position
            lines += [f"servo_stats.control_position {fmt(math.nan if cpos is None else cpos)}",
                      f"servo_stats.timeout_s {fmt(status.timeout_s)}", f"servo_stats.pid_position.integral {fmt(status.integral)}"]
        return lines

    def servo_cmd(self) -> list[str]:
        dpos = self.last_dpos
        if dpos is None:
            return ["servo_cmd.mode 0"]
        return ["servo_cmd.mode 10", f"servo_cmd.position {fmt(math.nan if dpos.position is None else dpos.position)}",
                f"servo_cmd.velocity {fmt(dpos.velocity)}",
                f"servo_cmd.max_torque_Nm {fmt(math.nan if dpos.max_torque is None else dpos.max_torque)}",
                f"servo_cmd.timeout_s {fmt(math.nan if dpos.timeout is None else dpos.timeout)}"]

    # ------------------------------------------------------------------ the clock
    async def tick(self) -> None:
        now = time.monotonic()
        if now - self.last_host > self.lease_s and not self.lease_out:
            self.lease_out = True
            mode = self.feedback.mode if self.feedback is not None else 0
            if self.stream is not None or mode in CONTROL_MODES:
                await self.stop_board()
                self.write({"event": "lease", "message": f"no word from the host for {self.lease_s:g} s: stream off, d stop sent"})
        if self.clock is not None:
            self.clock.advance(1.0 / self.hz)
            self.board_t += 1.0 / self.hz
        else:
            self.board_t = now - self.started
        self.rt_window = [*self.rt_window[-(int(self.hz) - 1):], (now, self.board_t)]
        (wall0, board0), (wall1, board1) = self.rt_window[0], self.rt_window[-1]
        rt = (board1 - board0) / (wall1 - wall0) if wall1 > wall0 else 1.0
        stream = self.stream
        due = stream is not None and (self.board_t if self.clock is not None else now) >= stream["next"]
        if due:
            # WHY max: a late tick never bursts to catch up
            stream["next"] = max(stream["next"] + 1.0 / stream["hz"], self.board_t if self.clock is not None else now)
            command = self.gen_command(stream, self.board_t if self.clock is not None else now) if "gen" in stream else stream["command"]
            await self.send(command)
            stream["sent"] += 1
        else:
            async with self.lock:
                self.feedback = await self.servo.query()
        fb, status = self.feedback, self.board_status()
        self.write({"sample": {
            "t": round(self.board_t, 4), "rt": round(rt, 3), "pos": finite(fb.position_rad / TAU), "vel": finite(fb.velocity_rad_s / TAU),
            "tq": finite(fb.torque_nm), "mode": fb.mode, "fault": fb.fault, "v": finite(fb.voltage_v), "temp": finite(fb.temperature_c),
            "cpos": finite(status.control_position) if status is not None and status.control_position is not None else None,
            "cvel": finite(status.control_velocity) if status is not None and status.control_velocity is not None else None,
            "timeout": finite(status.timeout_s) if status is not None else None,
            "target": self.target_rev if fb.mode == 10 else None,
            "maxtq": finite(self.last_dpos.max_torque) if self.last_dpos is not None and self.last_dpos.max_torque is not None and fb.mode == 10 else None,
            "stream": {"line": stream["line"], "sent": stream["sent"]} if stream is not None else None}})


def build_servo(args):
    """``(servo, clock)``: the twin on a virtual clock this console steps (see ``Console``), or the real board on the wall."""

    from driver_moteus import MoteusConfig, Servo, VirtualClock

    can_id = int(args.entity.rstrip("/").rsplit("/", 1)[-1])
    if args.backend == "real":
        if not args.fdcanusb:
            raise SystemExit("--backend real needs --fdcanusb <adapter serial> (never moteus' autodetect: several adapters)")
        return Servo(MoteusConfig(fdcanusb=args.fdcanusb), can_id, backend="real"), None
    from robot_models.joint_model import RigidJointModel

    clock = VirtualClock()
    # WHY friction on the bench twin's joint (the mock's numbers, a geared joint): the default rigid joint has none, so after d stop it
    # coasted forever (measured 2026-12-10: 1946 deg a minute after a STOP) and every next d pos faulted 39 (outside servopos)
    model = RigidJointModel(damping_nm_s_rad=0.05, coulomb_nm=0.08)
    # WHY an image per board type (lane moteus-parts, 2026-12-10): a twin of a moteus c1 answers conf get with a c1's values. The
    # dump is driver_moteus' own for the board type the host passes (conf_table.image_for_model; lane fivebar-wire moved it there
    # from a copy in this repo): a c1's for mjbots-moteus-c1, the r4.11 default for any other. A plugin's console.images still wins.
    if not args.image:
        from driver_moteus.conf_table import image_for_model

        args.image = str(image_for_model(args.model_id or None))
    return Servo(None, can_id, backend="firmware_twin", clock=clock, model=model, image=args.image), clock


async def amain(args) -> int:
    def write(obj):
        sys.stdout.write(json.dumps(obj, allow_nan=False) + "\n")
        sys.stdout.flush()

    servo, clock = build_servo(args)
    console = Console(servo, args.backend, args.hz, args.lease_s, write, clock)
    console.model_id, console.image = args.model_id, args.image
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
    write({"ready": await console.ready()})
    done = asyncio.Event()

    async def inbox():
        try:
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                try:
                    message = json.loads(raw)
                except ValueError:
                    write({"event": "bad", "message": "a line from the host is not JSON"})
                    continue
                await console.handle(message if isinstance(message, dict) else {})
        except SystemExit:
            pass
        finally:
            done.set()

    async def clock():
        period = 1.0 / args.hz
        next_at = time.monotonic()
        while not done.is_set():
            next_at += period
            await asyncio.sleep(max(0.0, next_at - time.monotonic()))
            if time.monotonic() - next_at > period:
                next_at = time.monotonic()
            await console.tick()

    tasks = [asyncio.create_task(inbox()), asyncio.create_task(clock())]
    await done.wait()
    # WHY a stop on the way out: stdin closed means the host is gone (or asked to exit); the board must not keep a command
    await console.stop_board()
    for task in tasks:
        task.cancel()
    close = getattr(console.servo, "close", None)
    if callable(close):
        close()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--entity", required=True, help="the entity's path under its adapter: can/<CAN id>")
    parser.add_argument("--device", default="", help="the host's device id (unused by the twin)")
    parser.add_argument("--backend", choices=("firmware_twin", "real"), required=True)
    parser.add_argument("--fdcanusb", default="", help="real only: the adapter's serial")
    parser.add_argument("--model-id", default="", help="the board type the driver reported (robotparts id), e.g. mjbots-moteus-c1")
    parser.add_argument("--image", default="", help="firmware twin only: the board dump to start from (default: driver_moteus' dump of "
                        "the --model-id board type, conf_table.image_for_model)")
    parser.add_argument("--hz", type=float, default=50.0, help="resend and telemetry rate")
    parser.add_argument("--lease-s", type=float, default=1.0, help="stop the board after this long without a host line")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(amain(args))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
