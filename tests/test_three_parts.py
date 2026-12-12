"""Three new parts' RobotDx pages, on their drivers' firmware twins (lane three-parts, 2026-12-10, hardware off):

- plugins.d/driver_hikrobot.toml: the hyper box's Hikrobot line-scan camera (robot_models CAMERA_RGB page);
- plugins.d/driver_chnspec.toml: the hyper box's CHNSpec FS-19S hyperspectral camera (CAMERA_HYPERSPECTRAL page);
- plugins.d/driver_iot_relay.toml: the workcell lamps as a LightPart (LIGHT page: State, Command, Settings; three acts).

What is proved here, with no driver installed (tests/fixtures/plugins-three-parts replays what the SHIPPED declarations printed,
make_recording.py): each declaration loads, is on, claims THIS host, and runs only the twin (no real backend, no hyper-box
address on any verb); each part is its own row under the Computer with its identity, checks and contract page; the lamps carry
their three acts. tests/test_three_parts_pages.js draws the tabs in a browser."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from test_host_support import FakeOs, SetClock, standard_skeleton

from contract.record import from_dict, validate
from io_diagnostics.host import Host
from io_diagnostics.plugins import load_plugin

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "plugins-three-parts"
RECORDING = json.loads((FIXTURE / "three_parts_recording.json").read_text())
HYPER_BOX = "192.168.1.66"
PARTS = {  # plugin -> (row, contract page key, its page's section titles, the identity's model)
    "driver_hikrobot": ("host/hikrobot-DA8996127", "camera/rgb", ["Stream", "Frame", "Settings"], "MV-CL043-A1GC"),
    "driver_chnspec": ("host/chnspec-FSP261001", "camera/hyperspectral", ["Stream", "Frame", "Settings"], "FS-19S"),
    "driver_iot_relay": ("host/lamps", "switch/light", ["State", "Command", "Settings"], "IoT Power Relay v2"),
}


def every_verb_argv(spec) -> dict[str, list[str]]:
    """What the host runs for each verb (runner: command + verb + --device + diagnose_args), with verb_args.py applied as it would be."""

    sys.path.insert(0, str(ROOT / "plugins"))
    import verb_args

    argvs = {}
    for verb, tail in (("describe", []), ("diagnose", ["--device", "host", *spec.diagnose_args]),
                       ("act", ["--device", "host", "--action", "switch_on", "--confirm", "x"])):
        argv = [*spec.command, verb, *tail]
        if "verb_args.py" in " ".join(argv):
            at = next(i for i, part in enumerate(argv) if part.endswith("verb_args.py"))
            module, args = verb_args.rewrite(argv[at + 1:])
            argv = [*argv[:at], "-m", module, *args]
        argvs[verb] = argv
    return argvs


@pytest.mark.parametrize("name", sorted(PARTS))
def test_the_shipped_declaration_is_off_claims_this_host_and_runs_only_the_twin(name):
    spec, notes = load_plugin(ROOT / "plugins.d" / f"{name}.toml")
    # WHY off since 2026-12-11 (docs/peps/0021): a twin is not hardware on this PC, so the default tree does not draw it; --enable runs it
    assert notes == [] and not spec.enabled and spec.kind == "driver"
    assert [match.accepts({"bus": "host", "id": "host", "path": "host"}) for match in spec.matches] == [True]
    assert list(spec.command[:5]) == ["uv", "run", "--quiet", "--project", f"/home/bam/{name}"] and str(spec.cwd) == f"/home/bam/{name}"
    assert spec.period_s == RECORDING[name]["describe"]["period_s"]  # every status promises it as expected_period_s
    argvs = every_verb_argv(spec)
    for verb in ("diagnose", "act") if name == "driver_iot_relay" else ("diagnose",):
        argv = argvs[verb]
        twin = argv[argv.index("--relay" if name == "driver_iot_relay" else "--backend") + 1]
        assert twin == "firmware_twin", (verb, argv)
    for verb, argv in argvs.items():
        assert not [part for part in argv if HYPER_BOX in part or part == "real"], (verb, argv)
    assert f"{name}.diagnostics" in " ".join(argvs["diagnose"])


@pytest.mark.parametrize("name", sorted(PARTS))
def test_the_recording_is_what_the_shipped_declaration_runs(name):
    """A changed declaration needs a new recording (make_recording.py): the replay would otherwise prove an old command."""

    spec, _ = load_plugin(ROOT / "plugins.d" / f"{name}.toml")
    recorded = [part.replace("{root}", str(ROOT)) for part in RECORDING[name]["command"]]
    assert recorded == list(spec.command) and RECORDING[name]["diagnose_args"] == list(spec.diagnose_args)


@pytest.mark.parametrize("name", sorted(PARTS))
def test_every_recorded_line_is_a_valid_record(name):
    for line in RECORDING[name]["diagnose"]:
        record = from_dict(line)
        assert validate(record) == [], line


def test_verb_args_puts_the_extra_options_after_the_named_verbs_only():
    sys.path.insert(0, str(ROOT / "plugins"))
    import verb_args

    head = ["m.diagnostics", "diagnose,act", "--relay", "firmware_twin", "--"]
    assert verb_args.rewrite([*head, "act", "--device", "host"]) == ("m.diagnostics", ["act", "--relay", "firmware_twin", "--device", "host"])
    assert verb_args.rewrite([*head, "diagnose", "--device", "h"]) == ("m.diagnostics", ["diagnose", "--relay", "firmware_twin", "--device", "h"])
    assert verb_args.rewrite([*head, "describe"]) == ("m.diagnostics", ["describe"])
    with pytest.raises(SystemExit):
        verb_args.rewrite(["m.diagnostics", "act", "--relay", "firmware_twin"])  # no "--": refused, never guessed


def test_verb_args_runs_the_module_with_the_rewritten_argv(tmp_path):
    (tmp_path / "echo_args.py").write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n")
    done = subprocess.run([sys.executable, str(ROOT / "plugins" / "verb_args.py"), "echo_args", "act", "--relay", "firmware_twin", "--",
                           "act", "--device", "host"], capture_output=True, text=True, cwd=tmp_path, env={"PYTHONPATH": str(tmp_path)})
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == ["act", "--relay", "firmware_twin", "--device", "host"]


@pytest.fixture(scope="module")
def host():
    host = Host(plugins_dir=FIXTURE, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton()))
    host.run_all_once()
    return host


@pytest.mark.parametrize("name", sorted(PARTS))
def test_each_part_is_its_own_row_under_the_computer_with_its_contract_page(host, name):
    row, page, tabs, model = PARTS[name]
    node = host.node(row)
    entity = node["entity"]
    assert entity["owner"] == name and entity["via"] == "host" and entity["identity"]["model"] == model
    assert node["contract_page"]["id"] == page and node["contract_page"]["problem"] == ""
    assert [section["title"] for section in node["contract_page"]["page"]["sections"]] == tabs
    assert node["checks"] and all(check["level"] == "ok" for check in node["checks"])


@pytest.mark.parametrize("name", ["driver_hikrobot", "driver_chnspec"])
def test_a_camera_row_says_it_is_the_twin(host, name):
    checks = {check["name"]: check for check in host.node(PARTS[name][0])["checks"]}
    assert checks["open"]["message"] == "open (firmware twin)"


def test_the_lamps_carry_their_three_acts_and_the_twin_as_their_address(host):
    node = host.node("host/lamps")
    assert [action["name"] for action in node["entity"]["actions"]] == ["switch_on", "switch_off", "identify"]
    assert node["entity"]["hardware_id"] == "firmware_twin"  # the twin's address: the confirm token a person's act passes
    assert node["contract_page"]["value"]["on"] is False


def test_the_recorded_acts_are_the_twins_answers_identify_included():
    """switch_on / switch_off / identify all answer on the twin. identify crashed in driver_iot_relay 3aba2a2 (diagnostics.act put
    LightPart.run's mappingproxy ``values`` into JSON); d0c2299 prints it, and this recording (e8d5852) is the proof it works."""

    acts = RECORDING["driver_iot_relay"]["act"]
    assert (acts["switch_on"]["exit"], acts["switch_on"]["run"][0]["values"]) == (0, {"on": True})
    assert (acts["switch_off"]["exit"], acts["switch_off"]["run"][0]["values"]) == (0, {"on": False})
    identify = acts["identify"]
    assert (identify["exit"], identify["stderr"]) == (0, "")
    assert identify["run"][0]["ok"] is True and identify["run"][0]["values"] == {"was_on": False, "flipped_to": True, "back_on": False, "seconds": 1.0}
    assert all(act["dry_run"][0]["dry_run"] and "firmware_twin" in act["dry_run"][0]["message"] for act in acts.values())


def test_the_lamps_are_the_switch_light_page_and_the_recording_keeps_no_old_key():
    """robot_drivers' SWITCH_LIGHT (driver_iot_relay e8d5852): describe declares it under "switch/light" and the readings carry that page."""

    entry = RECORDING["driver_iot_relay"]
    assert entry["describe"]["contract"] == "switch/light" and list(entry["describe"]["pages"]) == ["switch/light"]
    assert {record["page"] for record in entry["diagnose"] if record["record"] == "reading"} == {"switch/light"}
    assert '"light"' not in json.dumps(entry["describe"]["pages"]) and "firmware twin); the lamps are OFF" in json.dumps(entry["diagnose"])


@pytest.mark.parametrize("name", ["driver_hikrobot", "driver_chnspec"])
def test_camera_settings_are_config_lines_keyed_by_the_contracts_field_names(name):
    """driver_hikrobot c8f09eb / driver_chnspec 887db42: group "settings" lines named exposure_time (s) and gain (dB), the SDK-named
    duplicates gone; vendor-only nodes keep their own names under other groups."""

    config = [record for record in RECORDING[name]["diagnose"] if record["record"] == "config"]
    settings = {record["key"]: record for record in config if record["group"] == "settings"}
    assert {"exposure_time", "gain"} <= set(settings)
    assert (settings["exposure_time"]["unit"], settings["gain"]["unit"]) == ("s", "dB")
    assert not [key for key in settings if key[:1].isupper()]
    assert not [record for record in config if record["key"] in ("ExposureTime", "Gain", "ExposureTimeRaw")]
