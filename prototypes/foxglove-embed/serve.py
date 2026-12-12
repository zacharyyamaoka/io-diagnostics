#!/usr/bin/env python3
"""RobotDx v1 Foxglove embed demo: the plugged-in devices on the left, an EMBEDDED Foxglove viewer on the right,
connected to the selected device's own data-recorder WebSocket with that device type's layout.

    python3 /home/bam/bam_ws/src/core/io-monitor/prototypes/foxglove-embed/serve.py

Zach, 2026-12-12: "instead of having our own streaming thing... I think we should just build this on the foxglove
websocket that datarecorder will always be doing. so like v1 is foxglove embed ... to replace what we have on each of
those pages. (do this just in like a demo site to prove it out)". Decision: docs/peps/0027 (the embed).

What it serves (stdlib only, like the host, PEP 0015):

    /                         the page (index.html + app.js)
    /api/v1/*                 RobotDx's own API, proxied (GET): the device list is RobotDx's tree, never rebuilt here
    /demo/devices             the device rows of RobotDx's tree with their deployment's advertised Foxglove WebSocket
                              (the row's `foxglove` answer, io_diagnostics/component_viewers.py, like_keras A87)
    /demo/layout?path=ROW     that device type's Foxglove layout (layouts.py), from the channels its recorder advertises
    /demo/layouts/<name>.json?path=ROW   the same document alone (Lichtblick's ?layoutUrl=)
    /lichtblick/              Lichtblick's static build, self-hosted (the no-sign-in viewer; see the PEP)
    /vendor/foxglove-embed/   @foxglove/embed 0.114.0 (MIT), vendored: the official embed SDK

RobotDx: `--robotdx URL` reads a running host; without it this starts the host of THIS checkout on a free port and
stops it on exit. The WebSocket of each device is never a constant here: it is whatever the deployment advertises.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import layouts  # noqa: E402

LICHTBLICK_IMAGE = "ghcr.io/lichtblick-suite/lichtblick:latest"
LICHTBLICK_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "robotdx-foxglove-embed" / "lichtblick"
SUBPROTOCOL = "foxglove.sdk.v1"
QUIET_LAYOUT = {"configById": {"Markdown!loading": {"markdown": "Loading this device's layout..."}}, "globalVariables": {},
                "userNodes": {}, "playbackConfig": {"speed": 1.0}, "layout": "Markdown!loading"}
USB_ROW = re.compile(r"/usb-[0-9.-]+$")


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def advertised(ws_url: str, wait_s: float = 1.5) -> dict[str, str]:
    """{topic: schema name} a Foxglove WebSocket server advertises: a bare RFC 6455 client (handshake, text frames
    only), it subscribes to nothing, so the lazy recorder encodes nothing for it."""
    url = urllib.parse.urlparse(ws_url)
    sock = socket.create_connection((url.hostname, url.port), timeout=wait_s)
    key = base64.b64encode(os.urandom(16)).decode()
    sock.sendall((f"GET {url.path or '/'} HTTP/1.1\r\nHost: {url.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Protocol: {SUBPROTOCOL}\r\n\r\n").encode())
    buffer, channels, deadline = b"", {}, time.monotonic() + wait_s
    try:
        while b"\r\n\r\n" not in buffer:
            buffer += sock.recv(4096)
        buffer = buffer.split(b"\r\n\r\n", 1)[1]
        while time.monotonic() < deadline:
            while len(buffer) >= 2:
                size, at = buffer[1] & 0x7F, 2
                if size == 126:
                    size, at = struct.unpack_from(">H", buffer, 2)[0], 4
                elif size == 127:
                    size, at = struct.unpack_from(">Q", buffer, 2)[0], 10
                if len(buffer) < at + size:
                    break
                opcode, payload, buffer = buffer[0] & 0x0F, buffer[at:at + size], buffer[at + size:]
                if opcode == 1:
                    message = json.loads(payload)
                    if message.get("op") == "advertise":
                        channels.update({c["topic"]: c.get("schemaName", "") for c in message["channels"]})
            # WHY a short wait once channels came: the server advertises in a burst right after the handshake
            sock.settimeout(0.25 if channels else max(0.05, deadline - time.monotonic()))
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                if channels:
                    break
                continue
            if not chunk:
                break
            buffer += chunk
    finally:
        sock.close()
    return channels


def device_rows(tree) -> list[dict]:
    """The device rows of RobotDx's tree that a like_keras deployment serves (or could): the row's `foxglove` answer."""
    found: list[dict] = []

    def walk(node):
        if isinstance(node, list):
            for child in node:
                walk(child)
            return
        if not isinstance(node, dict):
            return
        fox = node.get("foxglove")
        # WHY the USB device row only: its children (/dev nodes, can0) answer with the same deployment
        if USB_ROW.search(node.get("path", "")) and isinstance(fox, dict) and (fox.get("ws") or fox.get("start_cmd")):
            found.append({"path": node["path"], "label": node.get("name") or node["path"], "level": node.get("level"),
                          "icon": node.get("icon"), "ws": fox.get("ws"), "deployment": fox.get("deployment"),
                          "absent": fox.get("absent"), "start_cmd": fox.get("start_cmd"),
                          "layout_file": fox.get("layout")})
        walk(node.get("children") or [])

    walk(tree)
    return found


def lichtblick_dir() -> Path | None:
    """Lichtblick's static build: extracted once from its Docker image (offline afterwards), else None."""
    if (LICHTBLICK_DIR / "index.html").is_file():
        return LICHTBLICK_DIR
    if shutil.which("docker") is None:
        return None
    LICHTBLICK_DIR.mkdir(parents=True, exist_ok=True)
    made = subprocess.run(["docker", "create", LICHTBLICK_IMAGE], capture_output=True, text=True)
    if made.returncode != 0:
        return None
    container = made.stdout.strip()
    try:
        subprocess.run(["docker", "cp", f"{container}:/src/.", str(LICHTBLICK_DIR)], check=False, capture_output=True)
    finally:
        subprocess.run(["docker", "rm", container], capture_output=True)
    return LICHTBLICK_DIR if (LICHTBLICK_DIR / "index.html").is_file() else None


