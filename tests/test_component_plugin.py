"""RobotDx reaches a part only through its like_keras component (Zach, 2026-12-11: "from now on robotdx should only communicate to
component via like keras component"). docs/component-plugins.md, docs/peps/0012.

Two halves:

- the declaration rules, stdlib only: ``kind = "component"`` becomes the host's own subscriber (plugins/component_subscriber.py) with
  ``via = "like_keras"``; a ``kind = "driver"`` that runs a component-having driver's diagnostics (driver_moteus) is refused with the
  fix named; a part names exactly one of ``driver`` / ``attach``;
- end to end, the SHIPPED plugins.d/moteus_servo.toml through a real Host: the subscriber runs robot_drivers.component(
  MoteusServoPart(..., backend="firmware_twin")) (robot_components.ServoComponent) in a like_keras deployment, subscribes to its
  exposed ports over the attach socket, and the board's node answers with the SERVO page, its ServoState and ServoConfig, and the
  component's own diagnostics verdict. Nothing opens a serial port or a CAN adapter. Skipped only where the component's env (uv,
  robot_components, driver_moteus checkouts) is not on the machine.

Oracle for the values: driver_moteus' firmware twin at rest on its shipped r4.11 CAN 11 image reads position 0, 30 degC, 24 V, no
fault, and settings max_velocity 500 rev/s (3141.59 rad/s), watchdog 0.1 s: tests/test_d3_like_keras.py's twin, read directly
through the component's update() in this lane before this test existed.
"""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

import pytest
from test_host_support import ROOT, FakeOs, SetClock, standard_skeleton

from io_diagnostics.host import Host
from io_diagnostics.plugins import COMPONENT_DRIVERS, PluginConfigError, SUBSCRIBER, load_plugin

SHIPPED = ROOT / "tests" / "fixtures" / "plugins-component" / "moteus_twin.toml"  # PEP 0012's twin declaration; the shipped one reads real adapters through their owner (PEP 0016)
PART = '[[component.parts]]\nentity = "can/11"\ndriver = "driver_moteus.part:MoteusServoPart"\nargs_list = ["hinge"]\n'


def declare(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "plugin.toml"
    path.write_text(text)
    return path


# ---------------------------------------------------------------------------------------------------- the declaration


def test_a_component_declaration_runs_the_hosts_subscriber_over_like_keras():
    spec, notes = load_plugin(SHIPPED)
    assert notes == [] and spec.kind == "driver" and spec.via == "like_keras" and spec.enabled
    cut = spec.command.index(str(SUBSCRIBER))
    table = json.loads(spec.command[cut + 2])
    assert spec.command[cut + 1] == "--component" and table["contract"] == "servo" and table["plugin"] == "moteus_servo"
    assert [part["driver"] for part in table["parts"]] == ["driver_moteus.part:MoteusServoPart"]
    # WHY pinned: the shipped parts are the firmware twin; a real board is a word in this file, never a default
    assert all(part["args"]["backend"] == "firmware_twin" for part in table["parts"])
    assert not any("driver_moteus.diagnostics" in word for word in spec.command), "the retired subprocess is back"
    assert spec.console is not None and spec.console.backend == "firmware_twin"


def test_the_retired_subprocess_of_a_component_driver_is_refused_naming_the_fix(tmp_path):
    assert "driver_moteus" in COMPONENT_DRIVERS
    path = declare(tmp_path, 'name = "moteus_servo"\nmatches = ["usb:0483:5740"]\n'
                             'command = ["uv", "run", "--project", "/home/bam/driver_moteus", "python", "-m", "driver_moteus.diagnostics"]\n')
    with pytest.raises(PluginConfigError) as refused:
        load_plugin(path)
    assert "like_keras component" in str(refused.value) and 'kind = "component"' in str(refused.value)


def test_a_driver_without_a_component_keeps_its_subprocess(tmp_path):
    spec, _ = load_plugin(declare(tmp_path, 'name = "cam"\nmatches = ["usb:8086:0b07"]\n'
                                            'command = ["uv", "run", "python", "-m", "driver_realsense.diagnostics"]\n'))
    assert spec.via == "subprocess" and spec.kind == "driver"


@pytest.mark.parametrize("bad, said", [
    ('kind = "component"\n', "[component] table"),
    ('kind = "component"\n[component]\ncontract = "servo"\n', "[[component.parts]]"),
    ('kind = "component"\n[component]\ncontract = "servo"\n[[component.parts]]\nentity = "a"\n', "exactly one of driver"),
    ('kind = "component"\n[component]\ncontract = "servo"\n[[component.parts]]\nentity = "a"\ndriver = "m:X"\nattach = "unix:/x"\n',
     "exactly one of driver"),
    ('[component]\ncontract = "servo"\n' + PART, 'needs kind = "component"'),
])
def test_a_bad_component_declaration_is_refused(tmp_path, bad, said):
    with pytest.raises(PluginConfigError) as refused:
        load_plugin(declare(tmp_path, f'name = "x"\nmatches = ["host"]\ncommand = ["python"]\n{bad}'))
    assert said in str(refused.value)


# ---------------------------------------------------------------------------------------------------- end to end


def component_env_missing() -> str:
    for path in ("/home/bam/robot_components", "/home/bam/driver_moteus/src/driver_moteus"):
        if not Path(path).is_dir():
            return f"{path} is not on this machine"
    return "" if shutil.which("uv") else "no uv"


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    if why := component_env_missing():
        pytest.skip(f"the component's env: {why}")
    directory = tmp_path_factory.mktemp("plugins.d")
    shutil.copy(SHIPPED, directory / SHIPPED.name)
    running = Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton()))
    running.run_all_once()
    return running


