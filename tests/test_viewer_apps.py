"""The "Open in ▾" menu's host side (io_diagnostics/viewer_apps.py): which local viewer apps this computer has
(``GET /api/v1/viewers``) and the local targets' press (``POST /api/v1/viewers/open {path, target}``), with no hardware and no real
app: every binary is a stub that records its argv.

Checks: Foxglove found by env override, the .deb's /usr/bin, PATH, the snap or /opt, in that order, else unavailable with a why;
Rerun's native viewer is rerun_open's (one binary, one open mode); Foxglove opens as ``foxglove-studio foxglove://open?ds=...``
detached (own session, no stdout to the server); Rerun (local) is rerun_open.open_viewer on the row's gRPC address; the address
comes from the host's own node (a page never names what runs); the routes are page-only for the write and need a row and a target.
"""

from __future__ import annotations

import json
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from test_host_support import ROOT  # noqa: F401  (arms the hardware tripwire)

from io_diagnostics import component_viewers, rerun_open, viewer_apps
from io_diagnostics.host import make_host
from io_diagnostics.server import make_server, serve_in_thread

WS = "ws://127.0.0.1:8765"
GRPC = "rerun+http://127.0.0.1:9877/proxy"
FOX_URI = "foxglove://open?ds=foxglove-websocket&ds.url=ws%3A%2F%2F127.0.0.1%3A8765"


