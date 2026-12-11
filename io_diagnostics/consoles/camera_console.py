"""The loop every camera Command-tab console shares (docs/command-v1.md): JSON lines in, replies, samples and pictures out.

A camera console (``obsbot_console.py``, ``realsense_console.py``) runs in its DRIVER's env, never imported by the host, and
speaks the moteus console's protocol (``moteus_console.py``) with one addition, pictures:

    in:  {"op": "line", "id": 3, "line": "goto --pan 10"}   {"op": "stop", "id": 4}   {"op": "beat"}   {"op": "exit"}
    out: {"ready": {...}}   {"id": 3, "reply": [...]}   {"sample": {...}}   {"event": ..., "message": ...}
         {"frame": {"name": "image", "jpeg_b64": "...", "width": 960, ...}}   the latest picture of one stream

WHY threads, not asyncio like moteus: a camera's calls block (a V4L2 read, a RealSense capture), and nothing here is resent
at 50 Hz. One reader thread queues the host's lines; the main loop handles them between ticks, so a reply and the stream's
pictures never interleave on the device. WHY pictures only while the host beats: a session nobody watches must not keep
a camera busy (the host beats only while the page polls, docs/peps/0011); the process idles until the next line, then exits
when the host closes stdin.
"""

from __future__ import annotations

import base64
import json
import queue
import sys
import threading
import time
from collections.abc import Callable


def finite(value):
    """A number for JSON (the page's JSON.parse takes no NaN): NaN / inf / None -> None."""

    if value is None:
        return None
    value = float(value)
    return value if value == value and value not in (float("inf"), float("-inf")) else None


class Loop:
    """The shared loop. A device console subclasses it: ``ready()``, ``run(text) -> reply lines``, ``stop()``, ``tick(now)``
    (samples and pictures; called at ``hz``), ``lease_lost()`` and ``close()``."""

    hz = 10.0
    frame_hz = 5.0

    def __init__(self, lease_s: float = 1.0, write: Callable[[dict], None] | None = None):
        self.lease_s = lease_s
        self.write = write or self._stdout
        self.inbox: queue.Queue = queue.Queue()
        self.last_host = time.monotonic()
        self.lease_out = False
        self.next_frame = 0.0

    @staticmethod
    def _stdout(message: dict) -> None:
        sys.stdout.write(json.dumps(message, allow_nan=False) + "\n")
        sys.stdout.flush()

    def picture(self, name: str, jpeg: bytes, **meta) -> None:
        self.write({"frame": {"name": name, "jpeg_b64": base64.b64encode(jpeg).decode("ascii"), **meta}})

    def note(self, message: str, event: str = "note") -> None:
        self.write({"event": event, "message": message})

    @property
    def watched(self) -> bool:
        """The host beat within the lease: someone is looking, so pictures are worth taking."""

        return not self.lease_out

    # ---- to override
    def ready(self) -> dict:
        return {}

    def run(self, text: str) -> list[str]:
        raise NotImplementedError

    def stop(self) -> list[str]:
        return ["OK"]

    def tick(self, now: float) -> None:
        pass

    def lease_lost(self) -> None:
        pass

    def close(self) -> None:
        pass

    # ---- the loop
    def handle(self, message: dict) -> bool:
        """One host line. False = exit."""

        self.last_host = time.monotonic()
        self.lease_out = False
        op, ident = message.get("op"), message.get("id")
        if op == "beat":
            return True
        if op == "exit":
            return False
        if op == "stop":
            self.write({"id": ident, "reply": self.stop(), "line": "stop"})
            return True
        if op != "line":
            self.write({"id": ident, "reply": [f"ERR {op!r} is not an op of this console (it streams no line)"]})
            return True
        text = str(message.get("line") or "")
        try:
            reply = self.run(text)
        except Exception as error:  # noqa: BLE001 - the device's refusal or the driver's: the console shows it as ERR
            refused = getattr(error, "reply", None)
            reply = refused() if callable(refused) else [f"ERR {type(error).__name__}: {error}"]
        self.write({"id": ident, "reply": reply, "line": text})
        return True

    def serve(self, stdin=None) -> int:
        stdin = stdin or sys.stdin

        def read() -> None:
            for raw in stdin:
                try:
                    message = json.loads(raw)
                except ValueError:
                    self.note("a line from the host is not JSON", "bad")
                    continue
                self.inbox.put(message if isinstance(message, dict) else {})
            self.inbox.put(None)  # stdin closed: the host is gone

        threading.Thread(target=read, name="console-stdin", daemon=True).start()
        self.write({"ready": self.ready()})
        period = 1.0 / self.hz
        next_at = time.monotonic()
        try:
            while True:
                next_at += period
                while True:
                    left = next_at - time.monotonic()
                    try:
                        message = self.inbox.get(timeout=max(0.0, left)) if left > 0 else self.inbox.get_nowait()
                    except queue.Empty:
                        break
                    if message is None or not self.handle(message):
                        return 0
                now = time.monotonic()
                if now - next_at > period:
                    next_at = now
                if now - self.last_host > self.lease_s and not self.lease_out:
                    self.lease_out = True
                    self.lease_lost()
                self.tick(now)
        finally:
            try:
                self.stop()
            finally:
                self.close()


__all__ = ["Loop", "finite"]
