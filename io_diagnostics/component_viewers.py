"""Open in Rerun / Open in Foxglove for a component's row: THAT component's view, streamed by its own deployment's data recorder.

A plugged device runs as one like_keras deployment (``lk start <device key>``, served at ``$XDG_RUNTIME_DIR/like_keras/<name>.sock``);
started with ``--stream --rerun`` (like_keras A94; A87's ``--record rerun,foxglove`` is its deprecated alias) it carries a DataRecorder whose backends draw robot_component_viz's standard view of every
component (tabs Overview, State, Config, Logs, Dx). The running deployment says where they stream in its datasheet (like_keras A87):

    sheet["recorder"] = {"backends": [{"kind": "rerun", "web": ..., "grpc": ..., "tabs": ["self (CAN bus)", "can1 (servo)"]},
                                      {"kind": "foxglove", "ws": ..., "app": ..., "layouts": {"can1": "<file>.json"}, "lazy": true}]}

RobotDx reads that sheet over the attach socket (HELLO + DESCRIBE, nothing else: no SUB, no lease) and answers each row with the
same ``rerun`` / ``foxglove`` fields the recorder's discovery doc gives the other rows (rerun_links.py, docs/api-v1.md), plus which
component's tab (``tab``) and which Foxglove layout file (``layout``) are that row's. When the device's deployment runs without a
recorder, or does not run, the answer is ``absent`` with the exact one-line command that starts it with one (``start_cmd``).

Measured limits (2026-12-11, rerun-sdk 0.45 web viewer, Chrome on Xvfb): a URL cannot pick a blueprint tab (a ``#selection=``
fragment selects an entity and leaves the active tab alone), so the Rerun link opens the recorder's viewer on its first component's
tabs and the answer names the tab to click. Foxglove takes no layout by URL, so the answer carries the layout file to import.

WHY (Zach, 2026-12-11): every like_keras component has a standard view, streamed by starting a DataRecorder on its deployment;
RobotDx's buttons per device land on THAT component's view, not the whole cell. RobotDx still reaches a part only through like_keras
(AGENTS.md, docs/peps/0012; this choice: docs/peps/0025): it reads the deployment's own description, never the device. Stdlib only (docs/peps/0015).
"""

from __future__ import annotations

import json
import os
import re
import socket
import struct
import threading
import time

from io_diagnostics import launcher
from io_diagnostics.rerun_links import (FIELD, FOXGLOVE_FIELD, OUT_ABSENT, OUT_LABEL, OUT_LIVE, OUT_START_CMD, OUT_URL, OUT_WS,
                                        foxglove_link)

HELLO, DESCRIBE = 1, 2  # like_keras attach frames (CONTRACT §9.3): u32 length (kind + payload) | u8 kind | payload
TIMEOUT_S = 0.5
CACHE_S = 2.0
# WHY A94's flags (like_keras origin/main, 2026-12-12): --stream = the live viewers (a lazy Foxglove), --rerun adds Rerun; --record now
# means a lossless MCAP file, and A87's value form "--record rerun,foxglove" survives only as a deprecated alias
STREAM_FLAGS = "--stream --rerun"
HELD_CACHE_S = 15.0  # how long one ``lk status <device>`` answer stands (it takes ~1 s: never on a page's request)
OUT_TAB, OUT_COMPONENT, OUT_LAYOUT, OUT_DEPLOYMENT, OUT_NOTE = "tab", "component", "layout", "deployment", "note"
ABSENT_NO_DEPLOYMENT = "No like_keras deployment runs for this device"
ABSENT_NO_RECORDER = "Its like_keras deployment runs without a data recorder"
ABSENT_NO_BACKEND = "Its data recorder has no {name} backend"
ABSENT_NO_WEB = "Its Rerun backend serves no web viewer (open it natively)"
ABSENT_HELD = "Another process holds this device (not a like_keras deployment)"
PENDING = {"state": "pending", "why": "asking lk status whether another process holds this device"}
BOARD = re.compile(r"^can/?(\d+)$")
OUT_GRPC, OUT_LAYOUT_ID = "grpc", "layout_id"
# robot_component_viz's publisher uploads each generated layout as an org layout and writes {<realpath of the layout file>: <uuid>};
# a Foxglove link with ``layoutId=<uuid>`` opens on it. WHY optional: no map or no entry = no param, the import hint stays
LAYOUT_IDS_ENV = "IO_DIAGNOSTICS_FOXGLOVE_LAYOUT_IDS"
LAYOUT_IDS_FILE = "~/.config/robot_component_viz/foxglove_layout_ids.json"


