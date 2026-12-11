"""A plugged OBSBOT-family USB camera is read through its like_keras owner, the way an fdcanusb is (PEP 0016).

2026-12-11, the device-connectivity watcher: the real EMEET PIXY read "no driver diagnostics" and the Tiny 4K "DORA CRITICAL - no
dora node", though both cameras' owners (robot_drivers' launcher running ``driver_obsbot:from_device``) answered on their sockets.
RobotDx still read the OBSBOT through its retired diagnostics subprocess and the local dora check. Now:

- ``plugins.d/obsbot_ptz_camera.toml`` is a component declaration: its matches are driver_obsbot's robot-driver.toml (the Tiny 4K
  and the PIXY), it attaches to the device's owner, and the Command tab's gimbal console stays on the row;
- driver_obsbot is a component driver, so its diagnostics subprocess is refused, while the obsbot-net LAN door (the mini PC's
  camera, plugins.d/obsbot_door.toml) still loads;
- the local dora check no longer hangs on the USB camera's row;
- the launcher's default owner (one component, named ``part``) is the device row itself, and a camera's optical frame
  (``<name>_optical``) never becomes its title.
"""

from __future__ import annotations

import importlib.util
import json

import pytest
from test_host_support import ROOT, usb_device

from io_diagnostics.plugins import COMPONENT_DRIVERS, PluginConfigError, SUBSCRIBER, load_plugin

SHIPPED = ROOT / "plugins.d" / "obsbot_ptz_camera.toml"


def subscriber():
    spec = importlib.util.spec_from_file_location("component_subscriber", SUBSCRIBER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tiny_4k(port: str = "1-2") -> dict:
    return {**usb_device(port, "3564", "fef4", "", label="OBSBOT Tiny 4K"), "vendor": "Remo Tech Co., Ltd.",
            "product": "OBSBOT Tiny 4K"}


def pixy(port: str = "5-1") -> dict:
    return {**usb_device(port, "328f", "00c0", "A260306000500384", label="EMEET PIXY"), "vendor": "EMEET", "product": "EMEET PIXY"}


# ---------------------------------------------------------------------------------------------------- the declaration


def test_the_shipped_obsbot_declaration_attaches_to_the_cameras_owner():
    spec, notes = load_plugin(SHIPPED)
    assert notes == [] and spec.enabled and spec.via == "like_keras" and spec.owner_layout
    table = json.loads(spec.command[spec.command.index(str(SUBSCRIBER)) + 2])
    assert table["owner"] == "driver_obsbot:from_device" and table["contract"] == "camera/rgb" and table.get("parts", []) == []
    assert not any("driver_obsbot.diagnostics" in word for word in spec.command), "the retired subprocess is back"


def test_its_matches_are_the_drivers_registry_the_tiny_4k_and_the_pixy():
    spec, _ = load_plugin(SHIPPED)
    assert spec.accepts(tiny_4k()) and spec.accepts(pixy())
    assert not spec.accepts({**tiny_4k(), "vendor": "Someone", "product": "Another camera"}), "the registry's strings, not the ids alone"
    assert not any(match.kind == "host" for match in spec.matches), "the camera, never the computer, is the device"


def test_the_gimbal_console_stays_on_the_cameras_row():
    spec, _ = load_plugin(SHIPPED)
    assert (spec.console.panel, spec.console.verbs, spec.console.syntax, spec.console.serial_from) == (
        "gimbal", "obsbot", "obsbot_agent", "device")


def test_driver_obsbots_diagnostics_subprocess_is_refused_but_the_lan_door_loads(tmp_path):
    assert COMPONENT_DRIVERS.get("driver_obsbot") == "camera/rgb"
    path = tmp_path / "obsbot.toml"
    path.write_text('name = "obsbot_ptz_camera"\nmatches = ["usb:3564:fef4"]\n'
                    'command = ["uv", "run", "--project", "/home/bam/driver_obsbot", "python", "-m", "driver_obsbot.diagnostics"]\n')
    with pytest.raises(PluginConfigError, match="like_keras component"):
        load_plugin(path)
    door, _ = load_plugin(ROOT / "plugins.d" / "obsbot_door.toml")  # the mini PC's camera: obsbot-net, not this driver's subprocess
    assert door.kind == "driver" and door.via == "subprocess"


def test_the_local_dora_check_no_longer_hangs_on_the_usb_cameras_row():
    spec, _ = load_plugin(ROOT / "plugins.d" / "dora_obsbot.toml")
    assert not (spec.enabled and spec.attach), "a USB camera's row is its owner's; dora is the mini PC's path (obsbot_door)"


# ---------------------------------------------------------------------------------------------------- the rows


def test_the_launchers_one_component_owner_is_the_device_row():
    module = subscriber()
    sheet = {"system": "owner", "exposed": {"part__current_state": "owner.part.current_state"},
             "components": {"owner.part": {"impl": "robot_components.hardware:CameraComponent"}}}
    rows = module.owner_rows(sheet, {"CameraComponent": "camera/rgb"})
    assert [row["path"] for row in rows] == [""]
    assert rows[0]["contract"] == "camera/rgb" and rows[0]["ports"] == {"state": "part__current_state"}


def test_an_owner_with_children_keeps_them_as_rows():
    module = subscriber()
    sheet = {"system": "fdcanusb", "exposed": {}, "components": {"fdcanusb.self": {"impl": "x:CanBusComponent"},
                                                                 "fdcanusb.can11": {"impl": "x:ServoComponent"}}}
    assert [row["path"] for row in module.owner_rows(sheet, {})] == ["", "can11"]


def test_a_cameras_optical_frame_never_becomes_its_title():
    module = subscriber()
    image = {"header": {"frame_id": "OBSBOT Tiny 4K_optical"}, "encoding": "bgr8", "width": 0, "height": 0}  # the idle frame, plain
    settings = {"header": {"frame_id": "OBSBOT Tiny 4K"}, "frame_rate": 30.0}
    assert module.label_of(image, "part", settings) == "OBSBOT Tiny 4K"
    assert module.label_of(image, "part") == "OBSBOT Tiny 4K"  # no settings yet: the frame's sensor
    assert module.label_of({"header": {"frame_id": "fdcanusb"}}, "x") == "fdcanusb"  # any other frame is the part's name
