"""Every row's type icon says exactly what it is (Zach, 2026-12-10: "we should at a glance clearly see exactly what each type
is"; picks in docs/type_icons.py), and the computer stays a computer whatever its plugin hints."""

import re
from pathlib import Path

from io_diagnostics import tree
from io_diagnostics.tree import device_icon

ROOT = Path(__file__).resolve().parents[1]


def pci(label, class_code, **attrs):
    return {"bus": "pci", "label": label, "attrs": {"kind": "other", "class_code": class_code, **attrs}}


def test_pci_functions_are_typed_by_class_code():
    rows = {"RTX 4080": pci("AD103", "030000"), "iGPU": pci("Raphael", "038000"), "HD Audio": pci("Audio", "040300"),
            "NVMe": pci("Non-Volatile memory controller", "010802"), "SATA": pci("SATA", "010601"),
            "Realtek": pci("RTL8111", "020000"), "MT7922": pci("MT7922 802.11ax Wireless Network Adapter", "028000"),
            "xHCI": pci("USB controller", "0c0330"), "SMBus": pci("FCH SMBus Controller", "0c0500"), "IOMMU": pci("IOMMU", "080600")}
    assert {name: device_icon(row) for name, row in rows.items()} == {
        "RTX 4080": "gpu", "iGPU": "gpu", "HD Audio": "audio", "NVMe": "storage", "SATA": "storage", "Realtek": "ethernet",
        "MT7922": "wifi", "xHCI": "usb", "SMBus": "controller", "IOMMU": "controller"}


def test_usb_keyboard_and_mouse_are_not_one_generic_input_icon():
    usb = lambda label, kind: {"bus": "usb", "label": label, "attrs": {"kind": kind}}
    assert [device_icon(usb("DURGOD Taurus K320", "hid")), device_icon(usb("G203 LIGHTSYNC Gaming Mouse", "hid")),
            device_icon(usb("ITE Device", "hid"))] == ["keyboard", "mouse", "hid"]


def test_the_host_row_keeps_its_computer_icon_against_a_plugin_hint():
    source = (ROOT / "io_diagnostics" / "tree.py").read_text()
    assert "relative_path in cache.icons and path != HOST_PATH" in source


def test_every_api_icon_is_drawn_by_the_tree_and_picked_in_the_catalog():
    v6 = (ROOT / "io_diagnostics" / "web" / "tree" / "v6.js").read_text()
    drawn = set(re.findall(r"^    (\w+): '", v6[v6.index("const TYPE_ICONS = {"):], re.M))
    assert set(tree.ICONS) <= drawn


def test_a_component_row_draws_its_contracts_icon():
    """moteus boards reach RobotDx only through their like_keras component (PEP 0012): the servo contract still draws the
    servo-controller icon, not the generic chip every node got."""

    import importlib.util
    spec = importlib.util.spec_from_file_location("component_subscriber", ROOT / "plugins" / "component_subscriber.py")
    subscriber = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(subscriber)
    icon = lambda contract: subscriber.records_for("can/11", "CAN 11", contract, {}, {}, source="t", period_s=1.0,
                                                   address="unix:x")[0].get("icon")
    assert [icon("servo"), icon("camera/rgbd"), icon("")] == ["servo", "camera", None]


def test_applying_a_pick_changes_only_that_type(tmp_path):
    """--picks once ran past an entry carrying `was=` and rewrote the NEXT types' picks (2026-12-11: adapter/servo/joint
    picks landed on CAN bus and camera). Applying one type's pick must leave every other entry byte for byte."""

    import importlib.util
    import shutil
    spec = importlib.util.spec_from_file_location("build_type_icons", ROOT / "docs" / "build_type_icons.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    (tmp_path / "docs").mkdir()
    shutil.copy(ROOT / "docs" / "type_icons.py", tmp_path / "docs" / "type_icons.py")
    build.ROOT = tmp_path
    before = (tmp_path / "docs" / "type_icons.py").read_text().splitlines()
    by_key = {icon.key: icon for icon in build.TYPES}
    for key in ("adapter", "joint", "camera"):  # two with was=, one without
        icon = by_key[key]
        other = next(ref for ref in icon.candidates if ref != icon.candidates[icon.pick])
        build.apply_picks(f"{key}={other}")
    after = (tmp_path / "docs" / "type_icons.py").read_text().splitlines()
    changed = {line.split('"')[1] for old, line in zip(before, after) if old != line and line.lstrip().startswith("IconType(")}
    assert changed == {"adapter", "joint", "camera"} and len(before) == len(after)
    assert "\n".join(after).count('was="') == "\n".join(before).count('was="')