_LAYOUT_IDS: dict = {"key": None, "ids": {}}


def layout_id(layout_file: str | None) -> str | None:
    """The org layout's uuid for a layout file (by its realpath), from the publisher's map; None when either is missing."""

    if not layout_file:
        return None
    path = os.path.expanduser(os.environ.get(LAYOUT_IDS_ENV) or LAYOUT_IDS_FILE)
    try:
        stat = os.stat(path)
    except OSError:
        return None
    key = (path, stat.st_mtime_ns, stat.st_size)
    if _LAYOUT_IDS["key"] != key:
        try:
            with open(path, encoding="utf-8") as handle:
                found = json.load(handle)
        except (OSError, ValueError):
            found = {}
        _LAYOUT_IDS.update(key=key, ids=found if isinstance(found, dict) else {})
    value = _LAYOUT_IDS["ids"].get(os.path.realpath(os.path.expanduser(str(layout_file))))
    return str(value) if isinstance(value, str) and value else None


class DescribeFailed(OSError):
    pass


def describe(address: str, timeout_s: float = TIMEOUT_S) -> dict:
    """The deployment's datasheet, read from its attach socket (``unix:<path>``): HELLO, DESCRIBE, close."""

    if not address.startswith("unix:"):
        raise DescribeFailed(f"not a unix attach address: {address}")
    connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    connection.settimeout(timeout_s)
    try:
        connection.connect(address[len("unix:"):])
        hello = json.dumps({"client": "robotdx viewers"}).encode()
        connection.sendall(struct.pack("<IB", len(hello) + 1, HELLO) + hello + struct.pack("<IB", 1, DESCRIBE))
        buffer = bytearray()
        deadline = time.monotonic() + timeout_s * 4
        while time.monotonic() < deadline:
            chunk = connection.recv(65536)
            if not chunk:
                break
            buffer += chunk
            while len(buffer) >= 5:
                length, kind = struct.unpack_from("<IB", buffer)
                if len(buffer) < 4 + length:
                    break
                payload = bytes(buffer[5:4 + length])
                del buffer[:4 + length]
                if kind == DESCRIBE:
                    return json.loads(payload)
        raise DescribeFailed(f"{address} did not describe itself in {timeout_s * 4:g} s")
    except (OSError, ValueError) as error:
        raise DescribeFailed(f"{address}: {error}") from None
    finally:
        connection.close()


class Sheets:
    """Each device's deployment (address and datasheet), read at most every ``CACHE_S``: a page's tree asks for every row."""

    def __init__(self, *, runtime_dir=None, describe=describe, clock=time.monotonic):
        self.runtime_dir, self.describe, self.clock = runtime_dir, describe, clock
        self.lock = threading.Lock()
        self.cache: dict[str, tuple[float, str | None, dict | None]] = {}

    def of(self, device_key: str) -> tuple[str | None, dict | None]:
        now = self.clock()
        with self.lock:
            hit = self.cache.get(device_key)
        if hit is not None and now - hit[0] < CACHE_S:
            return hit[1], hit[2]
        address = launcher.attach_address(device_key, runtime_dir=self.runtime_dir)
        sheet = None
        if address is not None:
            try:
                sheet = self.describe(address)
            except DescribeFailed:
                sheet = None
        with self.lock:
            self.cache[device_key] = (now, address, sheet)
        return address, sheet


