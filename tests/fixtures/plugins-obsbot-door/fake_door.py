"""A FAKE OBSBOT door: driver_obsbot's own gateway and camera node, in one process, on the camera's FIRMWARE TWIN.

The real door is the arm mini PC's obsbot-net gateway (cell-3lf70284, ``192.168.1.67:47911``): a dora node (``obsbot_node``,
driver_obsbot ``dora_node.CameraService``) behind a gateway (``net.gateway.CameraGateway``) that speaks obsbot-net/1 (newline
JSON over TCP) to any LAN client. This fixture runs THOSE TWO classes, unchanged, with the dora hop replaced by a direct call:
commands the gateway validated go to ``CameraService.handle``, and what the node publishes (state 2 Hz, health 1 Hz, images,
replies, snapshots) goes back through the gateway's own ``on_json`` / ``on_image`` / ``on_snapshot``. So a client sees exactly
the wire the box speaks; only the camera is the twin (``NodeConfig(twin=True)``: the Tiny 4K's control table and slewing
gimbal over a test card). Nothing opens a device, nothing listens beyond loopback, and nothing is written outside ``--scratch``
(the node's moves log is off, its recorder tap goes there).

    uv run --quiet --project /home/bam/driver_obsbot --extra hardware python fake_door.py --port 0 --scratch DIR

It prints one line, ``{"door": "127.0.0.1:<port>"}``, once it listens, then serves until stdin closes or SIGTERM.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time
from pathlib import Path


def serve(port: int, scratch: Path, ready=print, stop: threading.Event | None = None) -> None:
    from driver_obsbot.dora_node import CameraService, NodeConfig
    from driver_obsbot.net.gateway import CameraGateway

    stop = stop or threading.Event()
    quiet = lambda _line: None  # noqa: E731 - the node and the gateway log every move; a test wants none of it
    # WHY 960x540: the twin renders each frame in Python (0.77 s at 1920x1080, 0.027 s at 960x540, measured 2026-12-10)
    service = CameraService(NodeConfig(twin=True, width=960, height=540, rate_hz=10.0, moves_log=None, tap_dir=scratch / "tap"),
                            log=quiet)
    gateway = CameraGateway(("tcp", ("127.0.0.1", port)), log=quiet)
    gateway.listen()
    service.start()
    deadline = time.monotonic() + 20.0
    while service._latest is None and time.monotonic() < deadline:  # WHY: ready once the box would say "streaming", as a running box does
        time.sleep(0.05)
    ready(json.dumps({"door": f"127.0.0.1:{gateway.server.getsockname()[1]}"}))
    sys.stdout.flush()

    def deliver(outputs) -> None:
        for kind, payload, meta in outputs:
            if kind in ("state", "health", "reply"):
                gateway.on_json(kind, payload)
            elif kind == "image":
                gateway.on_image(dict(meta), payload)
            elif kind == "snapshot":
                gateway.on_snapshot(dict(meta), payload)

    next_tick = 0.0
    try:
        while not stop.is_set():
            for command in gateway._take_inbox():  # the gateway's own queue: validated commands, local snapshots kept
                deliver(service.handle(command))
            deliver(service.drain())
            now = time.monotonic()
            if now >= next_tick:  # the dataflow's 100 ms tick (dora/dataflow.yml)
                next_tick = now + 0.1
                deliver(service.tick())
            stop.wait(0.01)
    finally:
        gateway.close()
        service.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=0, help="loopback port (0: any free one)")
    parser.add_argument("--scratch", type=Path, required=True, help="where the node's recorder tap may write")
    args = parser.parse_args(argv)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    def watch_stdin() -> None:  # WHY: a test that dies takes its door with it (stdin EOF)
        for _ in sys.stdin:
            pass
        stop.set()

    threading.Thread(target=watch_stdin, daemon=True).start()
    serve(args.port, args.scratch, stop=stop)
    return 0


if __name__ == "__main__":
    sys.exit(main())
