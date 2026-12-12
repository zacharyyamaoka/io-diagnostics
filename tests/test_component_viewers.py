"""Open in Rerun / Open in Foxglove on a component's row lands on THAT component's view, streamed by its deployment's recorder.

    env -u VIRTUAL_ENV uv run --directory /home/bam/io-monitor pytest -q tests/test_component_viewers.py

The device's like_keras deployment (served at ``$XDG_RUNTIME_DIR/like_keras/<device name>.sock``) says where its data recorder
streams in its datasheet (like_keras A87: ``recorder.backends``). Here a stdlib stand-in serves that datasheet on a real unix
socket with like_keras' own framing (HELLO, DESCRIBE), so the host's whole path runs: the row -> its USB device -> the socket ->
the datasheet -> the row's ``rerun`` / ``foxglove`` fields. The real deployment (``lk run ... --stream --rerun``; A87 wrote it ``--record rerun,foxglove``) is proved
end to end by tools/prove_component_viewers.sh.

WHY (Zach, 2026-12-11): every like_keras component has a standard view (tabs Overview, State, Config, Logs, Dx), streamed by starting
a DataRecorder on its deployment; RobotDx's per-device buttons open THAT component's view, not the whole cell. When the deployment runs
without a recorder: disabled, with the exact one-line start command.
"""

from __future__ import annotations

import json
import socket
import struct
import threading
from pathlib import Path

import pytest
from test_host_support import FakeOs, SetClock, standard_skeleton, usb_device

from io_diagnostics import component_viewers, launcher, rerun_links
from io_diagnostics.host import Host

KEY = "usb:1209:2323:272813EF@1-3"
NAME = "usb:1209:2323:272813EF"
WEB = "http://127.0.0.1:9101/?url=rerun+http://127.0.0.1:9102/proxy"
WS = "ws://127.0.0.1:9103"


def sheet(recorder: dict | None = None, *, components=("self", "can11", "can12")) -> dict:
    found = {"system": "fdcanusb_272813EF", "components": {f"fdcanusb_272813EF.{name}": {"impl": "x:Y", "ports": {}}
                                                          for name in components},
             "attach": {"socket": "unix:/x", "name": NAME}, "hash": "h"}
    if recorder is not None:
        found["recorder"] = recorder
    return found


def recorded(tmp_path: Path, **only) -> dict:
    backends = [{"kind": "rerun", "web": WEB, "grpc": "rerun+http://127.0.0.1:9102/proxy",
                 "tabs": ["self (CAN bus)", "can11 (servo)", "can12 (servo)"]},
                {"kind": "foxglove", "ws": WS, "app": rerun_links.foxglove_link(WS), "lazy": True,
                 "layouts": {name: str(tmp_path / f"{name}.json") for name in ("self", "can11", "can12")}}]
    return {"backends": [b for b in backends if not only or b["kind"] in only.get("kinds", ())], "hz": 10.0}


class Deployment:
    """A like_keras attach socket that only answers HELLO and DESCRIBE with ``sheet`` (like_keras CONTRACT §9.3 framing)."""

    def __init__(self, path: Path, described: dict):
        self.path, self.described = path, described
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(path))
        self.listener.listen(8)
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while True:
            try:
                connection, _ = self.listener.accept()
            except OSError:
                return
            with connection:
                buffer = bytearray()
                while True:
                    chunk = connection.recv(4096)
                    if not chunk:
                        break
                    buffer += chunk
                    kinds = []
                    while len(buffer) >= 5:
                        length, kind = struct.unpack_from("<IB", buffer)
                        if len(buffer) < 4 + length:
                            break
                        kinds.append(kind)
                        del buffer[:4 + length]
                    for kind in kinds:
                        payload = json.dumps({"system": "x"} if kind == 1 else self.described).encode()
                        connection.sendall(struct.pack("<IB", len(payload) + 1, kind) + payload)
                    if 2 in kinds:
                        break

    def close(self):
        self.listener.close()


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    import tempfile

    short = Path(tempfile.mkdtemp(prefix="cv.", dir="/tmp"))  # WHY /tmp: AF_UNIX paths stop at 108 bytes
    (short / "like_keras").mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(short))
    component_viewers.clear_cache()  # WHY: the host's sheets are cached 2 s per device key, and every test uses one key
    yield short
    import shutil

    shutil.rmtree(short, ignore_errors=True)


def serve(runtime: Path, described: dict) -> Deployment:
    return Deployment(runtime / "like_keras" / f"{NAME}.sock", described)


def answer(runtime: Path, rel: str) -> dict:
    address, found = component_viewers.Sheets().of(KEY)
    return component_viewers.answers(KEY, rel, address, found)


