"""The Command tab's host side (docs/command-v1.md): a console session per entity, its process, and the stop that ends it.

A plugin that declares a ``[console]`` (``plugins.ConsoleSpec``) gets a Command tab on each entity its ``entities`` globs
match. What the host guarantees, whatever the page does:

- a **session** (``open`` -> token) starts only with the page's confirm (page-only, like an act) and lives only while the
  page polls (its heartbeat): ``grace_s`` (1 s) of silence ends it, and ending it always sends the console ``stop``
  (the GUI's stream off, then ``d stop``), logged as ``CommandStopped``;
- a line is parsed here first (``consoles.tview``): an unknown, malformed or out-of-range line never reaches the process,
  and is answered with its ``ERR`` line and a refusal code;
- the **resend** of a streamed command is the console process's (docs/peps/0011), and the process stops the board itself
  when this host goes quiet (it is beaten every ``beat_s``) or dies (its stdin closes);
- STOP is never refused for want of a session: a page that lost its token can still stop the board;
- a real backend starts only when the plugin's gates allow it (nobody else holds the port or the rack bus lock); the
  firmware twin opens nothing;
- every session start and end, every sent line (a stream once, not each resend) and every refusal is an Activity event.

The process outlives its session by ``idle_s`` (stopped), so a person flipping tabs finds the twin where they left it.
"""

from __future__ import annotations

import base64
import importlib
import json
import os
import secrets
import signal
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from contract.record import Event
from io_diagnostics.plugins import usb_ids
from io_diagnostics.consoles import tview  # noqa: F401  (moteus' syntax; every console names its own, plugins.CONSOLE_SYNTAXES)

COMMAND_SOURCE = "io_diagnostics.command"
GRACE_S = 1.0  # WHY 1 s: ten missed 10 Hz polls; a person who closed the tab sees the board stop within about a second
BEAT_S = 0.2  # the host's lease on the console process; it stops the board after its own --lease-s (1 s) of silence
IDLE_S = 60.0
READY_S = 90.0  # WHY this long: a first ``uv run`` of the driver's project may sync its environment
REPLY_S = 10.0
SAMPLES = 1500  # 30 s at 50 Hz
POLL_MAX = 400
MAX_EVENTS = 500
GATES = ("port_free", "bus_lock_free")


@dataclass
class Session:
    token: str
    path: str
    board: str
    beat: float  # time.monotonic()
    streaming: str = ""  # the stream's line while one runs (logged once per new stream, never per resend)


