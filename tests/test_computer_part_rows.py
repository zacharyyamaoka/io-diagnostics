"""The Computer's sub-parts are rows under it, hidden by default, and one physical thing is one row (PEP 0010).

Zach, 2026-12-10: "can you please like make the GPU, CPU, etc show up as a device under the computer? They can be hidden by
default". The computer plugin (driver_computer) reports each part ``via`` the Computer, like a wired motor is ``via`` its board.
Where the OS skeleton already has a row for the same hardware (the GPU's PCI function, the NVMe drive's controller, the NIC
behind a network interface), the part takes that row's place in the connection tree and the OS row folds into it as its
``part_of``: one row, the part's page, the OS facts one click away. The drawing is tests/test_computer_part_rows.js.

    uv run --frozen --project /home/bam/io-diagnostics --group dev pytest -q tests/test_computer_part_rows.py
"""

from __future__ import annotations

import json
import sys
import textwrap

from test_host_support import FakeOs, SetClock, host_dict

from io_diagnostics.host import Host

ROOT_BUS = "host/pci-0000-00"
GPU_OS, NVME_OS, NIC_OS, SATA_OS = (f"{ROOT_BUS}/pci-0000-{bdf}" for bdf in ("01-00.0", "02-00.0", "06-00.0", "0e-00.0"))


def pci(bdf: str, label: str, class_code: str, ids: str, *, net: tuple[str, ...] = (), sysfs: str = "") -> dict:
    return {"bus": "pci", "id": f"pci:{bdf}", "path": f"pci-{bdf}", "label": label, "vendor": "maker", "product": label, "serial": None,
            "parent": "pci:0000:00", "attrs": {"kind": "device", "bdf": bdf, "class_code": class_code, "net": list(net),
                                               "sysfs": sysfs or f"/nonexistent/{bdf}", "hardware_id": f"pci:{ids}@{bdf}"}}


def skeleton(tmp_path) -> list[dict]:
    nvme_dir = tmp_path / "sys" / "0000:02:00.0"
    (nvme_dir / "nvme" / "nvme0" / "nvme0n1").mkdir(parents=True)
    root_bus = {"bus": "pci", "id": "pci:0000:00", "path": "pci-0000-00", "label": "PCI root bus 0000:00", "vendor": None, "product": None,
                "serial": None, "parent": "host", "attrs": {"kind": "bus"}}
    netdev = {"bus": "net", "id": "net:enp6s0", "path": "enp6s0", "label": "enp6s0", "vendor": None, "product": None, "serial": None,
              "parent": "pci:0000:06:00.0", "attrs": {"kind": "device", "ifname": "enp6s0", "hardware_id": "net:d8:5e:d3:e7:49:d4"}}
    return [host_dict(), root_bus,
            pci("0000:01:00.0", "AD103 [GeForce RTX 4080 SUPER]", "030000", "10de:2702:1458:4140"),
            pci("0000:02:00.0", "Non-Volatile memory controller", "010802", "126f:2268:126f:2268", sysfs=str(nvme_dir)),
            pci("0000:06:00.0", "RTL8111/8168 Gigabit Ethernet Controller", "020000", "10ec:8168:1458:e000", net=("enp6s0",)),
            netdev,
            pci("0000:0e:00.0", "600 Series Chipset SATA Controller", "010601", "1022:43f6:1b21:1062")]


PARTS = [("cpu-0", "AMD Ryzen 9 7900X", "cpu:0", "cpu"), ("memory-0", "Memory", "memory:0", "memory"),
         ("gpu-0000-01-00-0", "NVIDIA GeForce RTX 4080 SUPER", "pci:0000:01:00.0", "gpu"),
         ("disk-nvme0n1", "FIKWOT FN960 4TB (nvme0n1)", "block:nvme0n1", "disk"), ("disk-sda", "ST12000NT001 (sda)", "block:sda", "disk"),
         ("net-enp6s0", "enp6s0", "net:enp6s0", "network_interface")]

PLUGIN = textwrap.dedent('''
    import json, sys
    PARTS = json.loads(sys.argv[1])
    verb = next(word for word in sys.argv[2:] if word in ("describe", "diagnose"))
    line = lambda **r: print(json.dumps({"schema": "diagnostics-record/0", **r}))
    if verb == "describe":
        print(json.dumps({"name": "computer", "schema": "diagnostics-record/0", "matches": ["host"], "actions": [], "contract": "compute",
                          "pages": {key: {"schema": "contract-page/0", "title": key, "sections": []} for *_, key in PARTS}}))
    else:
        for path, name, address, page in PARTS:
            line(record="entity", path=path, name=name, kind="part", via="", hardware_id=address, identity={"model": name})
            line(record="status", path=path, name=f"{name}: Reading", level="ok", message="read", expected_period_s=10)
            line(record="reading", path=path, page=page, expected_period_s=10, value={"name": name})
''')


