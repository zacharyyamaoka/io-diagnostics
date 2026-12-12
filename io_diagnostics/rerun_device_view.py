"""One device's standard view in Rerun: a read-only attached deployment whose data recorder draws it (RobotDx's Open in Rerun).

    /home/bam/like_keras/.venv/bin/python /home/bam/bam_ws/src/core/io-monitor/io_diagnostics/rerun_device_view.py \
        --address unix:/run/user/1000/like_keras/usb:8086:0b5b:130523071221.sock --grpc-port 9931 --web-port 9932

Runs in like_keras's env (like_keras + robot_msgs + the rerun extra), started by io_diagnostics/rerun_open.py; it is NOT
imported by the host (RobotDx imports no like_keras code, docs/peps/0015). Its last stdout line once up is one JSON object
``{ready, grpc_url, web_url, pid}``; it exits when its stdin closes (the host that started it is gone) or on SIGTERM.

What it does, all through like_keras: ``lk.attach(address)`` in a System of its own, whose deployment's recorder slot holds a
``DataRecorder(Rerun(layout="device", focus=...))``; the backend draws pictures, depth (a point cloud under the camera's Pinhole)
and one plot per field of the device's state (like_keras.rerun_view). A camera that is idle (its part was built read-only and
streams only on ask) is asked for the camera contract's stock "identify" snapshot each ``--snapshot-s``, the same query-only verb
RobotDx's own page uses while it looks (plugins/component_subscriber.py ``snapshot``); a camera whose driver can switch its stream
on (driver_realsense PEP 0005: ``color_enabled`` False) is asked to stream with one set_config and put back to idle when the view
closes; a camera that streams is never asked.

WHY no rr.log and no rerun import here (Zach, 2026-12-04: "you should never call rr.log though directly we should always we using
our own datarecorder component"): Rerun is one backend behind like_keras' data recorder; this file names no viewer technology
beyond choosing that backend.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
import time

SNAPSHOT_VERB = "identify"  # the camera contract's "Identify (snapshot)": one frame, then idle again
IMAGE_TYPE = "sensor/Image"


def exposed(address: str) -> dict[str, dict]:
    """The deployment's exposed ports by name (``{dir, type, ...}``), read-only from its attach socket."""

    import importlib

    attach = importlib.import_module("like_keras.attach")
    _, sheet, connection = attach.request(address)
    connection.close()
    return attach.exposed_ports(sheet)


def is_camera(ports: dict[str, dict]) -> bool:
    """A part with a picture on ``current_state`` and a ``request`` input it can be asked on."""

    state, request = ports.get("current_state") or {}, ports.get("request") or {}
    return state.get("type") == IMAGE_TYPE and state.get("dir") == "out" and request.get("dir") == "in"


def note(text: str) -> None:
    """One line on stderr (the host keeps it in the view's log)."""
    print(json.dumps({"t": round(time.time(), 3), "note": text}), file=sys.stderr, flush=True)


def _client(address: str, who: str):
    from like_keras import ports as lk_ports

    return lk_ports, lk_ports.PortClient(address, who, timeout_s=2.0)


def _ask(address: str, who: str, port: str, value, *, answer_s: float, stop: threading.Event) -> None:
    """One write on its own connection, closed after it (WHY: a client that stays open keeps the write lease, and RobotDx's own
    page could then not ask the same camera for its snapshot); for a request, wait up to ``answer_s`` for its answer."""

    lk_ports, client = _client(address, who)
    try:
        response = client.port("response", "out") if answer_s > 0 else None
        if response:
            client.subscribe([response])
            client.pump(0.1)
            client.news.clear()
        client.write(client.port(port, "in"), value)
        # WHY hold a second (a set_config): a writer that leaves at once has its input retracted before the part steps on it (like_keras A72's
        # safe stop; `lk pub --once` holds two periods). Seen on the real D405: a set_config closed at once never started the stream
        if not response:  # a request's own answer proves it was stepped on; a set_config has no answer to wait for
            client.pump(HOLD_S)
        deadline = time.monotonic() + answer_s
        while response and time.monotonic() < deadline and not stop.is_set():
            client.pump(0.05, early=True)
            while client.news:
                _, _, reply = client.news.popleft()
                if getattr(reply, "request_id", None) == getattr(value, "request_id", "") and reply.status in TERMINAL:
                    return
    finally:
        client.close()


TERMINAL = ("done", "refused", "answer")
HOLD_S = 1.0


def _latest(address: str, who: str, names: tuple[str, ...]) -> dict:
    """The cached latest value of each of ``names`` (read-only, no lease)."""

    lk_ports, client = _client(address, who)
    try:
        resolved = {}
        for name in names:
            try:
                resolved[client.port(name, "out")] = name
            except lk_ports.Answer:
                pass
        client.subscribe(sorted(resolved))
        got, deadline = {}, time.monotonic() + 1.0
        while time.monotonic() < deadline and len(got) < len(resolved):
            client.pump(0.05, early=True)
            while client.news:
                _, port, value = client.news.popleft()
                got[resolved.get(port, port)] = value
        return got
    finally:
        client.close()


def _idle(image) -> bool:
    meta = getattr(getattr(image, "header", None), "meta", None) or {}
    return image is None or meta.get("stream") == "idle" or getattr(getattr(image, "data", None), "size", 1) == 0