class ConsoleProcess:
    """One console process (``consoles/moteus_console.py`` for moteus) and what it said: ready, replies, samples, events."""

    def __init__(self, argv: list[str], env: dict[str, str], cwd: Path):
        self.argv = argv
        self.process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                        bufsize=1, cwd=str(cwd), env=env, start_new_session=True)
        self.ready: dict | None = None
        self.ready_event = threading.Event()
        self.samples: deque = deque(maxlen=SAMPLES)
        self.seq = 0
        self.replies: dict[int, dict] = {}
        self.cond = threading.Condition()
        self.write_lock = threading.Lock()
        self.next_id = 0
        self.idle_since: float | None = time.monotonic()
        self.stderr: deque = deque(maxlen=20)
        self.last_beat = 0.0
        # the latest picture per stream name (a camera console's ``{"frame": ...}`` lines): {name: {"seq", "meta", "jpeg"}}. WHY only
        # the latest: the page asks for a picture when the poll says a newer one exists; an old frame is never worth a byte
        self.frames: dict[str, dict] = {}
        self.frame_seq = 0
        threading.Thread(target=self._read, name="command-console", daemon=True).start()
        threading.Thread(target=self._read_err, name="command-console-err", daemon=True).start()

    def _read(self) -> None:
        for raw in self.process.stdout:
            try:
                message = json.loads(raw)
            except ValueError:
                self.stderr.append(raw.rstrip()[:300])
                continue
            if not isinstance(message, dict):
                continue
            with self.cond:
                if "sample" in message:
                    self.seq += 1
                    self.samples.append({"seq": self.seq, **message["sample"]})
                elif "ready" in message:
                    self.ready = message["ready"]
                    self.ready_event.set()
                elif "id" in message:
                    self.replies[message["id"]] = message
                elif isinstance(message.get("frame"), dict):
                    self._frame(message["frame"])
                elif "event" in message:  # what the process said on its own (its lease ran out): in the samples' order
                    self.seq += 1
                    self.samples.append({"seq": self.seq, "note": str(message.get("message") or message["event"])})
                self.cond.notify_all()
        self.ready_event.set()  # WHY: a process that died before ready must not keep open() waiting
        with self.cond:
            self.cond.notify_all()

    def _frame(self, frame: dict) -> None:
        """One picture from the console (call with ``cond`` held): ``{"name", "jpeg_b64", ...meta}``."""

        name = str(frame.get("name") or "image")[:40]
        try:
            jpeg = base64.b64decode(str(frame.get("jpeg_b64") or ""), validate=True)
        except ValueError:
            return
        if not jpeg:
            return
        self.frame_seq += 1
        meta = {key: value for key, value in frame.items() if key not in ("jpeg_b64", "name") and isinstance(value, (int, float, str, bool, type(None), list))}
        self.frames[name] = {"seq": self.frame_seq, "meta": meta, "jpeg": jpeg}

    def frames_meta(self) -> dict[str, dict]:
        with self.cond:
            return {name: {"seq": frame["seq"], **frame["meta"]} for name, frame in self.frames.items()}

    def frame(self, name: str) -> tuple[int, bytes] | None:
        with self.cond:
            found = self.frames.get(name)
            return (found["seq"], found["jpeg"]) if found else None

    def _read_err(self) -> None:
        for raw in self.process.stderr:
            self.stderr.append(raw.rstrip()[:300])

    def alive(self) -> bool:
        return self.process.poll() is None

    def send(self, message: dict) -> bool:
        if not self.alive():
            return False
        try:
            with self.write_lock:
                self.process.stdin.write(json.dumps(message) + "\n")
                self.process.stdin.flush()
            return True
        except (BrokenPipeError, OSError, ValueError):
            return False

    def request(self, op: str, timeout_s: float = REPLY_S, **fields) -> dict | None:
        with self.cond:
            self.next_id += 1
            ident = self.next_id
        if not self.send({"op": op, "id": ident, **fields}):
            return None
        deadline = time.monotonic() + timeout_s
        with self.cond:
            while ident not in self.replies:
                left = deadline - time.monotonic()
                if left <= 0 or not self.alive():
                    return None
                self.cond.wait(left)
            return self.replies.pop(ident)

    def since(self, seq: int) -> list[dict]:
        with self.cond:
            return [sample for sample in self.samples if sample["seq"] > seq][-POLL_MAX:]

    def why_dead(self) -> str:
        tail = " | ".join(list(self.stderr)[-3:])
        return f"the console process exited ({self.process.poll()})" + (f": {tail}" if tail else "")

    def kill(self) -> None:
        if self.alive():
            self.send({"op": "exit"})
            try:
                self.process.wait(2.0)
            except subprocess.TimeoutExpired:
                pass
        if self.alive():
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                self.process.wait(2.0)
            except subprocess.TimeoutExpired:
                pass


def model_id_of(entity) -> str:
    """The robotparts id the driver reported for this entity (``identity.model_id``), or ""."""

    identity = getattr(entity, "identity", None) or {}
    return str(identity.get("model_id") or "") if hasattr(identity, "get") else ""


def serial_of(entity) -> str:
    """The serial the driver reported for this entity (``identity.serial_number``; a RealSense's own, not its USB one), or ""."""

    identity = getattr(entity, "identity", None) or {}
    return str(identity.get("serial_number") or "") if hasattr(identity, "get") else ""