def host_with_computer(tmp_path) -> Host:
    script = tmp_path / "computer_parts.py"
    script.write_text(PLUGIN)
    directory = tmp_path / "plugins.d"
    directory.mkdir()
    (directory / "computer.toml").write_text(
        f'name = "computer"\ncommand = ["{sys.executable}", "{script}", {json.dumps(json.dumps(PARTS))}]\n'
        'timeout_s = 10\nperiod_s = 10\nmatches = ["host"]\n')
    host = Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(skeleton(tmp_path), hostname="bam-GPU"))
    host.run_all_once()
    return host


def nodes_of(tree: dict) -> dict[str, dict]:
    found, stack = {}, [tree]
    while stack:
        node = stack.pop()
        found[node["path"]] = node
        stack.extend(node["children"])
    return found


def test_each_part_without_an_os_row_is_a_row_under_the_computer_hidden_by_default(tmp_path):
    nodes = nodes_of(host_with_computer(tmp_path).state()["tree"])
    for part in ("cpu-0", "memory-0", "disk-sda"):
        node = nodes[f"host/{part}"]
        assert (node["parent"], node["edge"]) == ("host", "via"), f"{part} is a row under the Computer, not folded into its page"
        assert node["default_hidden"] is True, f"{part} is hidden by default"
    assert nodes["host"]["default_hidden"] is False and nodes[NIC_OS]["default_hidden"] is False


def test_a_part_with_an_os_row_takes_that_row_and_the_os_row_folds_into_it(tmp_path):
    """One physical thing = one row: the GPU part sits where the PCI function was and the PCI function is its part_of (the OS
    facts one click away); likewise the NVMe drive and its controller, and the network interface and its NIC."""

    nodes = nodes_of(host_with_computer(tmp_path).state()["tree"])
    for part, os_row in (("gpu-0000-01-00-0", GPU_OS), ("disk-nvme0n1", NVME_OS), ("net-enp6s0", NIC_OS)):
        node = nodes[f"host/{part}"]
        assert (node["parent"], node["edge"]) == (ROOT_BUS, "via"), f"{part} takes {os_row}'s place in the connection tree"
        assert (nodes[os_row]["parent"], nodes[os_row]["edge"]) == (f"host/{part}", "part_of"), f"{os_row} folds into {part}"
        assert node["default_hidden"] is True
    # the root bus lists each of them once, in the OS row's place (bus order), the SATA controller untouched beside them
    assert [child["path"] for child in nodes[ROOT_BUS]["children"]] == [
        "host/gpu-0000-01-00-0", "host/disk-nvme0n1", "host/net-enp6s0", SATA_OS]
    assert nodes[f"{NIC_OS}/enp6s0"]["parent"] == NIC_OS, "the interface stays under its NIC"


def test_a_folded_os_row_says_which_part_diagnoses_it_not_no_driver_diagnostics(tmp_path):
    """WHY (handoff 2026-12-10, left item): the GPU's own PCI function read "no driver diagnostics" while the GPU part above it
    is exactly that diagnosis. A folded OS row is claimed by its part, and its line names the part."""

    nodes = nodes_of(host_with_computer(tmp_path).state()["tree"])
    for part, os_row in (("gpu-0000-01-00-0", GPU_OS), ("disk-nvme0n1", NVME_OS), ("net-enp6s0", NIC_OS)):
        message = nodes[os_row]["message"]
        assert "no driver diagnostics" not in message, f"{os_row}: {message}"
        assert f"diagnosed as {nodes[f'host/{part}']['name']}" in message, f"{os_row}: {message}"
        assert nodes[os_row]["claimed"] is True, os_row
    # a physical OS row no part or plugin claims keeps saying so
    assert "no driver diagnostics" in nodes[SATA_OS]["message"]


def test_the_part_row_opens_the_parts_own_page(tmp_path):
    host = host_with_computer(tmp_path)
    assert host.node("host/gpu-0000-01-00-0")["contract_page"]["id"] == "gpu"
    assert host.node("host/net-enp6s0")["contract_page"]["id"] == "network_interface"


def test_a_part_whose_address_names_no_os_row_stays_under_the_computer(tmp_path):
    """An address that matches nothing (a GPU at a slot the skeleton lacks) never steals a row: the part stays a row of its own."""

    global PARTS
    saved = PARTS
    PARTS = [*saved, ("gpu-0000-09-00-0", "second GPU", "pci:0000:09:00.0", "gpu")]
    try:
        nodes = nodes_of(host_with_computer(tmp_path).state()["tree"])
    finally:
        PARTS = saved
    assert (nodes["host/gpu-0000-09-00-0"]["parent"], nodes["host/gpu-0000-09-00-0"]["edge"]) == ("host", "via")


if __name__ == "__main__":
    # the drawing test's input: this scene's /api/v1/state, written to argv[1] (tests/fixtures/computer-part-rows-state.json)
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as scratch:
        state = host_with_computer(Path(scratch)).state()
    Path(sys.argv[1]).write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
