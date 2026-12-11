"""The joint page's sign (lane rack-gaps, 2026-12-11): which way a joint turns relative to its servo, and how that is known.

driver_moteus 61c9ae7 puts it on each BOARD's servo reading as ``sources["joint"] = {name, sign, sign_provenance, sign_source}``,
never on the joint entity (the record contract's Entity has no field for it and the host round-trips entities through it). The
host hands the joint's node the one its board (``joint.via``) carries, as ``joint_sign``, only when the names match. The drawing
is tests/test_one_dof_rack_pages.js.

    uv run --project /home/bam/io-diagnostics --group dev pytest -q tests/test_joint_sign.py
"""

from __future__ import annotations

import json
import sys

from test_host_support import FakeOs, SetClock, standard_skeleton
from test_joint_assembly import BOARD, FDCANUSB, FOLDER, JOINT, MOTOR, PLUGIN, SERVO_PAGE

from io_diagnostics.host import Host

SOURCE = "src/deployments/one_dof_test_rack/config/hardware.py Station('shoulder_free').board_sign"
READING = '''line(record="reading", path=at("can/11"), page="servo", expected_period_s=10, value={"name": ["can11_hinge"]})'''


def host_with(tmp_path, joint: dict | None) -> Host:
    sources = f', sources={{"joint": {joint!r}}}' if joint is not None else ""
    tmp_path.mkdir(parents=True, exist_ok=True)
    script = tmp_path / "moteus_sign.py"
    assert READING in PLUGIN
    script.write_text(PLUGIN.replace(READING, READING[:-1] + sources + ")"))
    directory = tmp_path / "plugins.d"
    directory.mkdir()
    pages = json.dumps(json.dumps({"servo": SERVO_PAGE}))
    (directory / "moteus.toml").write_text(
        f'name = "moteus_servo"\ncommand = ["{sys.executable}", "{script}", {pages}, "{FOLDER}"]\n'
        'timeout_s = 10\nperiod_s = 10\nmatches = ["usb:0483:5740"]\n')
    host = Host(plugins_dir=directory, clock=SetClock(1000.0), os_source=FakeOs(standard_skeleton(FDCANUSB)))
    host.run_all_once()
    return host


def test_the_joint_node_carries_its_boards_sign_provenance_and_source(tmp_path):
    joint = {"name": "can11_hinge", "sign": -1, "sign_provenance": "measured", "sign_source": SOURCE}
    host = host_with(tmp_path, joint)
    assert host.node(JOINT)["joint_sign"] == {"sign": -1, "provenance": "measured", "source": SOURCE, "board": BOARD}
    # only the joint gets it: the board and the motor are not joints
    assert host.node(BOARD)["joint_sign"] is None and host.node(MOTOR)["joint_sign"] is None


def test_an_unknown_provenance_reads_unstated_and_a_bad_sign_is_dropped(tmp_path):
    host = host_with(tmp_path, {"name": "can11_hinge", "sign": 1, "sign_provenance": "guessed"})
    assert host.node(JOINT)["joint_sign"] == {"sign": 1, "provenance": "unstated", "source": "", "board": BOARD}


def test_a_sign_that_is_not_plus_or_minus_one_shows_nothing(tmp_path):
    host = host_with(tmp_path, {"name": "can11_hinge", "sign": 2, "sign_provenance": "measured"})
    assert host.node(JOINT)["joint_sign"] is None


def test_a_board_reading_about_another_joint_or_without_one_gives_no_sign(tmp_path):
    assert host_with(tmp_path / "a", {"name": "wrist_free", "sign": -1, "sign_provenance": "measured"}).node(JOINT)["joint_sign"] is None
    assert host_with(tmp_path / "b", None).node(JOINT)["joint_sign"] is None
