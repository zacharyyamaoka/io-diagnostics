"""The host's support for a plugin that matches THE host (the Computer): matching, the host row, ownership, the links line.

The computer plugin itself moved to /home/bam/driver_computer on 2026-12-10 (robot_models COMPUTE; its own tests, FakeProbe and
the real read-only runs, are driver_computer's tests/test_plugin_*.py). These tests run the stdlib fixture plugin
(test_host_support CASES, ``hot_computer``) and never touch hardware.
"""

from __future__ import annotations

import os
from pathlib import Path

from test_host_support import ROOT, SetClock, FakeOs, host_dict, make_host, standard_skeleton, usb_bus, usb_device, write_plugin

from contract.record import ERROR, OK, WARN
from io_diagnostics.host import Host
from io_diagnostics.plugins import load_plugins, match_devices, parse_match
from io_diagnostics.tree import HOST_PATH, PortHistory, os_statuses


def test_the_declaration_runs_the_driver_package_on_the_host():
    """plugins.d/computer.toml is driver_computer's own declaration (robotdx/computer.toml), as the other drivers' are."""

    specs, problems = load_plugins(ROOT / "plugins.d")
    spec = next(spec for spec in specs if spec.name == "computer")
    assert spec.enabled and spec.period_s == 10 and [match.text() for match in spec.matches] == ["host:*"]
    assert spec.cwd == Path("/home/bam/driver_computer") and "driver_computer.diagnostics" in spec.command
    assert not [problem for problem in problems if problem.startswith("computer.toml")]
    # IO_DIAG_DRIVER_COMPUTER: compare with a driver checkout under review (a branch), as tests/test_contract_pages.js runs it
    driver = Path(os.environ.get("IO_DIAG_DRIVER_COMPUTER", "/home/bam/driver_computer")) / "robotdx" / "computer.toml"
    if driver.exists():
        def body(path: Path) -> list[str]:
            return [line for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]

        assert body(ROOT / "plugins.d" / "computer.toml") == body(driver)


# ----- host support: a plugin that matches THE host ----------------------------------------------------------------
def test_host_match_sees_only_the_host_and_device_globs_never_see_it():
    host = {**host_dict(), "functions": []}
    device = usb_device("9-1", "1234", "abcd", "SER")
    assert parse_match("host").accepts(host) and parse_match("host:rig").accepts(host) and not parse_match("host:other").accepts(host)
    assert not parse_match("host").accepts(device)
    assert not parse_match("usb:*:*").accepts(host) and not parse_match("by-id:*").accepts(host)
    assert parse_match({"bus": "host"}).text() == "host:*"


def test_the_computer_plugin_attaches_to_the_host_row(tmp_path):
    host = make_host(tmp_path, standard_skeleton(), [("computer", "hot_computer", ["host"])])
    host.run_all_once()
    assert [job.device_path for job in host.jobs.values()] == [HOST_PATH]
    state = host.state()
    assert state["tree"]["path"] == HOST_PATH and state["tree"]["own"]["level"] == ERROR
    assert state["tree"]["message"] == "CPU Tctl 99 °C: Critical Temperature"
    detail = host.node(HOST_PATH)
    names = {check["name"] for check in detail["checks"]}
    assert {"rig: Temperature CPU (k10temp)", "rig: RAM Information", "computer: plugin run", "rig: USB/PCIe links"} <= names
    assert state["summary"]["attention"][0]["path"] == HOST_PATH and state["summary"]["devices"] == 0


def test_a_failed_computer_never_swallows_the_problems_below_it(tmp_path):
    """summarize collapses problems under a failed ancestor; the Computer's own ERROR must stay one cause beside them."""

    skeleton = standard_skeleton(usb_device("9-1", "1234", "abcd", "SER"))
    host = make_host(tmp_path, skeleton, [("computer", "hot_computer", ["host"]), ("spider", "spider", ["usb:1234:abcd"])])
    host.run_all_once()
    state = host.state()
    causes = [item["path"] for item in state["summary"]["attention"]]
    assert HOST_PATH in causes and any(path.endswith("/leg3") for path in causes), causes
    assert state["summary"]["level"] == ERROR and state["summary"]["counts"] == {"error": 2, "warn": 1}
    leg = next(path for path in causes if path.endswith("/leg3"))
    assert host.node(leg)["node"]["knock_on_of"] is None


