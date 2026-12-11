"""Writes three_parts_recording.json beside it: what the SHIPPED declarations plugins.d/driver_hikrobot.toml, driver_chnspec.toml and
driver_iot_relay.toml print, run exactly as the host runs them (their `command`, the verb, `--device`, their `diagnose_args`), each
driver as it is on its main (unmodified), on its firmware twin. Per plugin: `describe`, one `diagnose`, and for the lamps every
action's dry run and twin run. The replay (three_parts_replay.py) re-delivers it with no driver installed.

Every command runs behind the device-free sandbox (no /dev, no network but loopback), so nothing reaches the hyper box even if a
declaration were wrong. Stdlib; run with the system python:

    env -u VIRTUAL_ENV /usr/bin/python3 -I /home/bam/io-diagnostics/tests/fixtures/plugins-three-parts/make_recording.py

WHY a recording and not the drivers live in the tests (lane three-parts, 2026-12-10): the drivers' environments (vendor SDK
stand-ins, robot_models) are theirs; io-diagnostics' tests stay stdlib + pytest, as tests/fixtures/plugins-fivebar does.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SANDBOX = ["/usr/bin/python3", "-I", "/home/bam/arm_motion_bench/scripts/no_device_run.py", "--"]
NAMES = ("driver_hikrobot", "driver_chnspec", "driver_iot_relay")
DEVICE = "@DEVICE@"  # the replay puts the host's --device back here (the drivers root their paths at `device or "host"`)
OUT = HERE / "three_parts_recording.json"

sys.path.insert(0, str(ROOT))
from io_diagnostics.plugins import load_plugin  # noqa: E402


def run(spec, *args: str, allow_crash: bool = False) -> tuple[int, list[dict], str]:
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    done = subprocess.run([*SANDBOX, *spec.command, *args], cwd=spec.cwd, env=env, capture_output=True, text=True, timeout=180)
    lines = [json.loads(line) for line in done.stdout.splitlines() if line.strip().startswith("{")]
    last_err = (done.stderr.strip().splitlines() or [""])[-1]
    if done.returncode not in (0, 3) and not allow_crash:
        raise SystemExit(f"{spec.name} {args[0]} exited {done.returncode}: {done.stderr[-2000:]}")
    return done.returncode, lines, last_err


def git_head(path: Path) -> str:
    return subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()


def main() -> None:
    recording = {}
    for name in NAMES:
        spec, notes = load_plugin(ROOT / "plugins.d" / f"{name}.toml")
        assert not notes, notes
        _, describe, _ = run(spec, "describe")
        _, diagnose, _ = run(spec, "diagnose", "--device", DEVICE, *spec.diagnose_args)
        entry = {"driver_commit": git_head(Path(spec.cwd)), "command": [*spec.command], "diagnose_args": [*spec.diagnose_args],
                 "describe": describe[0], "diagnose": diagnose, "act": {}}
        for action in describe[0].get("actions", []):
            _, dry, _ = run(spec, "act", "--device", DEVICE, "--action", action["name"], "--dry-run")
            token = dry[0]["confirm_token"]
            # WHY allow_crash: a driver bug is recorded as the driver shows it (exit 1, its last stderr line), never smoothed over;
            # driver_iot_relay 3aba2a2's identify crashes (diagnostics.act puts LightPart.run's mappingproxy values into JSON).
            code, real, stderr = run(spec, "act", "--device", DEVICE, "--action", action["name"], "--confirm", token, allow_crash=True)
            entry["act"][action["name"]] = {"dry_run": dry, "run": real, "exit": code, "stderr": stderr, "confirm_token": token}
        recording[name] = entry
    text = json.dumps(recording, indent=1).replace(str(ROOT), "{root}")
    OUT.write_text(text + "\n")
    print(f"wrote {OUT} ({len(text)} bytes)")


if __name__ == "__main__":
    main()