def short_components(sheet: dict) -> list[str]:
    """The deployment's components by their short names (``can1``, ``self``), in the datasheet's order."""

    system = str(sheet.get("system") or "")
    return [str(path).removeprefix(system + ".") for path in (sheet.get("components") or {})]


def component_of(rel: str, sheet: dict) -> str | None:
    """The component a row stands for: the device row (``rel`` "") is ``self`` (or the lone component); a board's row
    (``can11``, ``can/11``) the component of that name; None when the deployment has no such component (the whole device)."""

    names = short_components(sheet)
    if not rel:
        return "self" if "self" in names else (names[0] if len(names) == 1 else None)
    board = BOARD.match(rel)
    for candidate in ([f"can{int(board[1])}"] if board else []) + [rel.replace("/", "."), rel.rsplit("/", 1)[-1]]:
        found = next((name for name in names if name == candidate or name.split(".")[0] == candidate), None)
        if found:
            return found
    return None


def _lk() -> str:
    return str(launcher.launcher_bin())


def start_command(device_key: str, *, running_name: str | None = None) -> str:
    """The one line that starts the device's deployment with its recorder; a running one without it is stopped first
    (``lk start`` refuses a running name: no replace, like_keras A79)."""

    start = f"{_lk()} start {device_key} {STREAM_FLAGS}"
    return f"{_lk()} stop {running_name} && {start}" if running_name else start


class Holders:
    """Whether another process holds a device: ``lk status <device> --json`` (like_keras A79: a Target's holders give state
    ``held-by-other``), asked off the request thread and cached ``HELD_CACHE_S``. ``of`` answers at once: the cached object, or
    ``PENDING`` while the first answer is on its way."""

    def __init__(self, *, status=None, spawn=None, clock=time.monotonic):
        from io_diagnostics import owner_control  # noqa: PLC0415

        self.status = status or (lambda device: owner_control.status(device))
        self.spawn = spawn or (lambda work: threading.Thread(target=work, name="io-lk-status", daemon=True).start())
        self.clock = clock
        self.lock = threading.Lock()
        self.cache: dict[str, tuple[float, dict]] = {}
        self.asking: set[str] = set()

    def of(self, device_key: str) -> dict:
        now = self.clock()
        with self.lock:
            hit = self.cache.get(device_key)
            fresh = hit is not None and now - hit[0] < HELD_CACHE_S
            if fresh or device_key in self.asking:
                return hit[1] if hit is not None else PENDING
            self.asking.add(device_key)
        self.spawn(lambda: self._ask(device_key))
        with self.lock:
            hit = self.cache.get(device_key)
        return hit[1] if hit is not None else PENDING

    def _ask(self, device_key: str) -> None:
        try:
            found, _code = self.status(device_key)
        except Exception as error:  # noqa: BLE001  WHY: a broken lk says so on the row, it never takes the page down
            found = {"state": "refused", "why": f"{type(error).__name__}: {error}"}
        with self.lock:
            self.cache[device_key] = (self.clock(), found if isinstance(found, dict) else {"state": "refused", "why": str(found)})
            self.asking.discard(device_key)