class CommandConsoles:
    """Command sessions and console processes, one per entity path, and their Activity events. One per ``Host``."""

    def __init__(self, host, grace_s: float = GRACE_S, beat_s: float = BEAT_S, idle_s: float = IDLE_S):
        self.host, self.grace_s, self.beat_s, self.idle_s = host, grace_s, beat_s, idle_s
        self.sessions: dict[str, Session] = {}
        self.consoles: dict[str, ConsoleProcess] = {}
        self.events: list[Event] = []
        self._seq = 0
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._sweeper: threading.Thread | None = None

    # --- events --------------------------------------------------------------------------------------------------------
    def _log(self, code: str, severity: str, message: str, path: str, **args) -> None:
        with self._lock:
            self._seq += 1
            self.events.append(Event(code, self.host.clock.now(), severity, message, path=path,
                                     args={"by": "page", **args}, seq=self._seq, source=COMMAND_SOURCE))
            del self.events[:-MAX_EVENTS]
        self.host.notify("command")

    # --- which entity has a console ------------------------------------------------------------------------------------
    def target(self, path: str):
        """``(job, rel, console spec)`` for an entity whose plugin declares a console that accepts it, else None."""

        found = self.host._watch_target(path)
        if found is None:
            return None
        job, rel = found
        spec = job.spec.console
        # WHY rel may be "" (the device row): a camera is its own entity, declared as entities = ["."] (plugins.ConsoleSpec.accepts)
        if spec is None or not spec.accepts(rel):
            return None
        return job, rel, spec

    def status_for(self, path: str, job, rel: str) -> dict:
        """The node's ``command`` (the entity page draws a Command tab when ``supported``)."""

        spec = job.spec.console if job is not None else None
        if spec is None or not spec.accepts(rel):
            return {"supported": False}
        with self._lock:
            session = self.sessions.get(path)
        return {"supported": True, "backend": spec.backend, "panel": spec.panel, "verbs": spec.verbs, "active": session is not None,
                "grace_s": self.grace_s}

    # --- the session ---------------------------------------------------------------------------------------------------
    def open(self, path: str, confirm: bool) -> dict:
        target = self.target(path)
        if target is None:
            return {"ok": False, "refused": "NoConsole", "message": f"no plugin declares a console for {path!r}"}
        job, rel, spec = target
        if confirm is not True:
            return {"ok": False, "refused": "ConfirmRequired", "message": "commanding a board needs the person's confirm naming it"}
        entity = job.cache.entities.get(rel)
        board = self.host._display_name(path, entity)
        if spec.backend == "real":
            gate = self.host._gate_for(job, list(GATES))
            if gate is not None:
                return {"ok": False, "refused": "Gated", "message": f"{board}: {gate['reason']}"}
        console = self._console(path, job, rel, spec)
        if not console.ready_event.wait(READY_S) or console.ready is None:
            why = console.why_dead() if not console.alive() else f"the console did not answer within {READY_S:g} s"
            with self._lock:
                if self.consoles.get(path) is console:
                    del self.consoles[path]
            console.kill()
            self._log("CommandRefused", "warn", f"{board}: the console did not start: {why}", path)
            return {"ok": False, "refused": "ConsoleFailed", "message": why}
        with self._lock:
            old = self.sessions.get(path)
            session = Session(secrets.token_urlsafe(18), path, board, time.monotonic())
            self.sessions[path] = session
            console.idle_since = None
        self._start_sweeper()
        as_model = (console.ready or {}).get("model_id") if spec.backend == "firmware_twin" else ""
        self._log("CommandSessionStarted", "info", f"{board}: Command console opened ({spec.backend.replace('_', ' ')}"
                  + (f" as {as_model}" if as_model else "") + ")", path,
                  session=session.token[:6], backend=spec.backend, replaced=bool(old))
        return {"ok": True, "token": session.token, "grace_s": self.grace_s, "board": board, "path": path,
                "backend": spec.backend, "info": console.ready}

    def _console(self, path: str, job, rel: str, spec) -> ConsoleProcess:
        with self._lock:
            console = self.consoles.get(path)
            if console is not None and console.alive():
                return console
            device = dict(job.device)
            argv = [*spec.command, "--entity", rel, "--device", str(device.get("id", "")), "--backend", spec.backend]
            if spec.serial_from == "identity":
                # WHY on a twin too: the twin then carries this row's serial, so two twins on one host are two cameras, as on the rig
                # (plugins.CONSOLE_SERIAL_FROM). An empty one says the driver has not paired this row yet; the console decides
                serial = serial_of(job.cache.entities.get(rel))
                if serial or spec.backend == "real":
                    argv += [spec.serial_flag, serial]
            elif spec.backend == "real":
                argv += [spec.serial_flag, str(device.get("serial") or "")]
            # WHY the board type goes to the console (lane moteus-parts, 2026-12-10): a twin of a moteus c1 must answer with a c1's
            # config (current sense, voltage, its GIM4305's poles and Kv), not the r4.11 dump the driver ships as its default
            model_id = model_id_of(job.cache.entities.get(rel))
            if model_id:
                argv += ["--model-id", model_id]
                if spec.backend == "firmware_twin" and spec.image_for(model_id):
                    argv += ["--image", spec.image_for(model_id)]
            env = dict(os.environ)
            env.pop("VIRTUAL_ENV", None)  # WHY: a uv-run host would otherwise leak its venv into the driver's own uv run
            env.update(job.spec.env)
            # WHY in the environment, not argv: a camera console names its model by the USB id (a RealSense's pid is its model),
            # and an extra flag would break a console that does not know it (moteus')
            vid, pid = usb_ids(device)
            if vid:
                env["IO_DIAGNOSTICS_USB_ID"] = f"{vid}:{pid}"
            console = ConsoleProcess(argv, env, job.spec.cwd)
            self.consoles[path] = console
            return console

    def _session(self, path: str, token: str):
        with self._lock:
            session = self.sessions.get(path)
            if session is None or not secrets.compare_digest(session.token, str(token or "")):
                return None, {"ok": False, "refused": "NoCommandSession",
                              "message": "no Command session for this entity (it ended: the page went quiet, or another page took over)"}
            session.beat = time.monotonic()
            return session, None

    def _syntax(self, path: str):
        """The console's line language (``io_diagnostics.consoles.<syntax>``): ``parse``, ``Refused``, ``STREAM_VERBS``,
        ``SIGNAL_VERBS`` (lines the console itself turns into a stream, like moteus' ``gen``) and ``SIGNAL_NOTE``."""

        target = self.target(path)
        return importlib.import_module(f"io_diagnostics.consoles.{target[2].syntax if target else 'tview'}")

    def line(self, path: str, token: str, text: str, stream: bool = False, hz: float = 50.0) -> dict:
        session, refused = self._session(path, token)
        if refused:
            return refused
        syntax = self._syntax(path)
        try:
            parsed = syntax.parse(text)
        except syntax.Refused as error:
            self._log("CommandRefused", "info", f"{session.board}: refused {text!r}: {error.message}", path, refused=error.code)
            return {"ok": False, "refused": error.code, "message": error.message, "reply": error.reply(), "line": str(text)}
        streamed = tuple(getattr(syntax, "STREAM_VERBS", ()))
        if stream and parsed.verb not in streamed:
            why = f"only {' / '.join(streamed)} is streamed" if streamed else "this console streams no line"
            return {"ok": False, "refused": "BadArgument", "message": why, "reply": [f"ERR {why}"]}
        console = self.consoles.get(path)
        if console is None or not console.alive():
            return self._dead(path, session, console)
        answer = console.request("stream" if stream else "line", line=parsed.text, hz=float(hz))
        if answer is None:
            return self._dead(path, session, console)
        reply = [str(item) for item in answer.get("reply") or []]
        if stream:
            if not session.streaming:
                self._log("CommandSent", "info", f"{session.board}: streaming {parsed.text} at {float(hz):g} Hz (resent by the console)", path,
                          line=parsed.text, stream=True)
            session.streaming = parsed.text
        elif parsed.verb in getattr(syntax, "SIGNAL_VERBS", ()):
            session.streaming = parsed.text
            self._log("CommandSent", "info", f"{session.board}: {parsed.text} ({getattr(syntax, 'SIGNAL_NOTE', 'a signal the console streams')})", path,
                      line=parsed.text, stream=True)
        else:
            session.streaming = ""
            self._log("CommandSent", "info", f"{session.board}: {parsed.text} -> {' / '.join(reply[:2])}", path, line=parsed.text)
        return {"ok": not any(item.startswith("ERR") for item in reply), "reply": reply, "line": parsed.text}

    def stop(self, path: str, token: str = "", why: str = "STOP") -> dict:
        """Stream off, then ``d stop``. WHY no token needed: a stop is never refused for want of a session."""

        with self._lock:
            console = self.consoles.get(path)
            session = self.sessions.get(path)
        if console is None or not console.alive():
            return {"ok": False, "refused": "NoConsole", "message": "no console runs for this entity: nothing to stop"}
        if session is not None:
            session.streaming = ""
            if token and secrets.compare_digest(session.token, str(token)):
                session.beat = time.monotonic()
        answer = console.request("stop", why=str(why)[:80])
        board = session.board if session else path
        self._log("CommandStopped", "info", f"{board}: d stop ({str(why)[:80] or 'STOP'})", path)
        return {"ok": answer is not None, "reply": (answer or {}).get("reply") or ["ERR the console did not answer"], "line": "d stop"}

    def poll(self, path: str, token: str, since: int = 0) -> dict:
        session, refused = self._session(path, token)
        if refused:
            return refused
        console = self.consoles.get(path)
        if console is None or not console.alive():
            return self._dead(path, session, console)
        answer = {"ok": True, "seq": console.seq, "samples": console.since(int(since or 0)), "grace_s": self.grace_s}
        frames = console.frames_meta()
        if frames:  # WHY only when there are: moteus' poll answer stays exactly as it was
            answer["frames"] = frames
        return answer

    def frame(self, path: str, token: str, name: str) -> tuple[int, bytes] | dict:
        """The latest picture ``name`` of this session's console, ``(seq, jpeg)``, or a refusal. WHY not a heartbeat: only the
        poll keeps a session alive; a page that stopped polling but still loads an image must still let the board stop."""

        with self._lock:
            session = self.sessions.get(path)
            console = self.consoles.get(path)
        if session is None or not secrets.compare_digest(session.token, str(token or "")):
            return {"ok": False, "refused": "NoCommandSession", "message": "no Command session for this entity"}
        found = console.frame(str(name)) if console is not None else None
        if found is None:
            return {"ok": False, "refused": "NoFrame", "message": f"the console has no picture named {name!r} yet"}
        return found

    def close(self, path: str, token: str) -> dict:
        session, refused = self._session(path, token)
        if refused:
            return refused
        self._end(path, session, "the page closed the console")
        return {"ok": True}

    def _end(self, path: str, session: Session, why: str) -> None:
        with self._lock:
            if self.sessions.get(path) is session:
                del self.sessions[path]
            console = self.consoles.get(path)
        if console is not None and console.alive():
            console.request("stop", timeout_s=2.0, why=why)
            console.idle_since = time.monotonic()
        self._log("CommandSessionEnded", "info", f"{session.board}: Command console closed ({why}); stream off, d stop sent", path,
                  session=session.token[:6])

    def _dead(self, path: str, session: Session, console: ConsoleProcess | None) -> dict:
        why = console.why_dead() if console is not None else "no console process"
        with self._lock:
            if self.sessions.get(path) is session:
                del self.sessions[path]
            if self.consoles.get(path) is console:
                del self.consoles[path]
        self._log("CommandSessionEnded", "warn", f"{session.board}: Command console ended: {why}", path)
        return {"ok": False, "refused": "ConsoleExited", "message": why}

    # --- the lease -----------------------------------------------------------------------------------------------------
    def _start_sweeper(self) -> None:
        with self._lock:
            if self._sweeper is None or not self._sweeper.is_alive():
                self._sweeper = threading.Thread(target=self._sweep_loop, name="command-sweep", daemon=True)
                self._sweeper.start()

    def _sweep_loop(self) -> None:
        while not self._stop.wait(0.1):
            try:
                self.sweep()
            except Exception:  # noqa: BLE001 - the sweeper must outlive any one bad console
                pass

    def sweep(self) -> None:
        """Sessions whose page went quiet end with a stop; live consoles get their lease beat; idle ones exit."""

        now = time.monotonic()
        with self._lock:
            sessions = list(self.sessions.items())
            consoles = list(self.consoles.items())
        for path, session in sessions:
            if now - session.beat > self.grace_s:
                # WHY: the page's heartbeat is its poll; silence means the tab closed, hid or lost the host (docs/peps/0011)
                self._end(path, session, f"no heartbeat from the page for {self.grace_s:g} s")
        for path, console in consoles:
            if not console.alive():
                with self._lock:
                    if self.consoles.get(path) is console:
                        del self.consoles[path]
                continue
            with self._lock:
                active = path in self.sessions
            if active and now - console.last_beat >= self.beat_s:
                console.last_beat = now
                console.send({"op": "beat"})
            elif not active and console.idle_since is not None and now - console.idle_since > self.idle_s:
                with self._lock:
                    if self.consoles.get(path) is console:
                        del self.consoles[path]
                console.kill()

    def shutdown(self) -> None:
        self._stop.set()
        with self._lock:
            consoles = list(self.consoles.values())
            self.consoles.clear()
            self.sessions.clear()
        for console in consoles:
            console.kill()
