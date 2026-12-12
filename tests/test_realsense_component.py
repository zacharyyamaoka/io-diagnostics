"""A plugged USB RealSense is read through its like_keras deployment, the way an OBSBOT and an fdcanusb are (PEP 0016).

2026-12-11, the device-connectivity watcher, after the real D405 (usb:8086:0b5b:130523071221) launched: "your realsense_rgbd
declaration claims every USB D4xx id, reading through the device's like_keras deployment (driver_realsense:from_device);
intel_rgbd keeps only the non-USB, networked RealSense matches ... If any USB RealSense would otherwise end up with no row (no
deployment running), make sure its row says why, not nothing." driver_realsense's diagnostics claims only USB (describe:
``usb 8086:0b*``), and the rack's D435s moved to the arm mini PC on 12-04, so intel_rgbd is left with no match: it is off.

- ``plugins.d/realsense_rgbd.toml`` is a component declaration whose matches are driver_realsense's robot-driver.toml;
- no other enabled shipped declaration claims a USB RealSense (one row per camera, no duplicate intel_rgbd row);
- with no deployment answering, the row says so and how to start one; RobotDx starts nothing;
- the Command tab's probe console stays on the camera's row;
- a camera's frames are written without Pillow too (robot_components' env has none): PNG from the stdlib.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import zlib

import pytest
from test_host_support import ROOT, usb_device

from io_diagnostics.plugins import SUBSCRIBER, load_plugin

SHIPPED = ROOT / "plugins.d" / "realsense_rgbd.toml"
REGISTRY = "/home/bam/driver_realsense/robot-driver.toml"


def subscriber():
    spec = importlib.util.spec_from_file_location("component_subscriber", SUBSCRIBER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def realsense(port: str = "6-2", pid: str = "0b5b", serial: str = "130523071221", model: str = "405") -> dict:
    return {**usb_device(port, "8086", pid, serial, label=f"Intel(R) RealSense(TM) Depth Camera {model}"),
            "vendor": "Intel(R) RealSense(TM) Depth Camera 405", "product": f"Intel(R) RealSense(TM) Depth Camera {model}"}


def needs_registry():
    from pathlib import Path

    if not Path(REGISTRY).exists():
        pytest.skip(f"driver_realsense's registry entry is not on this machine ({REGISTRY})")


# ---------------------------------------------------------------------------------------------------- the declaration


def test_the_shipped_realsense_declaration_reads_through_the_devices_deployment():
    needs_registry()
    spec, notes = load_plugin(SHIPPED)
    assert notes == [] and spec.enabled and spec.via == "like_keras" and spec.owner_layout
    table = json.loads(spec.command[spec.command.index(str(SUBSCRIBER)) + 2])
    assert table["owner"] == "driver_realsense:from_device" and table["contract"] == "camera/rgbd" and table.get("parts", []) == []
    assert not any("driver_realsense.diagnostics" in word for word in spec.command), "the retired direct path is back"


@pytest.mark.parametrize(("pid", "model"), [("0b5b", "405"), ("0b07", "435"), ("0b3a", "435i")])
def test_it_claims_every_usb_d4xx_from_the_drivers_registry(pid, model):
    needs_registry()
    spec, _ = load_plugin(SHIPPED)
    assert spec.accepts(realsense(pid=pid, model=model))
    assert not spec.accepts({**realsense(), "vendor": "Someone", "product": "A webcam"}), "the registry's strings, not ids alone"


def test_no_other_enabled_declaration_claims_a_usb_realsense():
    needs_registry()
    claimers = []
    for path in sorted((ROOT / "plugins.d").glob("*.toml")):
        try:
            spec, _ = load_plugin(path)
        except Exception:  # noqa: BLE001  a declaration this machine cannot load claims nothing here
            continue
        if spec.enabled and spec.accepts(realsense()):
            claimers.append(spec.name)
    assert claimers == ["realsense_rgbd"], f"one row per camera: {claimers}"


def test_intel_rgbd_is_off_and_says_why():
    text = (ROOT / "plugins.d" / "intel_rgbd.toml").read_text()
    spec, _ = load_plugin(ROOT / "plugins.d" / "intel_rgbd.toml")
    assert not spec.enabled
    assert "realsense_rgbd" in text and "non-USB" in text


def test_the_probe_console_stays_on_the_cameras_row():
    needs_registry()
    spec, _ = load_plugin(SHIPPED)
    assert (spec.console.panel, spec.console.verbs, spec.console.syntax, spec.console.serial_from) == (
        "probe", "realsense", "rs_probe", "identity")


# ---------------------------------------------------------------------------------------------------- no deployment: the row says why


def test_with_no_deployment_the_row_says_why_and_how_to_start_one(tmp_path, monkeypatch):
    pytest.importorskip("robot_drivers")
    pytest.importorskip("robot_components")  # robot_drivers.component, which reading a deployment imports
    (tmp_path / "run" / "like_keras").mkdir(parents=True)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    module = subscriber()
    table = {"plugin": "realsense_rgbd", "contract": "camera/rgbd", "owner": "driver_realsense:from_device",
             "owner_hint": "/home/bam/robot_drivers/.venv/bin/lk start {key}"}
    lines = module.owner_lines(table, realsense(), source="realsense_rgbd", period_s=10.0, wait_s=0.5)
    status = lines[0]
    assert status["level"] == "unknown" and status["code"] == "NoOwner", status
    assert "usb:8086:0b5b:130523071221" in status["message"] and "lk start usb:8086:0b5b:130523071221" in status["message"]
    # WHY (Zach, relayed 2026-12-11): no "owner" in anything a person reads; a device runs as a like_keras deployment
    assert "owner" not in status["message"].lower(), status["message"]
    assert "no like_keras deployment running at" in status["message"] and "(start it: " in status["message"], status["message"]
    assert list((tmp_path / "run" / "like_keras").iterdir()) == [], "RobotDx started a deployment"


# ---------------------------------------------------------------------------------------------------- frames without Pillow


def test_a_frame_is_a_stdlib_png_where_pillow_is_missing(tmp_path, monkeypatch):
    import numpy as np

    monkeypatch.setitem(sys.modules, "PIL", None)  # robot_components' env: import PIL raises ImportError
    rgb = np.zeros((2, 3, 3), np.uint8)
    rgb[0, 0] = (255, 0, 0)
    record = subscriber().write_frame(tmp_path, "color", rgb, stamp=1.0, seq=1, path="")
    assert (record["file"], record["format"], record["width"], record["height"]) == ("color.png", "png", 3, 2)
    data = (tmp_path / "color.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    idat = data[data.index(b"IDAT") + 4:data.index(b"IEND") - 8]
    rows = zlib.decompress(idat)
    assert rows[0] == 0 and tuple(rows[1:4]) == (255, 0, 0) and len(rows) == 2 * (1 + 3 * 3)


def test_a_wide_stdlib_png_preview_is_strided_under_1280_px(tmp_path, monkeypatch):
    import numpy as np

    monkeypatch.setitem(sys.modules, "PIL", None)
    record = subscriber().write_frame(tmp_path, "image", np.zeros((1080, 1920, 3), np.uint8), stamp=1.0, seq=1, path="")
    assert (record["width"], record["height"]) == (960, 540)


def test_the_shipped_hint_starts_the_device_with_lk():
    needs_registry()
    spec, _ = load_plugin(SHIPPED)
    table = json.loads(spec.command[spec.command.index(str(SUBSCRIBER)) + 2])
    assert table["owner_hint"].split()[-2:] == ["start", "{key}"] and table["owner_hint"].split()[0].endswith("/lk")


def test_an_attached_rows_status_says_deployment_not_owner(monkeypatch):
    pytest.importorskip("robot_drivers")
    pytest.importorskip("robot_components")
    module = subscriber()
    monkeypatch.setattr(module, "read_owner", lambda table, device, wait_s: ([], "unix:/run/x.sock"))
    status = module.owner_lines({"plugin": "realsense_rgbd", "contract": "camera/rgbd", "owner": "a:b"}, realsense(),
                                source="realsense_rgbd", period_s=10.0, wait_s=0.5)[0]
    assert status["level"] == "ok" and "owner" not in status["message"].lower(), status["message"]
    assert "like_keras deployment" in status["message"]