def test_the_board_row_comes_from_the_components_ports(host):
    node = host.node("host/can/11")
    checks = {check["name"]: check for check in node["checks"]}
    status = checks["CAN 11 · can11_hinge: component"]
    assert status["level"] == "ok" and status["source"] == "moteus_servo"
    assert "diagnostics" in status["message"] and "like_keras component ports at unix:" in json.dumps(status)
    assert not [check for check in node["checks"] if check["level"] == "error"], node["checks"]


def test_the_board_answers_with_the_servo_page_filled_from_the_twin(host):
    page = host.node("host/can/11")["contract_page"]
    assert page["id"] == "servo" and page["page"]["title"] == "Servo" and page["problem"] == ""
    assert [section["title"] for section in page["page"]["sections"]] == ["State", "Command", "Settings"]
    state, settings = page["value"], page["sources"]["settings"]
    assert state["name"] == ["can11_hinge"] and state["position"] == [0.0] and state["fault"] == [0]
    assert state["temperature"] == [30.0] and state["voltage"] == [24.0] and state["seq"] >= 1
    assert math.isclose(settings["max_velocity"], 500 * 2 * math.pi) and math.isclose(settings["watchdog_timeout"], 0.1, rel_tol=1e-6)


def test_every_state_and_settings_field_on_the_page_fills(host):
    """D4's bar: every tab FILLS (no panel field the page names is empty), judged by the subscriber's own checker."""

    import importlib.util

    spec = importlib.util.spec_from_file_location("component_subscriber", SUBSCRIBER)
    subscriber = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(subscriber)
    page = host.node("host/can/11")["contract_page"]
    assert subscriber.empty_fields(page["page"], {"value": page["value"], "sources": page["sources"]}) == []
    # the checker can say no: a reading without settings leaves the Settings form empty
    assert subscriber.empty_fields(page["page"], {"value": page["value"]}) == ["Settings / Settings: no settings at all"]


def test_the_plugins_api_says_how_the_host_reaches_it(host):
    listed = {plugin["name"]: plugin for plugin in host.plugins()["plugins"]}
    assert listed["moteus_servo"]["via"] == "like_keras" and listed["moteus_servo"]["kind"] == "driver"


