"""The "Open in ▾" menu's host side: which local viewer apps this computer has, and opening one on a row's stream.

``GET /api/v1/viewers`` -> ``{"foxglove_local": {available, why, bin?}, "rerun_local": {...}}``: the page enables a local target only
when the app is here. ``POST /api/v1/viewers/open {path, target}`` (page-only) opens it: Foxglove's desktop app as
``foxglove-studio "foxglove://open?ds=foxglove-websocket&ds.url=<ws>[&layoutId=<uuid>]"``, detached in its own session (a running
instance takes the link), Rerun's native viewer through rerun_open.open_viewer (``rerun --connect <gRPC>``, one binary and one open
mode for both buttons). The address is read from the host's own node for that row (its ``foxglove`` / ``rerun`` fields), never from
the request: a page names a row and a target, never a command.

Read-only: nothing here starts or stops a deployment. Stdlib only (docs/peps/0015).
WHY one menu, Foxglove (local) first: docs/peps/0026-one-open-in-menu-per-entity-foxglove-local.md
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

from io_diagnostics import rerun_open

FOXGLOVE_ENV = "IO_DIAGNOSTICS_FOXGLOVE_BIN"  # a stub in tests; else the first found below
# WHY the .deb first: the snap prints "Snap package deprecated, use .deb"; a later .deb install should win without a config change
FOXGLOVE_CANDIDATES = ("/usr/bin/foxglove-studio", "/snap/bin/foxglove-studio")
FOXGLOVE_GLOBS = ("/opt/Foxglove*/foxglove-studio",)
FOXGLOVE_NAME = "foxglove-studio"
LOCAL = ("foxglove_local", "rerun_local")
WEB = ("foxglove_web", "rerun_web")


def _runnable(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def foxglove_bin() -> Path | None:
    """The Foxglove desktop app: the env override (as given, even when missing), else /usr/bin (.deb), PATH, the snap, /opt."""

    override = os.environ.get(FOXGLOVE_ENV)
    if override:
        return Path(override).expanduser()
    deb, *rest = FOXGLOVE_CANDIDATES
    if _runnable(Path(deb)):
        return Path(deb)
    on_path = shutil.which(FOXGLOVE_NAME)
    if on_path:
        return Path(on_path)
    for candidate in rest:
        if _runnable(Path(candidate)):
            return Path(candidate)
    for pattern in FOXGLOVE_GLOBS:
        for found in sorted(glob.glob(pattern)):
            if _runnable(Path(found)):
                return Path(found)
    return None


def installed() -> dict[str, dict]:
    """Each local target: available or not, and why in words (the menu row's reason)."""

    out: dict[str, dict] = {}
    fox = foxglove_bin()
    if fox is not None and _runnable(fox):
        out["foxglove_local"] = {"available": True, "why": f"the Foxglove desktop app at {fox}", "bin": str(fox)}
    elif fox is not None:
        out["foxglove_local"] = {"available": False, "why": f"Foxglove is not installed at {fox} ({FOXGLOVE_ENV})"}
    else:
        out["foxglove_local"] = {"available": False, "why": "Foxglove is not installed on this computer"}
    rerun = rerun_open.rerun_bin()
    mode = rerun_open.open_mode()
    if mode != "native":
        out["rerun_local"] = {"available": False, "why": f"{rerun_open.OPEN_ENV}={mode}: this host does not open native Rerun viewers"}
    elif _runnable(rerun):
        out["rerun_local"] = {"available": True, "why": f"the native Rerun viewer at {rerun}", "bin": str(rerun)}
    else:
        out["rerun_local"] = {"available": False, "why": f"no native Rerun viewer at {rerun} ({rerun_open.RERUN_ENV})"}
    return out


def foxglove_uri(ws: str, layout_id: str | None = None) -> str:
    return f"foxglove://open?ds=foxglove-websocket&ds.url={quote(ws, safe='')}" + (f"&layoutId={quote(layout_id, safe='')}" if layout_id else "")


def foxglove_argv(binary, ws: str, layout_id: str | None = None) -> list[str]:
    return [str(binary), foxglove_uri(ws, layout_id)]


def ws_of(field) -> str | None:
    """A ``foxglove`` field's WebSocket: its ``ws``, else the ``ds.url`` of its link."""

    if not isinstance(field, dict):
        return None
    ws = field.get("ws") or (parse_qs(urlparse(str(field.get("url") or "")).query).get("ds.url") or [None])[0]
    return str(ws) if ws and str(ws).startswith(("ws://", "wss://")) else None


def grpc_of(field) -> str | None:
    """A ``rerun`` field's gRPC address: its ``grpc``, else the ``url=`` its web viewer link carries; only rerun+http(s)."""

    if not isinstance(field, dict):
        return None
    grpc = field.get("grpc") or (parse_qs(urlparse(str(field.get("url") or "")).query).get("url") or [None])[0]
    return str(grpc) if grpc and str(grpc).startswith(("rerun+http://", "rerun+https://")) else None


def _absent(field, fallback: str) -> str:
    return str(field.get("absent")) if isinstance(field, dict) and field.get("absent") else fallback


def open_local(host, path: str, target: str, *, popen=subprocess.Popen) -> tuple[dict, int]:
    """The press: ``(answer, http status)``. A refusal is 200 with ``refused`` and ``why`` (the host answered the question)."""

    if target not in LOCAL:
        return {"refused": "BadTarget", "target": target, "why": f"the host opens {' and '.join(LOCAL)}; the page opens {' and '.join(WEB)} itself"}, 400
    found = host.node(path)
    if not found:
        return {"refused": "NoEntity", "path": path, "why": f"no entity {path!r}"}, 404
    node = found.get("node") or {}
    app = installed()[target]
    if target == "foxglove_local":
        field = node.get("foxglove")
        ws = ws_of(field)
        if ws is None:
            return {"refused": "NoStream", "target": target, "path": path, "why": _absent(field, "no Foxglove server streams this entity")}, 200
        if not app["available"]:
            return {"refused": "NotInstalled", "target": target, "path": path, "why": app["why"]}, 200
        argv = foxglove_argv(app["bin"], ws, (field or {}).get("layout_id") or None)
        # WHY detached, nothing to the server: the app outlives this request (and this host); its output is not ours to read
        process = popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return {"opened": target, "path": path, "ws": ws, "argv": argv, "pid": process.pid}, 200
    field = node.get("rerun")
    grpc = grpc_of(field)
    if grpc is None:
        why = _absent(field, "no Rerun recorder streams this entity") if not (isinstance(field, dict) and field.get("url")) \
            else "the recorder names no gRPC address for a native viewer"
        return {"refused": "NoStream", "target": target, "path": path, "why": why}, 200
    if not app["available"]:
        return {"refused": "NotInstalled", "target": target, "path": path, "why": app["why"]}, 200
    shown = rerun_open.open_viewer({"grpc_url": grpc}, popen=popen)  # WHY reuse: one native-viewer path (0022)
    if shown.get("opened") != "native":
        return {"refused": "NotInstalled", "target": target, "path": path, "why": app["why"]}, 200
    return {"opened": target, "path": path, "grpc": grpc, "argv": [app["bin"], "--connect", grpc], "pid": shown.get("native_pid")}, 200
