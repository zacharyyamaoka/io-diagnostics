"""Contract pages, host side (docs/contract-pages.md): the ``reading`` record, the host keeping each entity's latest reading and
its recent past, the node answering with the page the plugin declared, ``/api/v1/reading`` giving the plotted fields' series, and
a host plugin's own parts (host/cpu-0 ...) being its entities, each with its own page. The page drawing is tests/test_contract_pages.js."""

from __future__ import annotations

import json
import sys
import textwrap

from test_host_support import SetClock, FakeOs, standard_skeleton

from contract.record import Reading, from_dict, to_dict, validate
from io_diagnostics.host import Host

# WHY flat (PEP 0006; Zach, 2026-12-10: "the computer is a part just like any of the other parts ... each of these are actually
# their own Part. with their own page"): each part is its own entity with its own contract's page; the Computer's page lists no
# other entity, and a USB bus's bandwidth lands on RobotDx's own OS bus row (host/usb9), never a second "USB buses" part.
PAGE = {"schema": "contract-page/0", "title": "Computer", "sections": [
    {"title": "Overview", "panels": [{"kind": "plot", "title": "Load", "source": "state", "side_effect": "query",
                                      "fields": [{"path": "load_average", "unit": "1", "label": "load"}]}]}]}
FAN_PAGE = {"schema": "contract-page/0", "title": "Fan", "sections": [
    {"title": "Fan", "panels": [{"kind": "values", "title": "Fan", "source": "state", "side_effect": "query",
                                 "fields": [{"path": "rpm", "unit": "rpm", "label": "speed"}]}]}]}
PLUGIN = textwrap.dedent('''
    import json, sys
    PAGES = json.loads(sys.argv[1])
    verb = next(word for word in sys.argv[2:] if word in ("describe", "diagnose"))
    line = lambda **r: print(json.dumps({"schema": "diagnostics-record/0", **r}))
    if verb == "describe":
        print(json.dumps({"name": "computer", "schema": "diagnostics-record/0", "matches": ["host"], "actions": [], "contract": "compute",
                          "pages": PAGES}))
    else:
        line(record="entity", path="fan-cpu", name="CPU fan", kind="part", part_of="", hardware_id="hwmon:it8689/fan1")
        line(record="entity", path="cpu-0", name="CPU", kind="part", part_of="", hardware_id="cpu:0")
        line(record="status", path="fan-cpu", name="CPU fan: Fan", level="warn", code="FanAlarm", message="alarm", expected_period_s=10)
        line(record="status", path="cpu-0", name="cpu-0: Reading", level="ok", message="read", expected_period_s=10)
        line(record="status", path="usb9", name="usb9: USB Bandwidth", level="ok", message="1 % of 480 Mb/s", expected_period_s=10)
        line(record="status", path="", name="rig: Parts", level="warn", code="PartWarning", message="1 of 2 parts not OK: CPU fan (warn)",
             caused_by=["fan-cpu"], expected_period_s=10)
        line(record="reading", path="", page="compute", expected_period_s=10, value={"load_average": [10.0, 30.0, 5.0]},
             children={"fans": ["fan-cpu"]})  # a first-cut driver still sending children: read, and ignored (open world)
        line(record="reading", path="fan-cpu", page="fan", expected_period_s=10, value={"name": "CPU fan", "rpm": 900.0},
             sources={"settings": {"target_rpm": 1200.0}})
        line(record="reading", path="cpu-0", page="cpu", expected_period_s=10, value={"name": "CPU", "load": [1.0]})
''')


def test_a_reading_round_trips_and_validates():
    reading = Reading(path="cpu-0", page="cpu", value={"load": [1.0, 2.0]}, expected_period_s=1.0)
    back = from_dict(json.loads(json.dumps(to_dict(reading))))
    assert back == reading and validate(back) == []
    assert any("page is required" in problem for problem in validate(Reading(path="cpu")))


def test_a_first_cut_reading_with_children_still_reads():
    """The 0.2 addendum's first cut had ``children``; it is gone (PEP 0006) and an old line is read with it ignored."""

    back = from_dict({"schema": "diagnostics-record/0", "record": "reading", "path": "", "page": "compute", "value": {},
                      "children": {"gpus": ["gpus/a"]}})
    assert back == Reading(path="", page="compute") and not hasattr(back, "children") and validate(back) == []


def test_a_reading_carries_its_other_contract_messages_by_page_source():
    """0.2 addendum (2026-12-10, lane fivebar-wire): ``sources`` = the page's other sources (``settings``, ``command``), each a JSON
    object, so a Settings form shows the part's values; a reading without it reads as before."""

    reading = Reading(path="can/14", page="servo", value={"name": ["w1"]}, sources={"settings": {"max_effort": 3.4, "max_velocity": None}})
    back = from_dict(json.loads(json.dumps(to_dict(reading))))
    assert back == reading and validate(back) == []
    assert "sources" not in to_dict(Reading(path="x", page="servo"))  # a default is omitted: old lines stay byte-identical
    assert any("sources" in problem for problem in validate(Reading(path="x", page="servo", sources={"settings": [1.0]})))
    assert any("sources" in problem for problem in validate(Reading(path="x", page="servo", sources=["settings"])))