def test_every_entity_the_subscriber_writes_has_one_parent_edge():
    """2026-12-11: every subscriber entity said ``via: "like_keras"`` beside its ``part_of``, so the host row carried "2 contract
    problems (entity host/can: has both via and part_of; an entity has one parent edge)". How a part is reached is the
    component status's ``via`` value, never the tree's parent edge."""

    import importlib.util

    from contract.record import from_dict, validate

    spec = importlib.util.spec_from_file_location("component_subscriber", SUBSCRIBER)
    subscriber = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(subscriber)
    lines = [*subscriber.diagnose({"plugin": "moteus_servo", "contract": "servo", "groups": {"can": "CAN bus"}, "parts": []}),
             *subscriber.records_for("can/11", "CAN 11", "servo", {}, {}, source="moteus_servo", period_s=10.0, address="unix:x",
                                     parent="can"),
             *subscriber.error_lines("can/12", "CAN 12", "NoComponent", "none", source="moteus_servo", period_s=10.0, parent="can")]
    entities = [line for line in lines if line["record"] == "entity"]
    assert len(entities) == 3
    for line in entities:
        assert validate(from_dict(line)) == [], line
    assert [line.get("part_of") for line in entities] == [None, "can", "can"]


# ---------------------------------------------------------------------------------------------------- the owner (PEP 0016)
FAKE_OWNER_DIR = ROOT / "tests" / "fixtures" / "plugins-component"


def owner_declaration(directory: Path) -> Path:
    """The shipped real-adapter declaration with its owner swapped for the stand-in (fake_owner.py: an ideal bus and two
    ideal servos), so the whole plug-in story runs on a fake machine with nothing opened."""

    text = (ROOT / "plugins.d" / "moteus_servo.toml").read_text()
    text = text.replace('owner = "driver_moteus_owner:adapter_deployment"', 'owner = "fake_owner:adapter_deployment"')
    text = text.replace('env = { PYTHONPATH = "/home/bam/driver_moteus/src" }', f'env = {{ PYTHONPATH = "{FAKE_OWNER_DIR}" }}')
    path = directory / "moteus_servo.toml"
    path.write_text(text)
    return path


KEY = "usb:1209:2323:272813EF@1-3"


@pytest.fixture(scope="module")
def plugged(tmp_path_factory):
    """Zach, 2026-12-11: "when I plug in a canfd ... it sees the USb plug in. then it can almost say like found it in the registery
    and assigned this driver to it ... then I would expect it to come up in the tree ... and when I click on it then it gets its own
    page". The owner is started HERE, as its systemd unit will be: RobotDx only attaches ("robot DX baseically should just attach")."""

    if why := component_env_missing():
        pytest.skip(f"the component's env: {why}")
    import os
    import subprocess

    from test_host_support import usb_device

    runtime = tmp_path_factory.mktemp("run")
    (runtime / "like_keras").mkdir()
    env = {**os.environ, "XDG_RUNTIME_DIR": str(runtime), "PYTHONPATH": str(FAKE_OWNER_DIR)}
    env.pop("VIRTUAL_ENV", None)
    owner = subprocess.Popen(["uv", "run", "--quiet", "--project", "/home/bam/robot_components", "python", "-u",
                              str(FAKE_OWNER_DIR / "fake_owner.py"), "272813EF", KEY],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env, cwd="/home/bam/robot_components")
    try:
        assert owner.stdout.readline().strip() == "ready", "the stand-in owner did not start"
        directory = tmp_path_factory.mktemp("plugins.d")
        owner_declaration(directory)
        adapter = fdcanusb_device()
        saved = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = str(runtime)  # the subscriber the host runs looks for the owner socket here
        try:
            running = Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton(adapter)))
            running.run_all_once()
        finally:
            if saved is None:
                os.environ.pop("XDG_RUNTIME_DIR", None)
            else:
                os.environ["XDG_RUNTIME_DIR"] = saved
        yield running
    finally:
        owner.stdin.close()
        owner.wait(timeout=30)