def test_without_a_computer_plugin_the_host_stays_a_grouping_row(tmp_path):
    host = make_host(tmp_path, standard_skeleton(usb_device("9-1", "1234", "abcd", "SER")), [("spider", "spider", ["usb:1234:abcd"])])
    host.run_all_once()
    tree = host.state()["tree"]
    assert tree["own"]["level"] is None and tree["level"] == ERROR and host.node(HOST_PATH)["checks"] == []


def test_a_host_job_owns_the_host_row_only(tmp_path):
    host = make_host(tmp_path, standard_skeleton(usb_device("9-1", "1234", "abcd", "SER")), [("computer", "hot_computer", ["host"])])
    host.run_all_once()
    device_path = host.layer.device_paths["usb:9-1"]
    assert host._owning_job(HOST_PATH, host.view().merged.entities[HOST_PATH]).spec.name == "computer"
    assert host._owning_job(device_path, host.view().merged.entities[device_path]) is None


def _links(host: Host) -> object:
    return next(status for status in host.view().merged.statuses if status.name.endswith(": USB/PCIe links"))


def test_links_summary_names_unhappy_links_and_counts_each_once(tmp_path):
    camera = usb_device("9-2", "8086", "0b5b", "CAM", label="RealSense D405")
    camera["attrs"].update(speed_mbps=480, usb_version=" 3.20")
    pci = {"bus": "pci", "id": "pci:0000:01:00.0", "path": "pci-0000-01-00.0", "label": "Frame grabber", "vendor": None,
           "product": None, "serial": None, "parent": "host",
           "attrs": {"kind": "device", "link": {"width": 1, "max_width": 4, "speed": "8 GT/s", "max_speed": "8 GT/s"},
                     "link_narrower_than_max": True, "driver": "x"}}
    skeleton = [host_dict(), usb_bus(9), usb_device("9-1", "1234", "abcd", "SER"), camera, pci]
    host = make_host(tmp_path, skeleton, [("computer", "hot_computer", ["host"])])
    host.run_all_once()
    links = _links(host)
    assert links.level == WARN and links.code == "UsbLinkDowngraded"  # nobody else says the D405 runs at USB 2
    assert links.message.startswith("2 USB ports · 1 PCIe link · 2 unhappy: Frame grabber: trained narrower")
    assert "RealSense D405 on 9-2: a USB 3.20 device linked at USB 2 high-speed · 480 Mb/s" in links.message
    assert dict((m.key, m.value) for m in links.measurements) == {"usb ports": 2, "pcie links": 1, "unhappy links": 2}
    # a flapping port reports on its own row: the Computer's line names it but stays OK
    host2 = make_host(tmp_path / "b", [host_dict(), usb_bus(9), usb_device("9-1", "1234", "abcd", "SER")],
                      [("computer", "hot_computer", ["host"])])
    host2.refresh()
    host2.usb.history["9-1"] = PortHistory(enumerations=4)
    host2.os_records = os_statuses(host2.layer, host2.usb.history, 1000.0, {"usb:9-1"})
    flapping = _links(host2)
    assert flapping.level == OK and "Port 9-1: 4 enumerations in the last hour (flapping)" in flapping.message
    assert flapping.message.endswith("(each counted on its own row)")


def test_no_links_line_without_a_plugin_on_the_host(tmp_path):
    host = make_host(tmp_path, standard_skeleton(usb_device("9-1", "1234", "abcd", "SER")), [])
    host.refresh()
    assert not [status for status in host.view().merged.statuses if status.name.endswith(": USB/PCIe links")]


def test_a_skeleton_without_a_host_node_still_has_a_matchable_host(tmp_path):
    directory = tmp_path / "plugins.d"
    write_plugin(directory, "computer", "hot_computer", ["host"])
    host = Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs([usb_bus(9)], hostname="bare"))
    host.run_all_once()
    assert host.state()["tree"]["own"]["level"] == ERROR
    specs, _ = load_plugins(directory)
    assert [device["id"] for _spec, device in match_devices(specs, host.layer.matchables())] == ["host"]