class Demo(SimpleHTTPRequestHandler):
    robotdx = ""
    lichtblick: Path | None = None

    def log_message(self, *args) -> None:  # quiet: the page polls
        pass

    def _json(self, value, status: int = 200) -> None:
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _robotdx(self, path: str):
        with urllib.request.urlopen(self.robotdx + path, timeout=15) as response:
            return response.status, response.headers.get("Content-Type", "application/json"), response.read()

    def _layout(self, path: str) -> dict:
        _, _, body = self._robotdx("/api/v1/state")
        row = next((r for r in device_rows(json.loads(body)["tree"]) if r["path"] == path), None)
        if row is None or not row["ws"]:
            return {"error": f"{path}: no running deployment with a Foxglove recorder"}
        channels = advertised(row["ws"])
        kind, document = layouts.layout(channels, row["label"])
        return {"kind": kind, "ws": row["ws"], "channels": channels, "layout": document}

    def translate_path(self, path: str) -> str:
        clean = urllib.parse.urlparse(path).path
        if clean.startswith("/lichtblick/") and self.lichtblick is not None:
            rel = clean[len("/lichtblick/"):] or "index.html"
            return str(self.lichtblick / rel)
        return str(HERE / clean.lstrip("/"))

    def do_GET(self) -> None:  # noqa: N802
        url = urllib.parse.urlparse(self.path)
        if url.path in ("/lichtblick/", "/lichtblick/index.html") and self.lichtblick is not None:
            # WHY: Lichtblick's own default layout has an Image panel that subscribes to the first picture it finds, a
            # camera's RAW frame (6 MB at 1080p, 30 a second), before ?layoutUrl= replaces it; that crashed the tab.
            # Its Docker entrypoint fills this placeholder from a mounted file; this serves a quiet one instead.
            page = (self.lichtblick / "index.html").read_text().replace(
                "/*LICHTBLICK_SUITE_DEFAULT_LAYOUT_PLACEHOLDER*/", json.dumps(QUIET_LAYOUT))
            body = page.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            if url.path.startswith("/api/v1/"):
                status, kind, body = self._robotdx(self.path)
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if url.path == "/demo/devices":
                _, _, body = self._robotdx("/api/v1/state")
                self._json({"robotdx": self.robotdx, "devices": device_rows(json.loads(body)["tree"]),
                            "lichtblick": self.lichtblick is not None})
                return
            if url.path.startswith("/demo/layouts/"):  # the bare document, for Lichtblick's ?layoutUrl= (named by file)
                path = urllib.parse.parse_qs(url.query).get("path", [""])[0]
                found = self._layout(path)
                self._json(found["layout"] if "layout" in found else found, 200 if "layout" in found else 404)
                return
            if url.path == "/demo/layout":
                found = self._layout(urllib.parse.parse_qs(url.query).get("path", [""])[0])
                self._json(found, 200 if "layout" in found else 404)
                return
        except (OSError, ValueError, urllib.error.URLError) as error:
            self._json({"error": f"{type(error).__name__}: {error}"}, 502)
            return
        super().do_GET()


def start_robotdx() -> tuple[subprocess.Popen, str]:
    port = free_port()
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    process = subprocess.Popen([sys.executable, str(ROOT / "io_diagnostics" / "cli.py"), "serve", "--port", str(port)],
                               cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/api/v1/health", timeout=2) as response:
                if json.load(response).get("ok"):
                    return process, base
        except OSError:
            time.sleep(0.3)
    os.killpg(process.pid, signal.SIGTERM)
    raise SystemExit("RobotDx did not answer /api/v1/health in 60 s")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=8830, help="this page's port (0: a free one)")
    parser.add_argument("--robotdx", default="", help="a running RobotDx host (default: start this checkout's)")
    arguments = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", arguments.port or free_port()), Demo)  # WHY first: a taken port ends here
    host = None
    if arguments.robotdx:
        Demo.robotdx = arguments.robotdx.rstrip("/")
    else:
        host, Demo.robotdx = start_robotdx()
    Demo.lichtblick = lichtblick_dir()
    print(json.dumps({"url": f"http://127.0.0.1:{server.server_port}/", "robotdx": Demo.robotdx,
                      "lichtblick": str(Demo.lichtblick) if Demo.lichtblick else None}), flush=True)
    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if host is not None:
            os.killpg(host.pid, signal.SIGTERM)
            try:
                host.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(host.pid, signal.SIGKILL)


if __name__ == "__main__":
    main()