def fdcanusb_device(port: str = "1-3", serial: str = "272813EF") -> dict:
    """A plugged fdcanusb as io_facts sees one: its USB ids and the strings mjbots' firmware reports."""

    from test_host_support import usb_device

    return {**usb_device(port, "1209", "2323", serial, label="fdcanusb"), "vendor": "mjbots"}


def adapter_path(host) -> str:
    return next(path for path, entity in host.view().merged.entities.items() if entity.hardware_id == "usb:1209:2323:272813EF")


def test_the_shipped_declaration_matches_every_fdcanusb_and_names_the_drivers_owner():
    spec, notes = load_plugin(ROOT / "plugins.d" / "moteus_servo.toml")
    assert notes == [] and spec.enabled and spec.via == "like_keras"
    table = json.loads(spec.command[spec.command.index(str(SUBSCRIBER)) + 2])
    assert table["owner"] == "driver_moteus_owner:adapter_deployment" and table.get("parts", []) == []
    assert all(match.manufacturer == "mjbots" and match.product == "fdcanusb" for match in spec.matches), spec.matches
    fdcanusb = {"bus": "usb", "vendor": "mjbots", "product": "fdcanusb"}
    assert spec.accepts({**fdcanusb, "attrs": {"vid": "1209", "pid": "2323", "port": "1-3"}})
    assert spec.accepts({**fdcanusb, "attrs": {"vid": "0483", "pid": "5740", "port": "1-7"}})
    # WHY the strings (driver_moteus' robot-driver.toml, read through the registry): 0483:5740 is also ST's generic virtual COM port
    assert not spec.accepts({"bus": "usb", "vendor": "STMicroelectronics", "product": "STM32 Virtual ComPort",
                             "attrs": {"vid": "0483", "pid": "5740", "port": "1-9"}})
    assert not any(match.kind == "host" for match in spec.matches), "the adapter, never the computer, is the device"


def test_plugging_in_says_which_driver_the_registry_gave_it(plugged):
    path = adapter_path(plugged)
    matched = [event for event in plugged.plugin_events if event.code == "DriverMatched" and event.path == path]
    assert len(matched) == 1, plugged.plugin_events
    assert "driver moteus_servo" in matched[0].message and "usb:1209:2323" in matched[0].message


def test_each_board_hangs_directly_under_the_adapter(plugged):
    """Zach, 2026-12-11: "the bus doesn't really exist as a device. the only devices are the canfdadpater and the FOC things"."""

    merged, path = plugged.view().merged, adapter_path(plugged)
    boards = sorted(child for child in merged.children[path] if child.startswith(f"{path}/can"))
    assert boards == [f"{path}/can11", f"{path}/can12"], merged.children[path]
    for board in boards:
        assert merged.parent[board] == path and merged.edge[board] == "via"
    assert [merged.entities[board].name for board in boards] == ["CAN 11", "CAN 12"]
    assert not [p for p, entity in merged.entities.items() if p.startswith(path + "/") and entity.kind == "bus"], \
        "a bus is not a device: no row of its own"
    assert merged.entities[path].name != "CAN-FD bus" and merged.entities[path].hardware_id == "usb:1209:2323:272813EF"


def test_each_row_opens_its_own_page_filled_from_the_owners_ports(plugged):
    path = adapter_path(plugged)
    board = plugged.node(f"{path}/can11")
    assert board["contract_page"]["id"] == "servo" and board["contract_page"]["problem"] == ""
    assert board["contract_page"]["value"]["name"] == ["CAN 11"]
    adapter = plugged.node(path)
    assert adapter["contract_page"]["id"] == "can_bus" and adapter["contract_page"]["value"]["state"] == "active"
    for node in (board, adapter):
        assert not [check for check in node["checks"] if check["level"] == "error"], node["checks"]
    owner = {check["name"]: check for check in adapter["checks"]}["moteus_servo: owner"]
    assert owner["level"] == "ok" and "3 components" in owner["message"], owner


