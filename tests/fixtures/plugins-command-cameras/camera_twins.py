"""Fixture plugin for the camera Command tabs (docs/command-v1.md): an OBSBOT and a RealSense row whose consoles are the REAL
ones (io_diagnostics/consoles/obsbot_console.py, realsense_console.py) on their drivers' FIRMWARE TWINS. Never touches hardware.

    <python> camera_twins.py --role obsbot describe | diagnose --device ID
    uv run --project /home/bam/driver_realsense python camera_twins.py --role realsense describe | diagnose | act ...

``obsbot`` (stdlib): the camera's entity, nothing else (its Command tab is the console's).
``realsense`` (in driver_realsense's env): the camera's entity and its Configuration, read from and written through the driver's
own firmware twin (``open_camera("firmware_twin").conf_set``: its option table, range refusals and step snapping). WHY a file
(``$CAMERA_TWIN_STATE``): each act is a new process with a new twin, so the values written so far are replayed into it first.
A RealSense keeps its options in RAM: there is no "stored" value, so no Save (persist_config); reset_config puts the default back.
The Command tab's console runs its own twin: on a real camera both would be the one device.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time

SCHEMA = "diagnostics-record/0"
ARGS = sys.argv[1:]
ROLE = ARGS[ARGS.index("--role") + 1] if "--role" in ARGS else "obsbot"
VERB = next((word for word in ARGS if word in ("describe", "diagnose", "act")), "")
MODELS = {"0b07": "D435", "0b3a": "D435i", "0b5b": "D405", "0b5c": "D455"}
_BASE = float(os.environ.get("IO_DIAGNOSTICS_NOW") or time.time())
_START = time.monotonic()
CONFIG_ACTIONS = [
    {"name": "set_config", "title": "Set configuration…", "description": "one option, live (the camera keeps it until a reset or power cycle)",
     "danger": "changes", "scope": "device", "confirm": "Set an option on {name}?", "kind": "changes"},
    {"name": "reset_config", "title": "Reset configuration…", "description": "put an option back to its default", "danger": "changes",
     "scope": "device", "confirm": "Reset an option on {name}?", "kind": "changes"},
]


def clock() -> float:
    return _BASE + (time.monotonic() - _START)


def arg(name: str) -> str | None:
    return ARGS[ARGS.index(name) + 1] if name in ARGS[:-1] else None


def emit(handle=None, **record) -> None:
    (handle or sys.stdout).write(json.dumps({"schema": SCHEMA, **record}) + "\n")
    (handle or sys.stdout).flush()


def model() -> str:
    # the D405 of machine.json; a usb:8086:<pid> device id names another
    parts = (arg("--device") or "").split(":")
    return MODELS.get(parts[2].split("@")[0] if len(parts) > 2 else "", "D405")


# ---- the RealSense's options, through the driver's twin ---------------------------------------------------------------
def state_path() -> str:
    # WHY the temp dir by default: a fixture never writes into the checkout; a test names its own file
    return os.environ.get("CAMERA_TWIN_STATE") or os.path.join(tempfile.gettempdir(), f"io-diagnostics-camera-twin-{os.getuid()}.json")


def state() -> dict:
    path = state_path()
    if path and os.path.exists(path):
        with open(path) as handle:
            return json.load(handle)
    return {}


def twin(values: dict):
    from driver_realsense import open_camera

    camera = open_camera("firmware_twin", model=model())
    camera.start()  # WHY: the driver reads and writes options only on a started camera (real.py and the twin alike)
    for key, value in values.items():
        camera.conf_set(key, value)
    return camera


def config_records(camera, now: float) -> list[dict]:
    out = []
    for key, row in camera.conf_options().items():
        if row.read_only:
            continue
        value = camera.conf_get(key)
        boolean = row.minimum == 0 and row.maximum == 1 and row.step == 1 and row.name.startswith(("enable_", "emitter_", "hdr_"))
        record = {"record": "config", "path": "", "key": key, "value": bool(value) if boolean else value, "group": row.sensor,
                  "type": "bool" if boolean else "float", "writable": True, "default": bool(row.default) if boolean else row.default,
                  "stamp": now, "description": row.note or ("measured on a device" if row.verified else "not checked on a device")}
        if not boolean:
            record["range"] = [row.minimum, row.maximum]
        out.append(record)
    return out


def act(action: str) -> int:
    if "--dry-run" in ARGS:
        emit(record="action-result", action=action, dry_run=True, command=["camera_twins", f"--{action}"],
             steps=[{"purpose": "write one option through the driver's twin", "runs": "subprocess", "argv": ["camera_twins", action]}],
             preconditions=[], confirm=f"Do {action}?", token=f"tok-{action}")
        return 0
    fd = os.environ.get("IO_DIAGNOSTICS_RECORD_FD")
    out = os.fdopen(int(fd), "w") if fd else sys.stdout
    now = clock()
    if ROLE != "realsense" or action not in ("set_config", "reset_config") or arg("--confirm") != f"tok-{action}":
        emit(out, record="event", code="ActionRefused", severity="warn", stamp=now, message=f"the camera fixture does not run {action}")
        return 1
    values, key = state(), arg("--key")
    camera = twin(values)
    try:
        if action == "reset_config":
            if key is None:
                values = {}
                camera.stop()
                camera = twin(values)
            else:
                value = camera.conf_options()[key].default
                values[key] = camera.conf_set(key, value)
        else:
            raw = arg("--value")
            value = 1.0 if raw in ("true", "True") else 0.0 if raw in ("false", "False") else float(raw)
            values[key] = camera.conf_set(key, value)  # the driver refuses out of range and snaps to the step
    except Exception as error:  # noqa: BLE001 - the driver's refusal, as the Configuration tab shows it
        emit(out, record="event", code="ConfigRejected", severity="warn", stamp=now, message=f"{type(error).__name__}: {error}")
        return 1
    path = state_path()
    if path:
        with open(path, "w") as handle:
            json.dump(values, handle)
    for record in config_records(camera, now):
        emit(out, **record)
    camera.stop()
    return 0


def main() -> int:
    version = os.environ.get("IO_DIAGNOSTICS_RECORD_VERSION") or "0.1"
    if VERB == "describe":
        answer = {"name": f"camera_twin_{ROLE}", "schema": SCHEMA, "record_version": "0.2",
                  "matches": ["usb:3564:*"] if ROLE == "obsbot" else ["usb:8086:0b*"]}
        if ROLE == "realsense":
            answer.update(actions=CONFIG_ACTIONS, config_write={"gates": ["camera_free"]})
        print(json.dumps(answer))
        return 0
    if VERB == "act":
        return act(arg("--action") or "")
    device = arg("--device") or ""
    now = clock()
    name = "OBSBOT Tiny 4K" if ROLE == "obsbot" else f"RealSense {model()} (firmware twin)"
    entity = {"record": "entity", "path": "", "name": name, "kind": "camera",
              "identity": {"manufacturer": "Remo Tech" if ROLE == "obsbot" else "Intel", "model": name,
                           # WHY a model_id on the RealSense: the host passes it to the console (--model-id), as the real driver's would
                           **({"model_id": f"realsense-{model().lower()}"} if ROLE == "realsense" else {})}}
    if ROLE == "realsense":
        entity["actions"] = CONFIG_ACTIONS
    emit(**entity)
    emit(record="status", path="", name="camera: identity", level="ok", message=f"{name}: the fixture's twin", stamp=now, expected_period_s=30)
    if ROLE == "realsense" and version >= "0.2":
        camera = twin(state())
        for record in config_records(camera, now):
            emit(**record)
        camera.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
