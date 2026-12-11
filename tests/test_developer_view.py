"""The Developer view: the driver registry, which driver claims each device and how strongly, and who may and who does open
each /dev node, on a fake machine (tests/data/developer-fixture.json over the rack fixture). Passive: nothing opens a device.

    uv run --project /home/bam/io-diagnostics pytest /home/bam/io-diagnostics/tests/test_developer_view.py -q
"""

from __future__ import annotations

import builtins
import io
import json
import os
import socket
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from io_facts import dev_access, registry, skeleton  # noqa: E402
from io_diagnostics import developer  # noqa: E402

FIXTURE = ROOT / "tests" / "data" / "developer-fixture.json"
MOTEUS = Path("/home/bam/driver_moteus")
FDCANUSB = "usb:1-3"


@pytest.fixture(scope="module")
def machine(tmp_path_factory) -> Path:
    return skeleton.fake_root(FIXTURE, tmp_path_factory.mktemp("developer-machine"))


@pytest.fixture
def no_device_opens(monkeypatch):
    """Any open() of a /dev path fails the test (the fake root's own dev/ files included: a real one would be the device)."""

    def guard(real):
        def checked(file, *args, **kwargs):
            if isinstance(file, (str, bytes, os.PathLike)) and "/dev/" in os.fsdecode(file):
                raise AssertionError(f"the Developer view opened a device node: {os.fsdecode(file)}")
            return real(file, *args, **kwargs)

        return checked

    monkeypatch.setattr(builtins, "open", guard(builtins.open))
    monkeypatch.setattr(io, "open", guard(io.open))
    monkeypatch.setattr(os, "open", guard(os.open))


def registry_of(*drivers: tuple[str, list[str]], strings: dict | None = None) -> dict:
    """A registry read as io_facts.registry returns it from robot-driver.toml files: each driver's name and its
    ``[[driver.match]]`` entries (``strings``: ``{driver: {key: product}}``, the product string a match also checks)."""

    return {"state": "read", "drivers": [
        {"name": name, "project": f"/home/bam/{name}", "declaration": f"/home/bam/{name}/robot-driver.toml",
         "schema": "robot-driver/2", "part_types": [], "patterns": patterns,
         "matches": [{"key": key, "manufacturer": None, "product": (strings or {}).get(name, {}).get(key)} for key in patterns],
         "error": None} for name, patterns in drivers]}


MOTEUS_PATTERNS = ["usb:0483:5740", "usb:1209:2323", "can:pi3hat:1", "can:pi3hat:2"]
REALSENSE_PATTERNS = ["usb:8086:0b07", "usb:8086:0b5b", "usb:38e5:*", "eth:"]


def build(machine: Path, reg: dict, *, sockets_dir: Path | None = None) -> dict:
    devices = skeleton.skeleton(machine)
    return developer.build(devices, reg, root=machine, holders=developer.holders_under(machine),
                           sockets=developer.attach_sockets(sockets_dir) if sockets_dir else [])


def row(rows: list[dict], key: str, value) -> dict:
    found = [item for item in rows if item.get(key) == value]
    assert len(found) == 1, (key, value, [item.get(key) for item in rows])
    return found[0]


# ----- pattern keys: robot_msgs' address_key strings, matched in the stdlib host ----------------------------------
MATCH_CASES = [
    ("usb:0483:5740", "usb:0483:5740:272813EF@1-3", True),
    ("usb:0483:5740", "usb:0483:5741:272813EF@1-3", False),
    ("usb:38e5:*", "usb:38e5:0a01@2-1", True),
    ("usb:38e5:*", "usb:8086:0a01@2-1", False),
    ("usb:0483:5740:272813EF", "usb:0483:5740:12038DC8@1-7", False),
    ("usb:0483:5740:272813EF", "usb:0483:5740:272813EF@1-7", True),
    ("usb:0483:5740@1-3", "usb:0483:5740:272813EF@1-3", True),
    ("usb:0483:5740:272813EF", "usb:0483:5740@1-3", False),
    ("tty:/dev/ttyACM0", "tty:/dev/ttyACM0", True),
    ("net:", "net:can0", True),
    ("net:can0", "net:enp6s0", False),
    ("pci:", "pci:0000:01:00.0", True),
    ("can:pi3hat:1", "can:pi3hat:1/5", True),
    ("can:pi3hat:1", "usb:0483:5740@1-3", False),
    ("eth:", "eth:10.0.0.5:50051", True),
]