def stub(path, log):
    """An executable that appends its argv (one JSON line) to ``log`` and exits: the recorder in place of an app."""

    path.write_text(f"#!{sys.executable}\nimport json, sys\nopen({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture
def no_apps(monkeypatch, tmp_path):
    """No Foxglove anywhere, no Rerun: every lookup points into an empty scratch dir."""

    monkeypatch.delenv(viewer_apps.FOXGLOVE_ENV, raising=False)
    monkeypatch.setattr(viewer_apps, "FOXGLOVE_CANDIDATES", (str(tmp_path / "deb" / "foxglove-studio"), str(tmp_path / "snap" / "foxglove-studio")))
    monkeypatch.setattr(viewer_apps, "FOXGLOVE_GLOBS", (str(tmp_path / "opt" / "Foxglove*" / "foxglove-studio"),))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    monkeypatch.setenv(rerun_open.RERUN_ENV, str(tmp_path / "no-rerun"))
    monkeypatch.delenv(rerun_open.OPEN_ENV, raising=False)
    return tmp_path


# ------------------------------------------------------------------------------------------- what is installed


def test_nothing_installed_says_why(no_apps):
    found = viewer_apps.installed()
    assert set(found) == {"foxglove_local", "rerun_local"}
    assert found["foxglove_local"]["available"] is False and "not installed" in found["foxglove_local"]["why"]
    assert found["rerun_local"]["available"] is False and "no-rerun" in found["rerun_local"]["why"]


def test_foxglove_prefers_the_deb_over_the_snap(no_apps):
    log = no_apps / "argv.jsonl"
    (no_apps / "deb").mkdir()
    (no_apps / "snap").mkdir()
    snap = stub(no_apps / "snap" / "foxglove-studio", log)
    assert viewer_apps.foxglove_bin() == snap
    deb = stub(no_apps / "deb" / "foxglove-studio", log)
    assert viewer_apps.foxglove_bin() == deb
    found = viewer_apps.installed()["foxglove_local"]
    assert found["available"] is True and str(deb) in found["why"]


def test_foxglove_on_path_and_in_opt(no_apps, monkeypatch):
    log = no_apps / "argv.jsonl"
    (no_apps / "opt" / "Foxglove Studio").mkdir(parents=True)
    opt = stub(no_apps / "opt" / "Foxglove Studio" / "foxglove-studio", log)
    assert viewer_apps.foxglove_bin() == opt
    (no_apps / "bin").mkdir()
    on_path = stub(no_apps / "bin" / "foxglove-studio", log)
    monkeypatch.setenv("PATH", str(no_apps / "bin"))
    assert viewer_apps.foxglove_bin() == on_path


def test_the_env_override_wins_and_a_missing_one_is_unavailable(no_apps, monkeypatch):
    log = no_apps / "argv.jsonl"
    fake = stub(no_apps / "fake-foxglove", log)
    monkeypatch.setenv(viewer_apps.FOXGLOVE_ENV, str(fake))
    assert viewer_apps.foxglove_bin() == fake and viewer_apps.installed()["foxglove_local"]["available"] is True
    monkeypatch.setenv(viewer_apps.FOXGLOVE_ENV, str(no_apps / "gone"))
    found = viewer_apps.installed()["foxglove_local"]
    assert found["available"] is False and "gone" in found["why"]


def test_rerun_local_is_rerun_opens_binary_and_mode(no_apps, monkeypatch):
    fake = stub(no_apps / "rerun", no_apps / "argv.jsonl")
    monkeypatch.setenv(rerun_open.RERUN_ENV, str(fake))
    assert viewer_apps.installed()["rerun_local"] == {"available": True, "why": f"the native Rerun viewer at {fake}", "bin": str(fake)}
    monkeypatch.setenv(rerun_open.OPEN_ENV, "web")
    found = viewer_apps.installed()["rerun_local"]
    assert found["available"] is False and rerun_open.OPEN_ENV in found["why"]


# ------------------------------------------------------------------------------------------- addresses and argv


def test_the_foxglove_deep_link():
    assert viewer_apps.foxglove_uri(WS) == FOX_URI
    assert viewer_apps.foxglove_argv("/snap/bin/foxglove-studio", WS) == ["/snap/bin/foxglove-studio", FOX_URI]
    # a layout saved in the org (robot_component_viz's publisher): the deep link opens on it
    assert viewer_apps.foxglove_uri(WS, "0d2c-uuid") == FOX_URI + "&layoutId=0d2c-uuid"


def test_layout_ids_come_from_the_publishers_map(tmp_path, monkeypatch):
    """robot_component_viz's publisher writes {<absolute path of the layout file>: <uuid>}; looked up by realpath."""

    ids = tmp_path / "foxglove_layout_ids.json"
    monkeypatch.setenv(component_viewers.LAYOUT_IDS_ENV, str(ids))
    layout = tmp_path / "layouts" / "fdcanusb.can1.json"
    layout.parent.mkdir()
    layout.write_text("{}")
    link = tmp_path / "alias.json"
    link.symlink_to(layout)
    assert component_viewers.layout_id(str(layout)) is None  # no map file: no id, the import hint stays
    ids.write_text(json.dumps({str(layout.resolve()): "uuid-can1"}))
    assert component_viewers.layout_id(str(layout)) == "uuid-can1"
    assert component_viewers.layout_id(str(link)) == "uuid-can1"  # realpath: a link to the same file
    assert component_viewers.layout_id("fdcanusb.can1.json") is None  # a bare name is not the file's path
    assert component_viewers.layout_id(str(tmp_path / "missing.json")) is None and component_viewers.layout_id(None) is None
    ids.write_text("not json")
    assert component_viewers.layout_id(str(layout)) is None


def test_a_components_foxglove_links_open_on_its_saved_layout(tmp_path, monkeypatch):
    ids = tmp_path / "foxglove_layout_ids.json"
    monkeypatch.setenv(component_viewers.LAYOUT_IDS_ENV, str(ids))
    LAYOUT = str(tmp_path / "fdcanusb.can1.json")
    sheet = {"system": "fdcanusb", "components": {"fdcanusb.self": {}, "fdcanusb.can1": {}}, "attach": {"name": "usb:x"},
             "recorder": {"backends": [{"kind": "foxglove", "ws": WS, "layouts": {"can1": LAYOUT}}]}}
    plain = component_viewers.answers("usb:x", "can1", "unix:/tmp/x.sock", sheet)["foxglove"]
    assert "layoutId" not in plain["url"] and "layout_id" not in plain and LAYOUT in plain["note"]
    ids.write_text(json.dumps({LAYOUT: "uuid-can1"}))
    found = component_viewers.answers("usb:x", "can1", "unix:/tmp/x.sock", sheet)["foxglove"]
    assert found["layout_id"] == "uuid-can1" and found["url"].endswith("&layoutId=uuid-can1")


def test_addresses_from_a_nodes_fields():
    assert viewer_apps.ws_of({"ws": WS, "url": "https://app.foxglove.dev/~/view?x"}) == WS
    assert viewer_apps.ws_of({"url": "https://app.foxglove.dev/~/view?ds=foxglove-websocket&ds.url=ws%3A%2F%2F10.0.0.5%3A9000"}) == "ws://10.0.0.5:9000"
    assert viewer_apps.ws_of({"absent": "x"}) is None and viewer_apps.ws_of(None) is None
    assert viewer_apps.grpc_of({"grpc": GRPC, "url": "http://127.0.0.1:9090/"}) == GRPC
    assert viewer_apps.grpc_of({"url": "http://127.0.0.1:9090/?url=rerun%2Bhttp%3A%2F%2F127.0.0.1%3A9877%2Fproxy"}) == GRPC
    assert viewer_apps.grpc_of({"url": "http://127.0.0.1:9876/?entity=d405"}) is None
    assert viewer_apps.grpc_of({"url": "http://x/?url=javascript%3Aalert(1)"}) is None  # only a rerun+http(s) address is ever passed on


def test_a_components_rerun_answer_carries_its_grpc_address():
    sheet = {"system": "fdcanusb", "components": {"fdcanusb.self": {}, "fdcanusb.can1": {}}, "attach": {"name": "usb:x"},
             "recorder": {"backends": [{"kind": "rerun", "web": "http://127.0.0.1:9090/", "grpc": GRPC, "tabs": ["self (CAN bus)", "can1 (servo)"]},
                                       {"kind": "foxglove", "ws": WS, "layouts": {}}]}}
    found = component_viewers.answers("usb:x", "can1", "unix:/tmp/x.sock", sheet)
    assert found["rerun"]["grpc"] == GRPC and found["rerun"]["url"] == "http://127.0.0.1:9090/"


# ------------------------------------------------------------------------------------------- the press


class FakeHost:
    def __init__(self, node):
        self.nodes = {node["path"]: node}

    def node(self, path):
        found = self.nodes.get(path)
        return {"node": found} if found else None


ROW = "host/usb1/port-1-3/usb-1-3/can/1"
STREAMED = {"path": ROW, "rerun": {"url": "http://127.0.0.1:9090/", "grpc": GRPC, "live": True},
            "foxglove": {"url": "https://app.foxglove.dev/~/view?ds=foxglove-websocket&ds.url=ws%3A%2F%2F127.0.0.1%3A8765", "ws": WS, "live": True}}


def wait_lines(log, count, timeout_s=10.0):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if log.exists() and len(log.read_text().splitlines()) >= count:
            return [json.loads(line) for line in log.read_text().splitlines()]
        time.sleep(0.05)
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_foxglove_local_spawns_the_app_detached_on_the_rows_server(no_apps, monkeypatch):
    log = no_apps / "argv.jsonl"
    fake = stub(no_apps / "foxglove-studio", log)
    monkeypatch.setenv(viewer_apps.FOXGLOVE_ENV, str(fake))
    seen = []

    def popen(argv, **kwargs):
        seen.append((argv, kwargs))
        return subprocess.Popen(argv, **kwargs)

    answer, code = viewer_apps.open_local(FakeHost(STREAMED), ROW, "foxglove_local", popen=popen)
    assert code == 200 and answer["opened"] == "foxglove_local" and answer["argv"] == [str(fake), FOX_URI] and answer["pid"] > 0
    argv, kwargs = seen[0]
    assert argv == [str(fake), FOX_URI]
    assert kwargs["start_new_session"] is True
    assert kwargs["stdout"] is subprocess.DEVNULL and kwargs["stderr"] is subprocess.DEVNULL and kwargs["stdin"] is subprocess.DEVNULL
    assert wait_lines(log, 1) == [[FOX_URI]]  # the real stub ran, with exactly that argument


def test_foxglove_local_opens_on_the_rows_saved_layout(no_apps, monkeypatch):
    log = no_apps / "argv.jsonl"
    fake = stub(no_apps / "foxglove-studio", log)
    monkeypatch.setenv(viewer_apps.FOXGLOVE_ENV, str(fake))
    node = {**STREAMED, "foxglove": {**STREAMED["foxglove"], "layout_id": "uuid-can1"}}
    answer, code = viewer_apps.open_local(FakeHost(node), ROW, "foxglove_local")
    assert code == 200 and answer["argv"] == [str(fake), FOX_URI + "&layoutId=uuid-can1"]
    assert wait_lines(log, 1) == [[FOX_URI + "&layoutId=uuid-can1"]]


def test_rerun_local_is_rerun_opens_native_viewer_on_the_rows_grpc(no_apps, monkeypatch):
    log = no_apps / "argv.jsonl"
    fake = stub(no_apps / "rerun", log)
    monkeypatch.setenv(rerun_open.RERUN_ENV, str(fake))
    answer, code = viewer_apps.open_local(FakeHost(STREAMED), ROW, "rerun_local")
    assert code == 200 and answer["opened"] == "rerun_local" and answer["argv"] == [str(fake), "--connect", GRPC]
    assert wait_lines(log, 1) == [["--connect", GRPC]]


def test_refusals_say_why(no_apps, monkeypatch):
    host = FakeHost({"path": ROW, "rerun": {"url": "http://127.0.0.1:9876/?entity=d405"}, "foxglove": {"absent": "Not in the recorder's device list"}})
    answer, code = viewer_apps.open_local(host, ROW, "foxglove_local")
    assert code == 200 and answer["refused"] == "NoStream" and "device list" in answer["why"]
    answer, code = viewer_apps.open_local(host, ROW, "rerun_local")
    assert code == 200 and answer["refused"] == "NoStream" and "gRPC" in answer["why"]
    answer, code = viewer_apps.open_local(FakeHost(STREAMED), ROW, "foxglove_local")  # streamed, but no app here
    assert code == 200 and answer["refused"] == "NotInstalled" and "not installed" in answer["why"]
    assert viewer_apps.open_local(host, "nowhere", "foxglove_local")[1] == 404
    assert viewer_apps.open_local(host, ROW, "foxglove_web")[1] == 400  # the page opens web targets itself


# ------------------------------------------------------------------------------------------- the routes


@pytest.fixture(scope="module")
def server():
    host = make_host(fixture="F1", once=True)
    host.run_all_once()
    http = make_server(host, 0)
    serve_in_thread(http)
    yield host
    http.shutdown()
    http.server_close()


def call(host, path, body=None, *, page=True):
    headers = {"Content-Type": "application/json"}
    if page:
        headers.update({"X-IO-Diagnostics": "ui", "Sec-Fetch-Site": "same-origin"})
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(host.url.rstrip("/") + path, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_get_viewers_reports_installed_apps(server, no_apps):
    code, body = call(server, "/api/v1/viewers")
    assert code == 200 and set(body) >= {"foxglove_local", "rerun_local"}
    assert body["foxglove_local"]["available"] is False and body["foxglove_local"]["why"]


def test_the_open_route_is_page_only_and_takes_a_row_and_a_target(server, monkeypatch):
    pressed = []

    def open_local(host, path, target, **_):
        pressed.append((path, target))
        return {"opened": target, "path": path}, 200

    monkeypatch.setattr(viewer_apps, "open_local", open_local)
    code, body = call(server, "/api/v1/viewers/open", {"path": "host", "target": "foxglove_local"})
    assert code == 200 and body == {"opened": "foxglove_local", "path": "host"} and pressed == [("host", "foxglove_local")]
    assert call(server, "/api/v1/viewers/open", {"path": "host", "target": "foxglove_local"}, page=False)[0] == 403
    assert call(server, "/api/v1/viewers/open", {"path": "host"})[0] == 400
    assert call(server, "/api/v1/viewers/open", {"target": "rerun_local"})[0] == 400
