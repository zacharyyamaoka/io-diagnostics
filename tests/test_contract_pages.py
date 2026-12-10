"""Contract pages, host side (docs/contract-pages.md): the ``reading`` record, the host keeping each entity's latest reading and
its recent past, the node answering with the page the plugin declared, ``/api/v1/reading`` giving the plotted fields' series, and
a host plugin's own parts (host/cpu ...) being its entities. The page drawing is tests/test_contract_pages.js."""

from __future__ import annotations

import json
import sys
import textwrap

from test_host_support import SetClock, FakeOs, standard_skeleton

from contract.record import Reading, from_dict, to_dict, validate
from io_diagnostics.host import Host

PAGE = {"schema": "contract-page/0", "title": "Computer", "sections": [
    {"title": "CPU", "panels": [{"kind": "plot", "title": "Load", "source": "state", "side_effect": "query",
                                 "fields": [{"path": "cpu.load", "unit": "%", "label": "load"}]}]},
    {"title": "Fans", "panels": [{"kind": "children", "title": "Fans", "source": "state", "side_effect": "query", "field": "fans",
                                  "name_field": "name", "page": {"title": "Fan", "sections": []}}]}]}
PLUGIN = textwrap.dedent('''
    import json, sys
    PAGE = json.loads(sys.argv[1])
    verb = next(word for word in sys.argv[2:] if word in ("describe", "diagnose"))
    line = lambda **r: print(json.dumps({"schema": "diagnostics-record/0", **r}))
    if verb == "describe":
        print(json.dumps({"name": "computer", "schema": "diagnostics-record/0", "matches": ["host"], "actions": [], "contract": "compute",
                          "pages": {"compute": PAGE, "compute/fans/item": PAGE["sections"][1]["panels"][0]["page"]}}))
    else:
        line(record="entity", path="fans", name="Fans", kind="part", part_of="")
        line(record="entity", path="fans/cpu-fan", name="CPU fan", kind="part", part_of="fans")
        line(record="status", path="fans/cpu-fan", name="rig: Fans", level="warn", code="FanAlarm", message="alarm", expected_period_s=10)
        line(record="reading", path="", page="compute", expected_period_s=10, value={"cpu": {"load": [10.0, 30.0]}, "fans": [{"name": "CPU fan"}]},
             children={"fans": ["fans/cpu-fan"]})
        line(record="reading", path="fans/cpu-fan", page="compute/fans/item", expected_period_s=10, value={"name": "CPU fan", "rpm": 900.0})
''')


def test_a_reading_round_trips_and_validates():
    reading = Reading(path="cpu", page="compute/cpu", value={"load": [1.0, 2.0]}, children={"gpus": ["gpus/a"]}, expected_period_s=1.0)
    back = from_dict(json.loads(json.dumps(to_dict(reading))))
    assert back == reading and back.children == {"gpus": ("gpus/a",)} and validate(back) == []
    assert any("page is required" in problem for problem in validate(Reading(path="cpu")))


def host_with_plugin(tmp_path) -> Host:
    script = tmp_path / "computer_pages.py"
    script.write_text(PLUGIN)
    directory = tmp_path / "plugins.d"
    directory.mkdir()
    (directory / "computer.toml").write_text(
        f'name = "computer"\ncommand = ["{sys.executable}", "{script}", {json.dumps(json.dumps(PAGE))}]\n'
        'timeout_s = 10\nperiod_s = 10\nmatches = ["host"]\n')
    return Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton()))


def test_the_node_answers_with_the_declared_page_and_its_reading(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    page = host.node("host")["contract_page"]
    assert page["id"] == "compute" and page["page"]["title"] == "Computer" and page["problem"] == ""
    assert page["value"]["cpu"]["load"] == [10.0, 30.0] and page["children"] == {"fans": ["host/fans/cpu-fan"]}
    fan = host.node("host/fans/cpu-fan")
    assert fan["contract_page"]["id"] == "compute/fans/item" and fan["contract_page"]["value"]["rpm"] == 900.0
    assert host.node("host/usb9")["contract_page"] is None  # no reading: the standard tabs only


def test_the_host_plugin_owns_its_own_parts_and_the_tree_nests_them(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    tree = host.state()["tree"]
    fans = next(child for child in tree["children"] if child["path"] == "host/fans")
    assert [child["path"] for child in fans["children"]] == ["host/fans/cpu-fan"]
    assert host.reading_json("host/fans/cpu-fan", []) is not None  # WHY: before 2026-12-10 the host's plugin owned nothing below it
    assert host.reading_json("host/usb9/nothing", []) is None


def test_the_reading_series_gives_each_plotted_field(tmp_path):
    host = host_with_plugin(tmp_path)
    host.run_all_once()
    host.clock.at = 1010.0
    host.run_all_once()
    answer = host.reading_json("host", ["cpu.load", "cpu.missing"])
    assert [value for _at, value in answer["series"]["cpu.load"]] == [[10.0, 30.0], [10.0, 30.0]]
    assert answer["series"]["cpu.missing"] == [] and answer["reading"]["id"] == "compute"
    later = host.reading_json("host", ["cpu.load"], since=answer["series"]["cpu.load"][0][0])
    assert len(later["series"]["cpu.load"]) == 1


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
