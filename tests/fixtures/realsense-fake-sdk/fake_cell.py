"""RobotDx on the pilot cell's two D435s, FAKE (hardware off): the SHIPPED plugins.d/intel_rgbd.toml, its command and console
unchanged, against driver_realsense's own fake SDK and fake sysfs (fake_world.py, through sitecustomize.py).

    /usr/bin/python3 /home/bam/io-diagnostics/tests/fixtures/realsense-fake-sdk/fake_cell.py --port 8844

builds a fresh world under --world (default: a temp dir), writes the declaration to <world>/plugins.d, and runs
``io-diagnostics serve`` on tests/fixtures/plugins-two-realsense/machine.json inside the device-free sandbox
(arm_motion_bench no_device_run.py). Stdlib only: the world itself is built in driver_realsense's env.

The ONE change to the declaration: its ``pause_while`` / ``pause_tail_*`` lines are dropped, because they watch the real rack
queue (~/.local/state/rack/queue) and a real arm job tonight must not pause a fake camera. Everything else is byte-for-byte.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # the io-diagnostics checkout this file is in
SHIPPED = ROOT / "plugins.d" / "intel_rgbd.toml"
MACHINE = ROOT / "tests" / "fixtures" / "plugins-two-realsense" / "machine.json"
DRIVER = Path("/home/bam/driver_realsense")
SANDBOX = Path("/home/bam/arm_motion_bench/scripts/no_device_run.py")
WORLD_ENV = "IO_DIAGNOSTICS_FAKE_REALSENSE"
PAUSE = (re.compile(r"^pause_while(_json)? = \[.*?^\]\n", re.MULTILINE | re.DOTALL), re.compile(r"^pause_tail_(s|dirs) = .*\n", re.MULTILINE))


def declaration_without_pause(text: str) -> str:
    """The shipped declaration minus its rack-queue pause rules (module docstring), switched on; nothing else changes.

    WHY on (2026-12-11): intel_rgbd ships off since realsense_rgbd reads every USB RealSense through its like_keras deployment;
    the cell still proves intel_rgbd's own config path, as `--enable intel_rgbd` runs it."""

    for rule in PAUSE:
        text = rule.sub("", text)
    return re.sub(r"(?m)^enabled = false$", "enabled = true", text)


def build_world(world: Path) -> Path:
    """fake_world.build in driver_realsense's env (its fakes need its numpy and pytest)."""

    code = f"import sys; sys.path.insert(0, {str(HERE)!r}); import fake_world; fake_world.build(fake_world.Path({str(world)!r}))"
    subprocess.run(["uv", "run", "--quiet", "--project", str(DRIVER), "--extra", "real", "python", "-c", code],
                   check=True, cwd=str(DRIVER), env={k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"})
    plugins = world / "plugins.d"
    plugins.mkdir(exist_ok=True)
    (plugins / "intel_rgbd.toml").write_text(declaration_without_pause(SHIPPED.read_text()))
    return world


def environment(world: Path) -> dict[str, str]:
    """What the host (and so every plugin and console it starts) runs with: the seam's two variables."""

    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(HERE), env.get("PYTHONPATH", "")]))
    env[WORLD_ENV] = str(world)
    env["IO_DIAGNOSTICS_STATE_DIR"] = str(world / "state")  # never Stable's ~/.local/state/io-diagnostics
    return env


def serve_command(world: Path, port: int) -> list[str]:
    return ["/usr/bin/python3", "-I", str(SANDBOX), "--", "uv", "run", "--quiet", "--project", str(ROOT), "io-diagnostics", "serve",
            "--machine", str(MACHINE), "--plugins", str(world / "plugins.d"), "--port", str(port), "--no-udev"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=8844)
    parser.add_argument("--world", type=Path, default=None, help="where the fake world goes (default: a new temp dir)")
    args = parser.parse_args(argv)
    world = args.world or Path(tempfile.mkdtemp(prefix="robotdx-fake-d435s-"))
    build_world(world)
    state = world / "state"
    state.mkdir(exist_ok=True)
    print(f"fake world: {world}\nRobotDx: http://127.0.0.1:{args.port}/", flush=True)
    os.chdir(ROOT)
    command = serve_command(world, args.port)
    os.execvpe(command[0], command, environment(world))


if __name__ == "__main__":
    sys.exit(main())