def test_the_datasheet_is_read_over_the_attach_socket(runtime, tmp_path):
    deployment = serve(runtime, sheet(recorded(tmp_path)))
    try:
        address, found = component_viewers.Sheets().of(KEY)
        assert address == f"unix:{runtime}/like_keras/{NAME}.sock" and found["recorder"] == recorded(tmp_path)
    finally:
        deployment.close()


def test_a_boards_row_opens_its_component_tab_and_layout(runtime, tmp_path):
    deployment = serve(runtime, sheet(recorded(tmp_path)))
    try:
        found = answer(runtime, "can11")
    finally:
        deployment.close()
    rerun, fox = found["rerun"], found["foxglove"]
    assert rerun["url"] == WEB and rerun["live"] is True and rerun["component"] == "can11"
    assert rerun["tab"] == "can11 (servo)" and "click the can11 (servo) tab" in rerun["note"]
    assert fox["url"] == rerun_links.foxglove_link(WS) and fox["ws"] == WS
    assert fox["layout"] == str(tmp_path / "can11.json") and fox["layout"] in fox["note"]


@pytest.mark.parametrize(("rel", "component"), [("", "self"), ("can/12", "can12"), ("can12", "can12"), ("nope", None)])
def test_each_row_is_its_own_component(runtime, tmp_path, rel, component):
    deployment = serve(runtime, sheet(recorded(tmp_path)))
    try:
        found = answer(runtime, rel)
    finally:
        deployment.close()
    assert found["rerun"]["component"] == component and found["foxglove"]["component"] == component
    if component == "self":
        assert found["rerun"]["tab"] == "self (CAN bus)" and "note" not in found["rerun"], "the first tab opens as it is"


def test_a_deployment_without_a_recorder_says_so_with_the_one_line_that_starts_it_with_one(runtime):
    deployment = serve(runtime, sheet())
    try:
        found = answer(runtime, "can11")
    finally:
        deployment.close()
    for field in ("rerun", "foxglove"):
        assert "url" not in found[field] and found[field]["absent"] == component_viewers.ABSENT_NO_RECORDER
        lk = str(launcher.launcher_bin())
        assert found[field]["start_cmd"] == f"{lk} stop {NAME} && {lk} start {KEY} --stream --rerun"


def test_no_deployment_says_so_with_the_start_command(runtime):
    found = answer(runtime, "")
    for field in ("rerun", "foxglove"):
        assert found[field]["absent"] == component_viewers.ABSENT_NO_DEPLOYMENT
        assert found[field]["start_cmd"] == f"{launcher.launcher_bin()} start {KEY} --stream --rerun"


def test_a_recorder_with_foxglove_only_links_foxglove_and_says_why_not_rerun(runtime, tmp_path):
    deployment = serve(runtime, sheet(recorded(tmp_path, kinds=("foxglove",))))
    try:
        found = answer(runtime, "can11")
    finally:
        deployment.close()
    assert found["foxglove"]["url"] == rerun_links.foxglove_link(WS)
    assert found["rerun"]["absent"] == "Its data recorder has no Rerun backend" and "--stream --rerun" in found["rerun"]["start_cmd"]


# ---------------------------------------------------------------------------------------------------- through the host


def fdcanusb() -> dict:
    return {**usb_device("1-3", "1209", "2323", "272813EF", label="fdcanusb"), "vendor": "mjbots"}


@pytest.fixture
def host(tmp_path, runtime):
    plugins = tmp_path / "plugins.d"
    plugins.mkdir()
    made = Host(plugins_dir=plugins, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton(fdcanusb())))
    made.run_all_once()
    return made


def adapter_path(host) -> str:
    return next(path for path, entity in host.view().merged.entities.items() if entity.hardware_id == "usb:1209:2323:272813EF")


def test_the_device_row_gets_its_deployments_recorder_in_node_and_state(host, runtime, tmp_path):
    deployment = serve(runtime, sheet(recorded(tmp_path)))
    try:
        path = adapter_path(host)
        node = host.node(path)["node"]

        def find(tree):
            if tree["path"] == path:
                return tree
            return next((hit for child in tree["children"] if (hit := find(child))), None)

        in_tree = find(host.state()["tree"])
    finally:
        deployment.close()
    for found in (node, in_tree):
        assert found["rerun"]["url"] == WEB and found["rerun"]["tab"] == "self (CAN bus)", found.get("rerun")
        assert found["foxglove"]["ws"] == WS and found["foxglove"]["layout"] == str(tmp_path / "self.json")


def test_a_device_with_no_deployment_and_no_driver_keeps_the_recorders_discovery_doc(host, runtime, tmp_path, monkeypatch):
    """A non-component device (nothing claims it, nothing runs): the data_recorder discovery doc answers as before."""

    monkeypatch.setenv(rerun_links.ENV_SOURCE, str(tmp_path / "absent.json"))
    node = host.node(adapter_path(host))["node"]
    assert node.get("rerun") in (None, {"absent": rerun_links.ABSENT_NO_RECORDER}), node.get("rerun")
