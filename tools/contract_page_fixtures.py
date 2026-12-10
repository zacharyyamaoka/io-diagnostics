"""Write the contract-page fixtures RobotDx's renderer is tested on: robot_models' SERVO and CAMERA_RGBD pages as JSON, each
with a reading, encoded by the same functions a driver uses (driver_computer.pages). RobotDx itself never imports robot_models.

    uv run --project /home/bam/driver_computer python /home/bam/io-diagnostics/tools/contract_page_fixtures.py

Writes tests/fixtures/plugins-contract-pages/contract_pages.json: {"pages": {id: page}, "readings": {id: value}}. The camera page
carries a part's Custom panel ("obsbot.gimbal_pad") added with Page.add, which no RobotDx plugin draws: the renderer must skip
it and keep every standard panel.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from robot_models.interfaces import CAMERA_RGBD, SERVO, IdealCamera, IdealServo
from robot_models.interfaces.page import Custom, Section
from robot_msgs.control import ServoCommand

from driver_computer.pages import page_json, plain

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "plugins-contract-pages" / "contract_pages.json"


def main() -> int:
    servo = IdealServo("j2")
    servo.read()
    for step in range(40):  # a slow move, so the reading is not all zeros
        servo.command(ServoCommand(name=("j2",), position=np.array([0.6 * step / 40]), velocity=np.zeros(1)))
    servo_value = plain(servo.read())
    camera_value = plain(IdealCamera("d405", "rgbd").read())  # the pixel arrays become {"shape", "dtype"}: a payload
    gimbal = Section("Gimbal", (Custom(title="Gimbal pad", plugin="obsbot.gimbal_pad", side_effect="moves"),))
    pages = {"servo": page_json(SERVO.page, SERVO), "camera/rgbd": page_json(CAMERA_RGBD.page.add(gimbal), CAMERA_RGBD)}
    OUT.write_text(json.dumps({"pages": pages, "readings": {"servo": servo_value, "camera/rgbd": camera_value}}, indent=1) + "\n")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
