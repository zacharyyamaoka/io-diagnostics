"""RobotDx plugin: an OBSBOT on ANOTHER computer, read through that computer's obsbot-net door (plugins.d/obsbot_door.toml).

    uv run --quiet --project /home/bam/driver_obsbot python plugins/obsbot_door.py describe | diagnose --device <host id>

Zach (2026-12-07): each robot is self-contained with its camera on itself; moving the camera should be "just change the host in
the system description". So where the camera is lives in the declaration, never here: ``OBSBOT_NET_TCP`` (obsbot-net's own
variable, ``host:port``) and ``OBSBOT_DOOR_NAME`` (that computer's name, for the row). The camera's row hangs under THIS
Computer (``matches = ["host"]``, as the hyper box's parts do, docs/remote-parts.md) with the other computer in its name.

Read-only: it connects, takes the gateway's CACHED state and health (sent at connect; nothing reaches the camera, no picture is
asked for) and leaves. Its checks:

- ``door``: the door answered, and how fresh its news is (``rx_wall`` on the box's clock vs the state's own ``wall``);
- ``health``: the camera node's own level and message (streaming, fps, who holds the stream), as the box reports it;
- ``pan tilt zoom``: the pose and its limits, in degrees;
- ``moves``: the move counter and the last move (who, op, from, to): a job that needs a still camera compares it.

Runs in driver_obsbot's env for ``driver_obsbot.net.client`` (stdlib only). Records: contract.record v0 JSON lines.
"""

from __future__ import annotations

import json
import os
import sys
import time

SCHEMA = "diagnostics-record/0"
PLUGIN = "obsbot_door"
PERIOD_S = 10.0  # must equal period_s in plugins.d/obsbot_door.toml (every status promises it as expected_period_s)
STATUS_S = 4.0
LEVELS = {"ok": "ok", "warn": "warn", "error": "error"}


def where() -> tuple[str, str]:
    """``(host:port, name)`` from the declaration's environment."""

    address = (os.environ.get("OBSBOT_NET_TCP") or "").strip()
    name = (os.environ.get("OBSBOT_DOOR_NAME") or "").strip() or address.rpartition(":")[0] or "another computer"
    return address, name


def slug(text: str) -> str:
    return "".join(char if char.isalnum() or char in "-_." else "-" for char in text.lower()).strip("-") or "door"


def emit(record: dict) -> None:
    sys.stdout.write(json.dumps({"schema": SCHEMA, **record}) + "\n")


def describe() -> dict:
    address, name = where()
    return {"name": PLUGIN, "title": "OBSBOT through a LAN door", "schema": SCHEMA, "version": "0.1.0", "matches": ["host"],
            "icon": "camera", "period_s": PERIOD_S, "actions": [],
            "device_ids": f"the host row; the camera is the one behind {address or '$OBSBOT_NET_TCP'} ({name})"}