def test_without_an_owner_the_adapter_says_claimed_and_robotdx_starts_nothing(tmp_path, monkeypatch):
    if why := component_env_missing():
        pytest.skip(f"the component's env: {why}")
    from test_host_support import usb_device

    (tmp_path / "run" / "like_keras").mkdir(parents=True)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    directory = tmp_path / "plugins.d"
    directory.mkdir()
    owner_declaration(directory)
    adapter = fdcanusb_device()
    host = Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton(adapter)))
    host.run_all_once()
    path = adapter_path(host)
    owner = {check["name"]: check for check in host.node(path)["checks"]}["moteus_servo: owner"]
    assert owner["level"] == "unknown" and owner["code"] == "NoOwner" and "claimed by moteus_servo" in owner["message"], owner
    assert list((tmp_path / "run" / "like_keras").iterdir()) == [], "RobotDx started an owner"
    assert not [child for child in host.view().merged.children[path] if "/can" in child]


def test_no_contract_problems_anywhere(plugged):
    assert "contract problem" not in json.dumps(plugged.node("host")["node"]["own"])


def test_the_shipped_owner_declaration_says_its_layout_is_complete():
    spec, _ = load_plugin(ROOT / "plugins.d" / "moteus_servo.toml")
    twin, _ = load_plugin(SHIPPED)
    assert spec.owner_layout and not twin.owner_layout


def test_an_rgbd_components_depth_port_joins_its_colour_into_the_frame_the_page_reads():
    """2026-12-11 (robot_drivers' D4 on a RealSense twin): robot_components' RgbdCameraComponent splits its RgbdFrame into
    ``current_state`` (colour) and ``depth``, while the camera/rgbd page reads ``color`` and ``depth``; RobotDx subscribed to
    the colour alone and the page's Stream panels stayed empty. Read beside it, ``depth`` joins the two back."""

    import importlib.util

    import numpy as np
    from robot_msgs.sensor import Image

    spec = importlib.util.spec_from_file_location("component_subscriber", SUBSCRIBER)
    subscriber = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(subscriber)
    color = Image(data=np.zeros((4, 5, 3), np.uint8), encoding="rgb8")
    depth = Image(data=np.ones((4, 5), np.float32), encoding="32FC1")

    def reading(got):
        lines = subscriber.records_for("cam", "cam", "camera/rgbd", got, {}, source="t", period_s=1.0, address="unix:x")
        return next(line for line in lines if line["record"] == "reading")["value"]

    joined = reading({"state": color, "depth": depth})
    assert joined["color"]["encoding"] == "rgb8" and joined["depth"]["encoding"] == "32FC1"
    assert reading({"state": color})["encoding"] == "rgb8"  # a colour camera's state is its Image, as before


def _subscriber():
    import importlib.util

    spec = importlib.util.spec_from_file_location("component_subscriber", SUBSCRIBER)
    subscriber = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(subscriber)
    return subscriber


@pytest.mark.parametrize(("contract", "streams"), [("camera/rgbd", ["color", "depth"]), ("camera/rgb", ["image"]), ("servo", [])])
def test_a_camera_owner_declares_its_frame_streams_and_a_query_watch(contract, streams):
    """2026-12-11 (the real D405 launch): a plug-in owner is idle, so a camera page's pixels come from a watch that runs only while
    the page beats. A camera owner's describe declares the Stream panels' names on the device row (the owner's lone component); anything else, none."""

    pytest.importorskip("robot_drivers")
    described = _subscriber().describe({"plugin": "p", "contract": contract, "owner": "drv:from_device"})
    got = [stream["name"] for item in described.get("streams", []) for stream in item["streams"] if item["path"] == ""]
    assert got == streams
    # every component declares a query watch (2026-12-11, docs/peps/0025): a camera's streams its pictures, a servo its state
    assert described["watch"]["danger"] == "query"