def host_with_plugin(tmp_path) -> Host:
    script = tmp_path / "computer_pages.py"
    script.write_text(PLUGIN)
    directory = tmp_path / "plugins.d"
    directory.mkdir()
    (directory / "computer.toml").write_text(
        f'name = "computer"\ncommand = ["{sys.executable}", "{script}", {json.dumps(json.dumps({"compute": PAGE, "fan": FAN_PAGE}))}]\n'
        'timeout_s = 10\nperiod_s = 10\nmatches = ["host"]\n')
    return Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton()))


def test_the_node_answers_with_the_declared_page_and_its_reading(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    page = host.node("host")["contract_page"]
    assert page["id"] == "compute" and page["page"]["title"] == "Computer" and page["problem"] == ""
    assert page["value"]["load_average"] == [10.0, 30.0, 5.0] and "children" not in page
    assert host.node("host/usb9")["contract_page"] is None  # no reading: the standard tabs only


def test_each_part_is_drawn_with_its_own_contract_page(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    fan = host.node("host/fan-cpu")["contract_page"]
    assert fan["id"] == "fan" and fan["page"]["title"] == "Fan" and fan["value"]["rpm"] == 900.0 and "children" not in fan
    assert fan["contract"] == "fan" and host.node("host")["contract_page"]["contract"] == "compute"  # a page is keyed by its contract
    assert fan["sources"] == {"settings": {"target_rpm": 1200.0}} and host.node("host")["contract_page"]["sources"] == {}
    cpu = host.node("host/cpu-0")["contract_page"]
    assert cpu["id"] == "cpu" and cpu["page"] is None and "no page 'cpu'" in cpu["problem"]  # declared nowhere: said, not guessed


def test_the_parts_sit_flat_under_the_computer_and_usb_bandwidth_on_the_os_bus(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    tree = host.state()["tree"]
    rows = {child["path"]: child for child in tree["children"]}
    assert {"host/fan-cpu", "host/cpu-0", "host/usb9"} <= set(rows)
    assert not rows["host/fan-cpu"]["children"] and not rows["host/cpu-0"]["children"]
    every = []
    stack = [tree]
    while stack:
        node = stack.pop()
        every.append(node["path"])
        stack.extend(node["children"])
    assert [path for path in every if path.rsplit("/", 1)[-1] == "usb9"] == ["host/usb9"]  # one bus row, no "USB buses" part
    assert any(check["name"] == "usb9: USB Bandwidth" for check in host.node("host/usb9")["checks"])
    assert host.reading_json("host/fan-cpu", []) is not None  # WHY: before 2026-12-10 the host's plugin owned nothing below it
    assert host.reading_json("host/usb9/nothing", []) is None


def test_the_computer_keeps_its_parts_roll_up(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    checks = {check["name"]: check for check in host.node("host")["checks"]}
    assert checks["rig: Parts"]["level"] == "warn" and "CPU fan" in checks["rig: Parts"]["message"]
    attention = host.state()["summary"]["attention"]
    assert [row["path"] for row in attention if row["level"] != "ok"] == ["host/fan-cpu"]  # counted once, at its part


def test_the_reading_series_gives_each_plotted_field(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    host.clock.at = 1010.0
    host.run_all_once()
    answer = host.reading_json("host", ["load_average", "missing"])
    assert [value for _at, value in answer["series"]["load_average"]] == [[10.0, 30.0, 5.0], [10.0, 30.0, 5.0]]
    assert answer["series"]["missing"] == [] and answer["reading"]["id"] == "compute" and "children" not in answer["reading"]
    later = host.reading_json("host", ["load_average"], since=answer["series"]["load_average"][0][0])
    assert len(later["series"]["load_average"]) == 1
    assert host.reading_json("host/fan-cpu", [])["reading"]["sources"] == {"settings": {"target_rpm": 1200.0}}


def test_rack_host_finds_the_cpu_temperature_on_the_cpu_part(tmp_path):
    """The Computer's CPU temperature check now sits on host/cpu as "CPU: Temperature CPU (k10temp)"; rack.host still reads it."""

    from contract.record import DiagnosticStatus, Measurement

    host = host_with_plugin(tmp_path)
    for index in range(5):
        at = 1000.0 - 4 + index
        host.history.observe([DiagnosticStatus(level="ok", name="CPU: Temperature CPU (k10temp)", path="host/cpu", message="CPU Tctl 60 °C",
                                               measurements=(Measurement("Tctl", 60.0 + index, "Cel"),), stamp=at, received=at,
                                               expected_period_s=1.0, source="computer")], at)
    found = host._computer_temperature(1000.0, 10.0)
    assert found and found[0]["key"] == "cpu_temp_c" and found[0]["points"][-1][1] == 64.0