def records(device: str, state: dict | None, health: dict | None, error: str, now: float, rx: dict) -> list[dict]:
    """The camera's entity and checks. ``state`` / ``health``: what the door sent (None when it did not answer); ``rx``: the
    receive walls ``{"state": t, "health": t}`` on THIS host's clock."""

    address, name = where()
    root = device or "host"
    path = f"{root}/obsbot-{slug(name)}"
    hardware_id = f"obsbot-net:{address}"
    state, health = state or {}, health or {}
    model = "OBSBOT Tiny 4K"
    out = [{"record": "entity", "path": path, "name": f"{model} on {name}", "kind": "camera", "via": root, "hardware_id": hardware_id,
            "owner": PLUGIN, "identity": {"manufacturer": "Remo Tech", "model": model, "model_id": "obsbot-tiny-4k"}}]

    def status(check: str, level: str, message: str, code: str = "", values=(), measurements=()) -> None:
        record = {"record": "status", "path": path, "hardware_id": hardware_id, "name": f"{model}: {check}", "level": level,
                  "message": message, "stamp": now, "expected_period_s": PERIOD_S, "source": PLUGIN,
                  "values": [{"key": key, "value": str(value)} for key, value in values if value not in (None, "")],
                  "measurements": list(measurements)}
        if level != "ok" and code:
            record["code"] = code
        out.append(record)

    route = [("door", address), ("computer", name), ("protocol", state.get("protocol") or "obsbot-net/1")]
    if error:
        status("door", "error", f"the door at {address} ({name}) did not answer: {error}", "DoorUnreachable", route)
        return out
    age = None if "state" not in rx else max(0.0, now - rx["state"])
    status("door", "ok", f"answers at {address} on {name}", values=[*route, ("box_device", state.get("device")),
           ("box_hardware_id", state.get("hardware_id")), ("box_usb_port", state.get("usb_port"))],
           measurements=[{"key": "state_age", "value": round(age, 3), "unit": "s"}] if age is not None else [])
    level = LEVELS.get(str(health.get("level") or ""), "unknown")
    status("health", level, str(health.get("message") or "the camera node sent no health"), str(health.get("code") or "NoHealth"),
           values=[("streaming", health.get("streaming")), ("stream_held_by", health.get("stream_held_by")),
                   ("capture", json.dumps(health.get("capture")) if health.get("capture") else None), ("twin", health.get("twin"))],
           measurements=[{"key": "fps", "value": health.get("fps"), "unit": "Hz"}] if health.get("fps") is not None else [])
    if state.get("pan_deg") is None:
        status("pan tilt zoom", "unknown", "the box reports no pose (its camera control is not open)", "NoPose")
    else:
        pan, tilt, zoom = float(state["pan_deg"]), float(state["tilt_deg"]), state.get("zoom")
        ranges = [(key, "..".join(f"{value:g}" for value in state[key])) for key in ("pan_range_deg", "tilt_range_deg", "zoom_range")
                  if isinstance(state.get(key), list)]
        status("pan tilt zoom", "ok", f"pan {pan:+.1f}°, tilt {tilt:+.1f}°, zoom {zoom} (read only: nothing was moved)",
               values=[*ranges, ("convention", "positive pan aims right, positive tilt aims up")],
               measurements=[{"key": "pan", "value": pan, "unit": "deg"}, {"key": "tilt", "value": tilt, "unit": "deg"},
                             {"key": "zoom", "value": zoom, "unit": "1"}])
    last = state.get("last_move") or {}
    said = (f"; last: {last.get('op')} by {last.get('by')}" + (" (around the node)" if last.get("external") else "")) if last else ""
    status("moves", "ok", f"{int(state.get('moves_seq') or 0)} moves since the node started{said}",
           values=[("last_move", json.dumps(last) if last else None)],
           measurements=[{"key": "moves_seq", "value": int(state.get("moves_seq") or 0), "unit": "1"}])
    return out


def read_door() -> tuple[dict | None, dict | None, str, dict]:
    from driver_obsbot.net.client import CameraClient, CameraLinkError

    address, _name = where()
    host, _, port = address.rpartition(":")
    if not host or not port.isdigit():
        return None, None, f"OBSBOT_NET_TCP is not host:port (got {address!r})", {}
    try:
        client = CameraClient(sender=f"robotdx-diagnose@{os.uname().nodename}", address=("tcp", (host, int(port))))
    except CameraLinkError as error:
        return None, None, str(error).split(". Is the")[0], {}
    try:
        if not client.wait_status(STATUS_S):
            return client.state, client.health, f"no state and health within {STATUS_S:g} s", {}
        return client.state, client.health, "", {"state": client.state_rx_wall, "health": client.health_rx_wall}
    except CameraLinkError as error:
        return None, None, str(error), {}
    finally:
        client.close()


def main(argv: list[str]) -> int:
    if "describe" in argv:
        print(json.dumps(describe()))
        return 0
    if "diagnose" in argv:
        device = argv[argv.index("--device") + 1] if "--device" in argv[:-1] else ""
        state, health, error, rx = read_door()
        for record in records(device, state, health, error, time.time(), rx):
            emit(record)
        return 0
    if "act" in argv:
        emit({"record": "event", "code": "ActionRefused", "severity": "warn", "stamp": time.time(),
              "message": "the door's row has no actions; aim it from its Command tab", "source": PLUGIN})
        return 1
    print(f"usage: {sys.argv[0]} describe | diagnose --device ID", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