def test_a_watch_frame_is_written_whole_and_described_by_its_record(tmp_path):
    import numpy as np
    from PIL import Image as PilImage

    subscriber = _subscriber()
    depth = np.linspace(0.2, 2.0, 30, dtype=np.float32).reshape(5, 6)
    depth[0, 0] = 0.0
    picture = subscriber.depth_picture(depth)
    assert picture.shape == (5, 6, 3) and picture.dtype == np.uint8 and picture[0, 0].tolist() == [0, 0, 0]  # no data: black
    assert picture[1, 0].tolist() != picture[4, 5].tolist()  # near and far differ
    record = subscriber.write_frame(tmp_path, "depth", picture, stamp=12.5, seq=3, path="part")
    assert record == {"schema": "diagnostics-record/0", "record": "frame", "path": "part", "stream": "depth", "file": "depth.jpg",
                      "format": "jpeg", "width": 6, "height": 5, "stamp": 12.5, "seq": 3}
    assert PilImage.open(tmp_path / "depth.jpg").size == (6, 5)
    assert [path.name for path in tmp_path.iterdir()] == ["depth.jpg"]  # the temporary name was renamed over, none left


def test_a_watch_draws_bgr8_and_mono8_colour_as_rgb():
    import numpy as np
    from robot_msgs.sensor import Image

    subscriber = _subscriber()
    bgr = np.zeros((2, 3, 3), np.uint8)
    bgr[..., 0] = 200  # blue in bgr8
    assert subscriber.color_picture(Image(data=bgr, encoding="bgr8"))[0, 0].tolist() == [0, 0, 200]
    assert subscriber.color_picture(Image(data=bgr, encoding="rgb8"))[0, 0].tolist() == [200, 0, 0]
    mono = np.full((2, 3), 7, np.uint8)
    assert subscriber.color_picture(Image(data=mono, encoding="mono8")).shape == (2, 3, 3)


@pytest.mark.parametrize("contract", ["camera/rgb", "camera/rgbd"])
def test_every_stream_panel_of_a_camera_page_finds_a_declared_stream(contract):
    """2026-12-11: the PIXY's and Tiny 4K's pages read "no frame" because the watch named camera/rgb's stream ``color`` while its
    page's panel (field "", show "image") looks for ``image``. The rule is detail/contract-page.js streamPanel's: a stream named
    the panel's field (else "image"), or its show."""

    pytest.importorskip("robot_drivers")
    subscriber = _subscriber()
    described = subscriber.describe({"plugin": "p", "contract": contract, "owner": "drv:from_device"})
    names = {stream["name"] for item in described["streams"] for stream in item["streams"]}
    page = described["pages"][contract]
    panels = [panel for section in page["sections"] for panel in section["panels"] if panel["kind"] == "stream"]
    assert panels
    for panel in panels:
        assert (panel.get("field") or "image") in names or panel.get("show") in names, (panel, names)


def test_a_colour_cameras_snapshot_needs_no_depth_port(monkeypatch):
    """2026-12-11, the live Tiny 4K: the watch asked for a ``depth`` port its camera/rgb component does not have ("exposes no port
    'depth'"), and no picture came. A snapshot subscribes to what the deployment exposes; depth is optional."""

    from collections import deque
    from types import SimpleNamespace

    subscriber = _subscriber()

    class Answer(Exception):
        pass

    class Client:
        def __init__(self):
            self.news, self.subscribed, self.request = deque(), [], None

        def port(self, name, direction):
            if name == "depth":
                raise Answer(f"exposes no port {name!r}")
            return f"self__{name}"

        def subscribe(self, names):
            self.subscribed = list(names)

        def pump(self, seconds, early=False):
            if self.request is not None and not self.news:
                self.news.append((0, "self__response", SimpleNamespace(request_id=self.request.request_id, status="done")))
                self.news.append((0, "self__current_state", "frame"))
                self.request = None

        def write(self, name, value):
            self.request = value

        def close(self):
            pass

    client = Client()
    monkeypatch.setattr(subscriber, "_client", lambda address, who, timeout_s: (SimpleNamespace(Answer=Answer), client))
    response, colour, depth = subscriber.snapshot("unix:x", who="t", timeout_s=2.0)
    assert response.status == "done" and colour == "frame" and depth is None
    assert "self__depth" not in client.subscribed