def answers(device_key: str, rel: str, address: str | None, sheet: dict | None, *, held: dict | None = None) -> dict[str, dict]:
    """``{"rerun": ..., "foxglove": ...}`` for a row ``rel`` under the device: links to its deployment's recorder, on that
    component's tab / layout, or why not with the command that fixes it. ``held``: the device's ``lk status`` object (or
    ``PENDING``) when no deployment answers; None = nothing known against starting it.

    WHY no start command while another process holds the device, or while that is not known yet (2026-12-12: the belt's fdcanusb
    12038DC8 offered "lk start ..." while the belt's dora node, pid 3212, had its port open): a start would open a port in use."""

    if address is None or sheet is None:
        state = (held or {}).get("state")
        if state == "held-by-other":
            absent = {OUT_ABSENT: ABSENT_HELD, OUT_NOTE: str(held.get("why") or "another process holds it")}
        elif state == "pending":
            absent = {OUT_ABSENT: ABSENT_NO_DEPLOYMENT, OUT_NOTE: PENDING["why"]}
        else:
            absent = {OUT_ABSENT: ABSENT_NO_DEPLOYMENT, OUT_START_CMD: start_command(device_key)}
        return {FIELD: dict(absent), FOXGLOVE_FIELD: dict(absent)}
    name = str((sheet.get("attach") or {}).get("name") or launcher.device_name(device_key))
    recorder = sheet.get("recorder")
    if not isinstance(recorder, dict):
        absent = {OUT_ABSENT: ABSENT_NO_RECORDER, OUT_START_CMD: start_command(device_key, running_name=name),
                  OUT_DEPLOYMENT: address}
        return {FIELD: dict(absent), FOXGLOVE_FIELD: dict(absent)}
    backends = {str(b.get("kind")): b for b in recorder.get("backends") or [] if isinstance(b, dict)}
    component = component_of(rel, sheet)
    system = str(sheet.get("system") or name)
    where = component or system
    common = {OUT_COMPONENT: component, OUT_DEPLOYMENT: address, OUT_LIVE: True}
    out: dict[str, dict] = {}

    rerun = backends.get("rerun")
    if rerun is None:
        out[FIELD] = {OUT_ABSENT: ABSENT_NO_BACKEND.format(name="Rerun"), OUT_START_CMD: start_command(device_key, running_name=name)}
    elif not rerun.get("web"):
        out[FIELD] = {OUT_ABSENT: ABSENT_NO_WEB, OUT_START_CMD: f"rerun --connect {rerun.get('grpc')}" if rerun.get("grpc") else ""}
    else:
        tabs = [str(tab) for tab in rerun.get("tabs") or []]
        tab = next((t for t in tabs if component and (t == component or t.startswith(component + " ("))), None)
        found = {**common, OUT_URL: str(rerun["web"]), OUT_LABEL: f"{where} on {system}'s recorder", OUT_TAB: tab}
        if rerun.get("grpc"):
            found[OUT_GRPC] = str(rerun["grpc"])  # the native viewer's address: the Open-in menu's Rerun (local)
        if tab and tabs and tabs[0] != tab:
            # WHY a note, not a deep link: the web viewer opens on the first tab and no URL picks another (measured, see above)
            found[OUT_NOTE] = f"opens on {tabs[0]}: click the {tab} tab"
        out[FIELD] = found

    fox = backends.get("foxglove")
    if fox is None or not fox.get("ws"):
        out[FOXGLOVE_FIELD] = {OUT_ABSENT: ABSENT_NO_BACKEND.format(name="Foxglove"),
                               OUT_START_CMD: start_command(device_key, running_name=name)}
    else:
        layouts = fox.get("layouts") or {}
        layout = layouts.get(component) if component else None
        saved = layout_id(layout)
        found = {**common, OUT_URL: foxglove_link(str(fox["ws"])) + (f"&layoutId={saved}" if saved else ""), OUT_WS: str(fox["ws"]),
                 OUT_LABEL: f"{where} on {system}'s recorder", OUT_LAYOUT: layout}
        if saved:
            found[OUT_LAYOUT_ID] = saved
            found[OUT_NOTE] = f"opens on its saved layout ({os.path.basename(str(layout))})"
        elif layout:
            found[OUT_NOTE] = f"import its layout: {layout}"
        out[FOXGLOVE_FIELD] = found
    return out


_SHEETS = Sheets()
_HOLDERS = Holders()


def sheets() -> Sheets:
    return _SHEETS


def holders() -> Holders:
    return _HOLDERS


def clear_cache() -> None:
    """Forget every device's sheet (tests; a fresh read on the next row), as launcher.clear_cache."""

    with _SHEETS.lock:
        _SHEETS.cache.clear()
    with _HOLDERS.lock:
        _HOLDERS.cache.clear()