@pytest.mark.parametrize(("pattern", "found", "expected"), MATCH_CASES)
def test_a_pattern_key_matches_as_robot_msgs_matches_does(pattern, found, expected):
    assert registry.key_matches(pattern, found) is expected


def test_the_stdlib_matcher_agrees_with_robot_msgs_itself():
    """The oracle: robot_msgs.matches in a driver's own env, never this repo's code."""

    python = MOTEUS / ".venv/bin/python"
    if not python.exists():
        pytest.skip("no driver_moteus env to read robot_msgs from")
    script = textwrap.dedent("""
        import json, sys
        from robot_msgs.control import matches, parse_address_key
        cases = json.load(sys.stdin)
        print(json.dumps([matches(parse_address_key(p), parse_address_key(f)) for p, f, _ in cases]))
    """)
    done = subprocess.run([str(python), "-I", "-c", script], input=json.dumps(MATCH_CASES), capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [expected for _, _, expected in MATCH_CASES]


# ----- the registry: every repo's robot-driver.toml, read with tomllib (robot_drivers PEP 0005, docs/peps/0015) -------
def _repo(folder: Path, toml: str | None, *, git_dir: bool = True) -> Path:
    folder.mkdir(parents=True)
    if toml is not None:
        (folder / "robot-driver.toml").write_text(textwrap.dedent(toml))
    if git_dir:
        (folder / ".git").mkdir()
    else:
        (folder / ".git").write_text("gitdir: /elsewhere/.git/worktrees/x\n")
    return folder


MOTEUS_TOML = """\
    schema = "robot-driver/2"
    [[driver]]
    name = "driver_moteus"
    part_types = ["servo"]
    rulers = "tests/test_driver_rulers.py"
    [[driver.match]]
    key = "usb:0483:5740"
    manufacturer = "mjbots"
    product = "fdcanusb"
    [[driver.match]]
    key = "can:pi3hat:1"
"""


def test_the_registry_is_every_repos_robot_driver_toml(tmp_path):
    _repo(tmp_path / "driver_moteus", MOTEUS_TOML)
    _repo(tmp_path / "driver_moteus-foc", MOTEUS_TOML, git_dir=False)  # a worktree: a copy, not another driver
    _repo(tmp_path / "driver_chnspec", """\
        schema = "robot-driver/2"
        [[driver]]
        name = "driver_chnspec"
        part_types = ["camera/hyperspectral"]
        rulers = "tests/test_driver_rulers.py"
    """)
    _repo(tmp_path / "notes", None)  # no robot-driver.toml: not a driver
    found = registry.read_projects(registry.find_driver_projects([tmp_path / "*"]))
    by_name = {item["name"]: item for item in found["drivers"]}
    assert sorted(by_name) == ["driver_chnspec", "driver_moteus"]
    moteus = by_name["driver_moteus"]
    assert moteus["patterns"] == ["usb:0483:5740", "can:pi3hat:1"]
    assert moteus["matches"][0] == {"key": "usb:0483:5740", "manufacturer": "mjbots", "product": "fdcanusb", "contract": None,
                                    "children": []}
    assert moteus["project"] == str(tmp_path / "driver_moteus") and moteus["error"] is None
    assert by_name["driver_chnspec"]["patterns"] == [] and by_name["driver_chnspec"]["error"] is None


def test_a_schema_1_declaration_loads_and_claims_nothing(tmp_path):
    _repo(tmp_path / "driver_old", 'schema = "robot-driver/1"\n[[driver]]\nname = "driver_old"\npart_types = ["servo"]\nrulers = "t.py"\n')
    found = registry.read_projects(registry.find_driver_projects([tmp_path / "*"]))
    assert found["drivers"][0]["name"] == "driver_old" and found["drivers"][0]["patterns"] == []


def test_a_declaration_that_does_not_parse_is_a_problem_row_not_a_blank_registry(tmp_path):
    _repo(tmp_path / "driver_moteus", MOTEUS_TOML)
    _repo(tmp_path / "driver_broken", "[[driver]\nname = \n")
    found = registry.read_projects(registry.find_driver_projects([tmp_path / "*"]))
    broken = next(item for item in found["drivers"] if item["project"].endswith("driver_broken"))
    assert "robot-driver.toml" in broken["error"]
    assert any(item["name"] == "driver_moteus" for item in found["drivers"])
    view = developer.build([], found, root=None, holders=None, sockets=[])
    row_ = next(item for item in view["drivers"] if item["project"].endswith("driver_broken"))
    assert row_["health"] == "▲ warn"


def test_the_hostname_placeholder_is_this_machine(tmp_path, monkeypatch):
    monkeypatch.setattr(registry.socket, "gethostname", lambda: "bam-GPU")
    _repo(tmp_path / "driver_computer", """\
        schema = "robot-driver/2"
        [[driver]]
        name = "driver_computer"
        part_types = ["compute"]
        rulers = "t.py"
        [[driver.match]]
        key = "host:{hostname}"
    """)
    found = registry.read_projects(registry.find_driver_projects([tmp_path / "*"]))
    assert found["drivers"][0]["patterns"] == ["host:bam-GPU"]


def test_reading_the_registry_imports_no_driver_and_runs_nothing(tmp_path, monkeypatch):
    """The host stays stdlib-only and passive: robot-driver.toml is read with tomllib, no subprocess, no driver import."""

    _repo(tmp_path / "driver_moteus", MOTEUS_TOML)

    def refuse(*args, **kwargs):
        raise AssertionError(f"the registry ran a process: {args}")

    monkeypatch.setattr(subprocess, "run", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)
    before = set(sys.modules)
    reg = registry.Registry([tmp_path / "*"])
    found = reg.latest(wait_s=10)
    assert [item["name"] for item in found["drivers"]] == ["driver_moteus"]
    assert not {name for name in set(sys.modules) - before if name.startswith(("driver_", "robot_drivers", "robot_msgs"))}
    assert not (ROOT / "io_facts" / "registry_probe.py").exists()


def test_the_registry_rereads_when_a_declaration_changes(tmp_path):
    repo = _repo(tmp_path / "driver_moteus", MOTEUS_TOML)
    reg = registry.Registry([tmp_path / "*"])
    assert len(reg.latest(wait_s=10)["drivers"][0]["patterns"]) == 2
    text = (repo / "robot-driver.toml").read_text() + '[[driver.match]]\nkey = "can:pi3hat:2"\n'
    (repo / "robot-driver.toml").write_text(text)
    os.utime(repo / "robot-driver.toml", (1e9, 2e9))
    reg.latest()
    assert len(reg.latest(wait_s=10)["drivers"][0]["patterns"]) == 3


def test_the_public_matcher_functions_stay():
    """Another lane builds the adapter -> bus -> boards tree on these: their names and shapes are a contract."""

    assert registry.parse_key("usb:0483:5740:272813EF@1-3") == ("usb", {"vendor_id": 0x483, "product_id": 0x5740, "serial": "272813EF",
                                                                         "port_path": "1-3"})
    assert registry.key_matches("usb:0483:5740", "usb:0483:5740:272813EF@1-3")
    assert registry.pattern_fields("usb:0483:5740") == ["vid", "pid"]
    assert callable(registry.Registry)


def test_the_real_registry_lists_every_driver_repo_on_this_machine():
    if 'schema = "robot-driver/2"' not in (MOTEUS / "robot-driver.toml").read_text(errors="replace") if (MOTEUS / "robot-driver.toml").exists() else True:
        pytest.skip("driver_moteus has no schema-2 robot-driver.toml on this machine")
    found = registry.read_projects(registry.find_driver_projects(registry.DEFAULT_ROOTS))
    names = {item["name"] for item in found["drivers"]}
    assert {"driver_moteus", "driver_chnspec", "driver_hikrobot", "driver_iot_relay"} <= names
    moteus = next(item for item in found["drivers"] if item["name"] == "driver_moteus")
    assert {"key": "usb:0483:5740", "manufacturer": "mjbots", "product": "fdcanusb"} in [
        {key: match[key] for key in ("key", "manufacturer", "product")} for match in moteus["matches"]]


# ----- devices now: which driver claims each one, and how ----------------------------------------------------------
def test_a_vid_pid_only_claim_is_a_weak_match_with_its_reason(machine, no_device_opens):
    view = build(machine, registry_of(("moteus", MOTEUS_PATTERNS), ("realsense", REALSENSE_PATTERNS)))
    adapter = row(view["devices"], "id", FDCANUSB)
    assert adapter["drivers"] == ["moteus"]
    assert adapter["match"] == "vid:pid only"
    assert adapter["health"] == "▲ warn"
    assert any("vid:pid only" in reason and "0483:5740" in reason for reason in adapter["why"])
    assert adapter["nodes"] == ["/dev/ttyACM0"]
    assert "/dev/serial/by-id/usb-mjbots_fdcanusb_272813EF-if00" in adapter["by_id"]
    assert adapter["usb_id"] == "0483:5740" and adapter["serial"] == "272813EF" and adapter["port"] == "1-3"


def test_a_claim_the_driver_checks_by_product_string_is_strong(machine):
    reg = registry_of(("moteus", MOTEUS_PATTERNS), strings={"moteus": {"usb:0483:5740": "fdcanusb"}})
    adapter = row(build(machine, reg)["devices"], "id", FDCANUSB)
    assert adapter["match"] == "vid:pid + product string"
    assert not any("vid:pid only" in reason for reason in adapter["why"])


def test_a_product_string_that_disagrees_means_the_driver_does_not_claim_it(machine):
    reg = registry_of(("moteus", MOTEUS_PATTERNS), strings={"moteus": {"usb:0483:5740": "candleLight"}})
    adapter = row(build(machine, reg)["devices"], "id", FDCANUSB)
    assert adapter["drivers"] == [] and adapter["answer"].startswith("unclaimed")


def test_unclaimed_devices_are_calm_and_two_claimants_are_a_problem(machine):
    view = build(machine, registry_of(("moteus", MOTEUS_PATTERNS), ("candle", ["usb:0483:5740"])))
    webcam = row(view["devices"], "id", "usb:7-1.1.1")
    assert webcam["drivers"] == [] and webcam["health"] == "" and webcam["answer"].startswith("unclaimed")
    adapter = row(view["devices"], "id", FDCANUSB)
    assert adapter["drivers"] == ["candle", "moteus"]
    assert any("2 drivers" in reason for reason in adapter["why"])


def test_hubs_are_not_rows_and_a_usb_nic_and_its_netdev_are(machine):
    view = build(machine, registry_of())
    ids = {item["id"] for item in view["devices"]}
    assert "usb:7-1" not in ids and "usb:7-1.1" not in ids and "usb:usb1" not in ids
    nic = row(view["devices"], "id", "usb:7-2")
    assert any(name.startswith("enx") or name.startswith("eth") or name.startswith("en") for name in nic["netdevs"])


def test_the_driver_rows_say_what_each_claims_and_which_devices_it_has_now(machine):
    view = build(machine, registry_of(("moteus", MOTEUS_PATTERNS), ("realsense", REALSENSE_PATTERNS)))
    moteus = row(view["drivers"], "name", "moteus")
    assert moteus["claims_now"] == ["fdcanusb"]
    assert "usb:0483:5740" in moteus["patterns"]
    realsense = row(view["drivers"], "name", "realsense")
    assert realsense["claims_now"] == ["Intel(R) RealSense(TM) Depth Camera 405 "] or realsense["claims_now"][0].startswith("Intel(R) RealSense")


def test_a_driver_that_claims_no_device_is_registered_and_calm():
    view = developer.build([], registry_of(("driver_chnspec", [])), root=None, holders=None, sockets=[])
    chnspec = row(view["drivers"], "name", "driver_chnspec")
    assert chnspec["health"] == "" and chnspec["answer"] == "registered, claims no device"


def test_a_manufacturer_string_must_match_too(machine):
    reg = registry_of(("moteus", MOTEUS_PATTERNS))
    reg["drivers"][0]["matches"][0].update(manufacturer="mjbots", product="fdcanusb")
    assert row(build(machine, reg)["devices"], "id", FDCANUSB)["match"] == "vid:pid + product string"
    reg["drivers"][0]["matches"][0].update(manufacturer="STMicroelectronics")
    assert row(build(machine, reg)["devices"], "id", FDCANUSB)["drivers"] == []


# ----- permissions & ports: who may open a node, who has it open --------------------------------------------------
USER = dev_access.User(uid=1000, name="bam", gid=1000, gids=frozenset({1000, 44, 46}), member_gids=frozenset({1000, 44, 46, 120}),
                       group_names={0: "root", 20: "dialout", 44: "video", 46: "plugdev", 120: "netdev", 1000: "bam"})


@pytest.mark.parametrize(("mode", "uid", "gid", "can", "via", "fix"), [
    (0o20660, 0, 44, True, "group video", None),
    (0o20660, 0, 20, False, "others", "add bam to dialout"),
    (0o20660, 0, 120, False, "others", "log out and back in"),
    (0o20666, 0, 20, True, "others", None),
    (0o20600, 1000, 0, True, "owner", None),
    (0o20640, 0, 44, False, "group video", "read only"),
])
def test_who_may_open_a_node_from_its_mode_owner_and_the_users_groups(mode, uid, gid, can, via, fix):
    verdict = dev_access.access(mode, uid, gid, USER)
    assert verdict.can_open is can and verdict.via == via
    assert (fix is None and verdict.fix is None) or (fix and fix in verdict.fix)


def test_root_may_open_anything():
    root = dev_access.User(uid=0, name="root", gid=0, gids=frozenset({0}), member_gids=frozenset({0}), group_names={0: "root"})
    assert dev_access.access(0o20600, 1000, 1000, root).can_open


def test_the_fake_machine_carries_its_users_groups_and_node_modes(machine):
    user = dev_access.user_facts(machine)
    assert user.name == "bam" and user.gids == {1000, 44, 46} and 120 in user.member_gids
    node = dev_access.node_facts(machine, "/dev/ttyUSB0", user)
    assert (node.owner, node.group, node.mode) == ("root", "dialout", "crw-rw----")


def test_port_rows_say_who_may_open_and_who_has_it_open(machine, no_device_opens):
    view = build(machine, registry_of(("moteus", MOTEUS_PATTERNS)))
    acm = row(view["ports"], "node", "/dev/ttyACM0")
    assert acm["holders"] == ["7001 tview", "7002 python3"]
    assert acm["health"] == "▲ warn" and "2 processes" in acm["answer"]
    usb0 = row(view["ports"], "node", "/dev/ttyUSB0")
    assert usb0["you"] == "no" and "dialout" in usb0["answer"] and usb0["health"] == "▲ warn"
    video = row(view["ports"], "node", "/dev/video0")
    assert video["you"] == "read + write" and video["via"] == "group video" and video["health"] == "" and video["holders"] == []
    pending = row(view["ports"], "node", "/dev/video20")
    assert "log out and back in" in pending["answer"]
    held = row(view["ports"], "node", "/dev/video12")
    assert held["holders"] == ["7003 obsbot-node"] and held["health"] == ""


def test_a_claimed_device_someone_holds_has_an_owner(machine):
    view = build(machine, registry_of(("moteus", MOTEUS_PATTERNS)))
    adapter = row(view["devices"], "id", FDCANUSB)
    assert adapter["owner"] == "7001 tview, 7002 python3"
    assert any("opened by 2 processes" in reason for reason in adapter["why"])


def test_a_claimed_device_nobody_owns_says_so(machine):
    view = build(machine, registry_of(("realsense", REALSENSE_PATTERNS)))
    camera = row(view["devices"], "id", "usb:6-1")
    assert camera["owner"] == ""
    assert any("no owner" in reason for reason in camera["why"])


# ----- like_keras attach sockets: named by device key; connecting is fine, it is not the device ---------------------
def test_an_answering_attach_socket_named_by_the_device_key_owns_it(machine, tmp_path):
    folder = tmp_path / "like_keras"
    folder.mkdir()
    live = socket.socket(socket.AF_UNIX)
    live.bind(str(folder / "usb:0483:5740:272813EF@1-3.sock"))
    live.listen(1)
    stale = socket.socket(socket.AF_UNIX)
    stale.bind(str(folder / "grasp_scorer.sock"))  # bound, never listening: what a crashed deployment leaves behind
    try:
        view = build(machine, registry_of(("moteus", MOTEUS_PATTERNS)), sockets_dir=folder)
    finally:
        live.close()
        stale.close()
    adapter = row(view["devices"], "id", FDCANUSB)
    assert "like_keras" in adapter["owner"]
    sock = row(view["ports"], "node", str(folder / "usb:0483:5740:272813EF@1-3.sock"))
    assert sock["kind"] == "attach socket" and sock["device"] == "fdcanusb" and sock["health"] == ""
    dead = row(view["ports"], "node", str(folder / "grasp_scorer.sock"))
    assert dead["health"] == "▲ warn" and "nothing answers" in dead["answer"]


# ----- the dataset the page draws (data-ui's {properties, rows}) ----------------------------------------------------
def test_each_table_is_a_data_ui_dataset_with_a_calm_answer_column(machine):
    view = build(machine, registry_of(("moteus", MOTEUS_PATTERNS)))
    for table in ("drivers", "devices", "ports"):
        dataset = developer.dataset(view, table)
        assert dataset["id"] == f"developer-{table}"
        assert {"health", "answer"} <= set(dataset["properties"])
        assert dataset["rows"] and all(set(item) <= set(dataset["properties"]) for item in dataset["rows"])


# ----- the host's endpoint ------------------------------------------------------------------------------------------
def test_the_host_serves_each_table_from_a_fake_machine(tmp_path):
    import urllib.error
    import urllib.request

    from io_diagnostics.host import Host, MachineOs
    from io_diagnostics.server import make_server, serve_in_thread

    host = Host(plugins_dir=tmp_path / "plugins.d", os_source=MachineOs(FIXTURE))

    class Fixed:
        def latest(self, wait_s=0.0):
            return registry_of(("moteus", MOTEUS_PATTERNS))

    host.driver_registry = Fixed()
    server = make_server(host, port=0)
    serve_in_thread(server)
    base = f"http://127.0.0.1:{server.server_address[1]}/api/v1/developer/"
    try:
        devices = json.loads(urllib.request.urlopen(base + "devices", timeout=10).read())
        assert row(devices["rows"], "id", FDCANUSB)["drivers"] == "moteus"
        ports = json.loads(urllib.request.urlopen(base + "ports", timeout=10).read())
        assert row(ports["rows"], "node", "/dev/ttyACM0")["holders"] == "7001 tview, 7002 python3"
        with pytest.raises(urllib.error.HTTPError) as missing:
            urllib.request.urlopen(base + "secrets", timeout=10)
        assert missing.value.code == 404
    finally:
        server.shutdown()
        host.close() if hasattr(host, "close") else None


def test_a_claim_on_a_devices_netdev_is_the_netdevs_not_the_whole_devices(machine):
    """driver_computer's NetworkInterface() claims every interface, an fdcanusb's can0 or a USB NIC's too: the USB device
    stays the claim of the driver whose USB pattern matches it, and the row says who claims its interface."""

    view = build(machine, registry_of(("computer", ["host:bam-GPU", "pci:", "net:"])))
    nic = row(view["devices"], "id", "usb:7-2")
    assert nic["drivers"] == []
    assert nic["node_claims"] == ["enx00e04c680001: computer"]
    onboard = row(view["devices"], "id", "net:enp6s0")
    assert onboard["drivers"] == ["computer"] and onboard["match"] == "interface name"


def test_a_claimed_interface_with_no_dev_node_needs_no_owner_process(machine):
    """A NIC is read through sysfs (the computer driver does): no process holding it is not a problem; a /dev node nobody holds is."""

    view = build(machine, registry_of(("computer", ["net:"])))
    assert row(view["devices"], "id", "net:enp6s0")["health"] == ""


def test_part_types_and_utilities_reach_the_registry_rows(tmp_path):
    """Another session draws a device's page and its owner-free utilities before attach from these (robot_drivers PEP 0005)."""

    _repo(tmp_path / "driver_moteus", MOTEUS_TOML.replace('    [[driver.match]]\n', '    [[driver.utility]]\n    name = "identify"\n'
                                                          '    title = "Identify"\n    summary = "Wiggle"\n    side_effect = "moves"\n'
                                                          '    needs_owner = false\n    [[driver.match]]\n', 1))
    _repo(tmp_path / "driver_plain", 'schema = "robot-driver/2"\n[[driver]]\nname = "driver_plain"\npart_types = ["servo"]\nrulers = "t.py"\n'
                                     '[[driver.utility]]\nname = "reset"\ntitle = "Reset…"\nsummary = "Reboot"\nside_effect = "interrupts"\n')
    drivers = {d["name"]: d for d in registry.Registry([tmp_path / "*"]).latest(wait_s=10)["drivers"]}
    assert drivers["driver_moteus"]["part_types"] == ["servo"]
    assert drivers["driver_moteus"]["utilities"] == [{"name": "identify", "title": "Identify", "summary": "Wiggle", "side_effect": "moves",
                                                      "needs_owner": False, "exclusive": False, "contract": None, "module": None}]
    assert drivers["driver_plain"]["utilities"][0]["needs_owner"] is True