# ---------------------------------------------------------------------------------------------------- applies (docs/peps/0023)


def _subscriber():
    import importlib.util

    spec = importlib.util.spec_from_file_location("component_subscriber", SUBSCRIBER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_components_current_config_becomes_config_records_with_its_declared_tiers():
    """robot_components publishes each field's tier in current_config.header.meta["apply"] (live / restart / fixed); the subscriber
    turns every field into a read-only config record whose `applies` is that tier (fixed = it changes only with a restart)."""

    settings = {"max_velocity": 50.0, "frame_rate": 30, "gains": {"kp": 4.0}, "pins": [1],
                "header": {"stamp": 0.0, "meta": {"apply": json.dumps({"max_velocity": "live", "frame_rate": "restart", "gains": "fixed"})}}}
    lines = {line["key"]: line for line in _subscriber().config_lines("can/11", settings, source="s")}
    assert set(lines) == {"max_velocity", "frame_rate", "gains.kp", "pins"}  # the header is not a setting; nested fields are dotted
    assert lines["max_velocity"]["applies"] == "live" and lines["frame_rate"]["applies"] == "restart" and lines["gains.kp"]["applies"] == "restart"
    assert "applies" not in lines["pins"] and lines["pins"]["value"] == 1  # undeclared: absent, which the host reads as live
    assert all(line["record"] == "config" and not line.get("writable") for line in lines.values())


def test_the_twins_settings_reach_the_node_as_config_rows_with_the_tier_the_component_declares(host):
    rows = {row["key"]: row for row in host.node("host/can/11")["config"]}
    assert {"max_effort", "max_velocity", "watchdog_timeout"} <= set(rows)
    assert all(row["applies"] == "live" for row in rows.values())  # ServoComponent declares every field live today
    assert math.isclose(rows["max_velocity"]["value"], 500 * 2 * math.pi)


def test_a_watch_streams_every_new_frameset_and_keeps_the_viewer_window_open(monkeypatch):
    """2026-12-11 (stream latency, Zach: "like looking inside of a Foxglove viewer"): the watch subscribes ONCE, asks identify
    again every renew_s (each ask keeps the part's viewer window open) and hands on each NEW frameset, colour and depth each on
    its own, never one it already drew; the idle 0 x 0 frame is no picture."""

    from collections import deque
    from types import SimpleNamespace

    import numpy as np

    subscriber = _subscriber()

    def image(seq):
        size = (2, 3) if seq else (0, 0)
        return SimpleNamespace(data=np.zeros(size, np.float32), header=SimpleNamespace(stamp=1.0, meta={"snapshot_seq": str(seq)} if seq else {}))

    script = [[("current_state", image(0))], [("current_state", image(1)), ("depth", image(1))], [("current_state", image(1))],
              [("current_state", image(2)), ("current_state", image(3)), ("depth", image(3))], []]

    class Client:
        def __init__(self):
            self.news, self.subscribed, self.requests, self.pumps = deque(), [], [], 0

        def port(self, name, direction):
            if name == "compressed":  # this fake part has no camera-encoded port: its frames ride current_state
                raise Exception(name)
            return f"self__{name}"

        def subscribe(self, names):
            self.subscribed = list(names)

        def pump(self, seconds, early=False):
            if self.pumps < len(script):
                self.news.extend((0, f"self__{name}", value) for name, value in script[self.pumps])
            self.pumps += 1

        def write(self, name, value):
            self.requests.append(value.verb)

        def close(self):
            pass

    client = Client()
    monkeypatch.setattr(subscriber, "_client", lambda address, who, timeout_s: (SimpleNamespace(Answer=Exception), client))
    monkeypatch.setattr(subscriber, "CONFIG_WAIT_S", 0.0)  # this fake part sends no current_config: the viewer window at once
    drawn = []
    subscriber.view("unix:x", who="t", emit=lambda color, depth: drawn.append(("c", color.header.meta["snapshot_seq"]) if color is not None
                                                                          else ("d", depth.header.meta["snapshot_seq"])),
                    status=lambda *a: drawn.append(("status", a)), renew_s=0.0, until=lambda: client.pumps >= len(script) + 1)
    assert drawn == [("c", "1"), ("d", "1"), ("c", "3"), ("d", "3")]  # frameset 2 arrived behind 3 and was skipped
    assert client.requests and set(client.requests) == {"identify"} and len(client.requests) >= len(script)
    assert sorted(client.subscribed) == ["self__current_config", "self__current_state", "self__depth", "self__response"]


def test_a_watch_reads_the_cameras_own_jpeg_when_the_part_offers_it(tmp_path, monkeypatch):
    """2026-12-11 (docs/peps/0025, the live OBSBOT / PIXY): a part with a ``compressed`` port (robot_components CameraComponent,
    robot_msgs CompressedImage) is read there instead of current_state's decoded 6 MB frame, and its JPEG is written as is: no
    decode, no re-encode; its size comes from the JPEG's own header."""

    from collections import deque
    from types import SimpleNamespace

    import numpy as np

    pil = pytest.importorskip("PIL.Image")
    import io

    buffer = io.BytesIO()
    pil.new("RGB", (64, 36), (200, 10, 10)).save(buffer, "JPEG")
    jpeg = buffer.getvalue()
    subscriber = _subscriber()
    assert subscriber.jpeg_size(jpeg) == (64, 36)
    frame = SimpleNamespace(data=np.frombuffer(jpeg, np.uint8), format="jpeg", header=SimpleNamespace(stamp=1797000000.25, meta={"frame_number": "7"}))

    class Client:
        def __init__(self):
            self.news, self.subscribed, self.pumps = deque(), [], 0

        def port(self, name, direction):
            if name == "depth":
                raise Exception(name)
            return f"self__{name}"

        def subscribe(self, names):
            self.subscribed = list(names)

        def pump(self, seconds, early=False):
            if self.pumps == 0:
                self.news.append((0, "self__compressed", frame))
            self.pumps += 1

        def write(self, name, value):
            pass

        def close(self):
            pass

    client = Client()
    monkeypatch.setattr(subscriber, "_client", lambda address, who, timeout_s: (SimpleNamespace(Answer=Exception), client))
    monkeypatch.setattr(subscriber, "CONFIG_WAIT_S", 0.0)
    got = []
    subscriber.view("unix:x", who="t", emit=lambda color, depth: got.append(color), status=lambda *a: None, renew_s=10.0,
                    until=lambda: client.pumps >= 2)
    assert "self__compressed" in client.subscribed and "self__current_state" not in client.subscribed
    [record] = subscriber.emit_frames(tmp_path, "camera/rgb", got[0], None, seq=1, path="")
    assert (tmp_path / "image.jpg").read_bytes() == jpeg
    assert (record["width"], record["height"], record["format"], record["stamp"]) == (64, 36, "jpeg", 1797000000.25)


def test_a_monotonic_stamp_becomes_the_host_epoch():
    """driver_moteus stamps ServoState with the monotonic clock; the page's latency subtracts it from its epoch clock."""

    import time
    from types import SimpleNamespace

    subscriber = _subscriber()
    now = time.monotonic()
    moved = subscriber.epoch_stamp(SimpleNamespace(header=SimpleNamespace(stamp=now - 0.05)))
    assert abs((time.time() - moved) - 0.05) < 0.02
    assert subscriber.epoch_stamp(SimpleNamespace(header=SimpleNamespace(stamp=1797000000.5))) == 1797000000.5