def keep_pictures_coming(address: str, period_s: float, stop: threading.Event, who: str, restore: list) -> None:
    """Pictures while the view is open, asking the camera the way its own driver offers:

    - a camera whose ``current_config`` reads ``color_enabled`` False (driver_realsense PEP 0005, the plug-in RealSense) is asked
      to stream with one set_config (colour, and depth when it has it); ``restore`` gets the set_config that puts it back, sent
      when the view closes;
    - a camera that is idle and cannot be switched (``color_enabled`` None: the OBSBOT, a UVC webcam) is asked for one "identify"
      snapshot after another, at most every ``period_s``;
    - a camera that already streams is never asked anything."""

    from robot_msgs.interaction import CommandRequest
    from robot_msgs.sensor import CameraConfig
    from robot_msgs.std import Header

    while not stop.is_set():
        started = time.monotonic()
        try:
            latest = _latest(address, who, ("current_state", "current_config"))
            config = latest.get("current_config")
            if getattr(config, "color_enabled", None) is False and not restore:
                depth = getattr(config, "depth_enabled", None)
                _ask(address, who, "set_config", CameraConfig(color_enabled=True, depth_enabled=True if depth is False else None),
                     answer_s=0, stop=stop)
                restore.append(CameraConfig(color_enabled=False, depth_enabled=False if depth is False else None))
                note("asked the camera to stream (set_config color_enabled=True); it goes back to idle when this view closes")
                stop.wait(2.0)  # WHY: a RealSense pipeline takes ~1-2 s to start; ask nothing more meanwhile
                continue
            if _idle(latest.get("current_state")) and not restore:
                request_id = f"robotdx-rerun-{os.getpid()}-{time.monotonic_ns()}"
                _ask(address, who, "request", CommandRequest(header=Header(stamp=time.time()), request_id=request_id,
                                                              text=SNAPSHOT_VERB, verb=SNAPSHOT_VERB, source=who),
                     answer_s=15.0, stop=stop)
            else:
                stop.wait(1.0)  # it streams: look again in a second
        except Exception as error:  # noqa: BLE001 - the deployment went away or refused a write (lease held): try again
            note(f"pictures: {type(error).__name__}: {error}")
            stop.wait(1.0)
        stop.wait(max(0.0, period_s - (time.monotonic() - started)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--address", required=True, help="the deployment's attach address (unix:<path>)")
    parser.add_argument("--grpc-port", type=int, required=True, help="the stream's gRPC server (rerun --connect reaches it)")
    parser.add_argument("--web-port", type=int, default=None, help="also serve Rerun's web viewer here")
    parser.add_argument("--focus", default=None, help="only this part's ports (a CAN bus deployment's can14)")
    parser.add_argument("--name", default="device", help="the recording's id")
    parser.add_argument("--save", default="", help="also write the whole view to this .rrd (tests, the report)")
    parser.add_argument("--snapshot-s", type=float, default=0.2, help="an idle camera is asked for a snapshot at most this often (-1: never)")
    parser.add_argument("--hz", type=float, default=30.0, help="how often the attached proxy hands on what arrived")
    arguments = parser.parse_args(argv)

    import like_keras as lk
    from like_keras.data_recorder import DataRecorder, Rerun

    ports = exposed(arguments.address)
    options = dict(grpc_port=arguments.grpc_port, web_port=arguments.web_port, save=arguments.save or None,
                   application_id="robotdx", recording_id=arguments.name)
    try:
        rerun = Rerun(**options, layout="device", focus=arguments.focus)
    except TypeError:
        # WHY a fallback: a like_keras checkout older than c7e0b2c has no device layout; the view still opens (the system
        # layout: graph, rates, values) and says so, instead of the button failing
        note("this like_keras has no device layout (needs like_keras c7e0b2c or newer): showing its system view")
        rerun = Rerun(**options)
    system = lk.System("robotdx_view")
    system.add(lk.attach(arguments.address), "device")
    deployment = lk.Deployment(system, recorder=DataRecorder(rerun))
    deployment.place(system.device, hz=arguments.hz)
    deployment.start()
    stop, restore, who = threading.Event(), [], f"robotdx rerun view pid {os.getpid()}"
    pictures = None
    if is_camera(ports) and arguments.snapshot_s >= 0:
        pictures = threading.Thread(target=keep_pictures_coming, name="pictures", daemon=True,
                                    args=(arguments.address, arguments.snapshot_s, stop, who, restore))
        pictures.start()
    grpc_url = f"rerun+http://127.0.0.1:{arguments.grpc_port}/proxy"
    print(json.dumps({"ready": True, "grpc_url": grpc_url, "web_url": rerun.url, "pid": os.getpid(),
                      "camera": is_camera(ports), "focus": arguments.focus}), flush=True)

    # WHY stdin EOF ends it: the host holds the other end; when RobotDx exits (or is killed) the pipe closes and this viewer goes
    # with it, so no view outlives the page that opened it (a PR_SET_PDEATHSIG would fire when the spawning THREAD exits)
    def watch_stdin() -> None:
        try:
            while sys.stdin.buffer.read(1 << 12):
                pass
        except (OSError, ValueError):
            pass
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=watch_stdin, name="stdin-eof", daemon=True).start()
    try:
        signal.sigwait({signal.SIGTERM, signal.SIGINT})
    finally:
        stop.set()
        if pictures is not None:
            pictures.join(timeout=16.0)
        for value in restore:  # the camera goes back to how this view found it (idle)
            try:
                _ask(arguments.address, who, "set_config", value, answer_s=0, stop=threading.Event())
                note(f"put the camera back: {value}")
            except Exception as error:  # noqa: BLE001 - the deployment is gone: nothing to put back
                note(f"could not put the camera back: {type(error).__name__}: {error}")
        deployment.stop()
    # WHY os._exit: rerun's and the attach threads' teardown at interpreter exit aborted (core dump) under SIGTERM on 0.45;
    # every sink is flushed by deployment.stop() above
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
    raise SystemExit(main())
