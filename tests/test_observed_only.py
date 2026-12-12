"""The default tree is only what is plugged in and answering right now (Zach, 2026-12-11: "forget anything about robot description
... I literally just want the most basic thing, which is just like plug in the devices, and I just want to see them, communicating,
connected back to me" and "I definitely want to get rid of all that expected stuff. We just want to show what is actually plugged in
at the moment.").

The rack of tests/test_host_setup.py, a restart later: fdcanusb 272813EF is on USB with CAN 1 and 14 answering (CAN 15 answered
before the restart and is silent now), one D405 is on USB; the rig file still expects fdcanusb 0607623A and the second D405, a
plugin's describe expects an adapter that was never plugged in, and the ledger remembers every board of the last session.

Off by default (``show_expected`` False): no rig row, no composite, no "expected, not on USB" line, no remembered or silent row, no
count in the header for any of them, and the drivers are not told what to expect. The ruler: the same rack with ``show_expected`` on
draws all of them, so the assertions below can fail. Fakes only: a stdlib plugin subprocess and skeleton dicts.
"""

from __future__ import annotations

import functools

import pytest
import test_host_setup
from test_host_setup import A, B, CAM1_USB, CAM2_SDK, NOW, RACK, Rack, adapter, camera
from test_host_support import standard_skeleton

from io_diagnostics import roster as roster_module
from io_diagnostics.host import Host
from io_diagnostics.tree import HOST_PATH

ALL_ANSWER = {**RACK, A: {**RACK[A], "answer": [1, 14, 15], "silent": []}}
NOW_QUIET = {**RACK, A: {**RACK[A], "answer": [1, 14], "silent": []}}  # CAN 15 stopped answering; nothing tells the driver to expect it
NEVER_PLUGGED = {"hardware_id": "usb:0483:5740:DEADBEEF", "name": "fdcanusb DEADBEEF", "source": "rack_inventory"}
HERE_NOW = (adapter("9-5", A), camera("9-6", CAM1_USB))  # 0607623A and the second D405 are not on USB
EXPECTATION_CODES = ("ExpectedAbsent", "RetiredDevice", "ExpectedBoardsSilent", "NotHeard")


def rack_after_restart(tmp_path, monkeypatch, *, show_expected: bool) -> Rack:
    ledger = tmp_path / "state" / roster_module.LEDGER_FILE
    Rack(tmp_path / "before", rack=ALL_ANSWER, ledger_file=ledger)  # the last session heard every board
    monkeypatch.setattr(test_host_setup, "Host", functools.partial(Host, show_expected=show_expected))
    return Rack(tmp_path / "after", rack=NOW_QUIET, devices=HERE_NOW, describe_expected=[NEVER_PLUGGED], ledger_file=ledger,
                at=NOW + 3600)


def nodes(tree: dict) -> list[dict]:
    out, stack = [], [tree]
    while stack:
        node = stack.pop()
        out.append(node)
        stack.extend(node["children"])
    return out


def checks_everywhere(host: Host) -> list[dict]:
    return [check for path in host.view().merged.entities for check in host.node(path)["checks"]]


def test_the_default_tree_holds_only_what_is_plugged_in_and_answering(tmp_path, monkeypatch):
    rack = rack_after_restart(tmp_path, monkeypatch, show_expected=False)
    host, state = rack.host, rack.state()
    drawn = nodes(state["tree"])
    os_rows = set(host.view().layer.entities)
    # every row is the OS's own (on USB / PCI now) or something a driver heard from this session
    unobserved = [(node["path"], node["kind"], (node["presence"] or {}).get("state"))
                  for node in drawn if node["path"] not in os_rows and (node["presence"] or {}).get("state") not in ("heard", "live")]
    assert unobserved == []
    assert not [node["path"] for node in drawn if node["kind"] in ("rig", "composite")]
    assert not [node["path"] for node in drawn if (node["presence"] or {}).get("state") == "stale"]
    # what IS here is drawn: the adapter, the boards that answer now, the camera
    a_path = rack.path_of(A)
    paths = {node["path"] for node in drawn}
    assert {a_path, f"{a_path}/can/1", f"{a_path}/can/14", rack.path_of(CAM1_USB)} <= paths
    assert f"{a_path}/can/15" not in paths  # remembered from the last session, silent now
    # nothing about what is not here, on any row; and the header counts no problem for it
    assert [check["name"] for check in checks_everywhere(host) if check["code"] in EXPECTATION_CODES or check["name"] == "Recently seen"] == []
    assert state["summary"]["counts"] == {}, state["summary"]
    assert state["expected_setup"]["rigs"] == [] and state["composition"]["composites"] == []
    # the drivers are not told what to expect, so they never report an expected board as missing
    assert not any(rack.logged().values()), rack.logged()  # the host's empty IO_DIAGNOSTICS_EXPECTED: nothing expected


def test_the_ruler_the_same_rack_with_the_expected_setup_on_draws_all_of_it(tmp_path, monkeypatch):
    rack = rack_after_restart(tmp_path, monkeypatch, show_expected=True)
    state = rack.state()
    drawn = nodes(state["tree"])
    assert [node["kind"] for node in drawn if node["kind"] == "rig"] == ["rig"]
    assert f"{rack.path_of(A)}/can/15" in {node["path"] for node in drawn}
    codes = {check["code"] for check in checks_everywhere(rack.host)}
    assert {"ExpectedAbsent", "NotHeard"} <= codes
    assert state["summary"]["counts"].get("warn") and state["summary"]["counts"].get("stale")
    assert any(f'"rig": "1-DOF test rack"' in (expected or "") for expected in rack.logged().values())


def test_the_expected_setup_comes_and_goes_with_the_setting_without_a_restart(tmp_path, monkeypatch):
    rack = rack_after_restart(tmp_path, monkeypatch, show_expected=False)
    host = rack.host
    assert host.settings_json()["show_expected"] is False
    host.set_settings({"show_expected": True})
    assert host.settings_json()["show_expected"] is True
    host.refresh()
    assert [node["name"].split(" · ")[0] for node in nodes(host.state()["tree"]) if node["kind"] == "rig"] == ["1-DOF test rack"]
    host.set_settings({"show_expected": False})
    host.refresh()
    assert not [node for node in nodes(host.state()["tree"]) if node["kind"] == "rig"]
    with pytest.raises(ValueError):
        host.set_settings({"show_expected": "yes"})


def test_a_device_unplugged_at_runtime_goes_and_one_plugged_in_comes_without_a_restart(tmp_path, monkeypatch):
    rack = rack_after_restart(tmp_path, monkeypatch, show_expected=False)
    host = rack.host
    camera_path = rack.path_of(CAM1_USB)
    host.os.devices = standard_skeleton(adapter("9-5", A))  # the D405 is pulled
    host.refresh()
    assert camera_path not in {node["path"] for node in nodes(host.state()["tree"])}
    host.os.devices = standard_skeleton(*HERE_NOW, adapter("9-3", B))  # it is back, and 0607623A is plugged in
    host.run_all_once()
    paths = {node["path"] for node in nodes(host.state()["tree"])}
    assert camera_path in paths and rack.path_of(B) in paths
    assert f"{rack.path_of(B)}/can/11" in paths  # its boards answer: drawn
    assert host.state()["summary"]["counts"] == {}
    assert CAM2_SDK not in str(host.state()["tree"])  # the second D405 is still not here, and nothing says it should be
