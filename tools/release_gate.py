"""The release gate: the first `stable.build` step in stable-preview.json, so a red gate aborts a Stable promote.

    /usr/bin/python3 /home/bam/io-monitor/tools/release_gate.py --checkout /home/bam/io-monitor

Three checks, each must be green:

1. **Developer view + registry tests** (tests/test_developer_view.py) in this repo's own env.
2. **`robot-drivers check`** over every driver repo RobotDx reads (the deployed drivers by default, robot_drivers PEP 0006
   "deploy"; robot_drivers PEP 0005): schema, USB strings, agreement
   with each driver's discovery.MATCHES, and the plug-in replay of every recorded device.
3. **Parity**: robot_drivers' matcher (`robot-drivers match --json`) and this host's (io_diagnostics.developer) give every
   recorded plugged device (each driver repo's tests/data/plugged/*/) the same drivers at the same strength.

WHY a gate before Stable (Zach, 2026-12-11: "please make this kinda a stable release with a gate"): the switcher aborts a
promote on any build step's non-zero exit (stable_preview_switcher releases.build_release), so Stable never ships a registry
a driver or a matcher has broken. See docs/peps/0015-robotdx-reads-the-driver-registry-from-robot-driver.md.

Stdlib only; it opens no device (robot-drivers runs discovery behind the no-device sandbox).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
UV = os.environ.get("UV", str(Path.home() / ".local" / "bin" / "uv"))
ROBOT_DRIVERS = Path.home() / "robot_drivers"
TESTS = ("tests/test_developer_view.py", "tests/test_owner_names.py")


def step(title: str, command: list[str], cwd: Path) -> tuple[bool, str]:
    started = time.monotonic()
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    done = subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False)
    output = (done.stdout + done.stderr).strip()
    print(f"[{'PASS' if done.returncode == 0 else 'FAIL'}] {title}  ({time.monotonic() - started:.1f} s)")
    print("    $ " + " ".join(command))
    for line in output.splitlines()[-30:]:
        print(f"    {line}")
    return done.returncode == 0, output


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip("\x00\n ")
    except OSError:
        return ""


def host_claims(folder: Path, drivers: list[dict]) -> list[tuple[str, str]]:
    """This host's verdict on one recorded device: [(driver, strong|weak)], via io_diagnostics.developer._claim."""
    sys.path.insert(0, str(HERE))
    from io_diagnostics import developer  # noqa: PLC0415

    vid, pid, serial = _read(folder / "idVendor"), _read(folder / "idProduct"), _read(folder / "serial")
    busnum, devpath = _read(folder / "busnum"), _read(folder / "devpath")
    port = f"{busnum}-{devpath}" if busnum and devpath else ""
    key = f"usb:{vid}:{pid}" + (f":{serial}" if serial else "") + (f"@{port}" if port else "")
    row = {"keys": [key], "vendor": _read(folder / "manufacturer"), "product": _read(folder / "product")}
    return sorted((d["name"], "weak" if c["weak"] else "strong") for d in drivers if (c := developer._claim(row, d)))


def projects_of(roots: list[Path] | None) -> list[Path]:
    """The driver repos the gate covers: under --roots when given, else what RobotDx reads (the deployed drivers,
    `robot-drivers deploy`; dev checkouts under ~ when nothing is deployed)."""
    sys.path.insert(0, str(HERE))
    from io_facts import registry  # noqa: PLC0415

    globs = [Path(root) / "*" for root in roots] if roots else registry.roots_from_env()
    return registry.find_driver_projects(globs)


def parity(roots: list[Path] | None, robot_drivers: Path) -> tuple[bool, str]:
    sys.path.insert(0, str(HERE))
    from io_facts import registry  # noqa: PLC0415

    found = registry.read_projects(projects_of(roots))
    drivers = [d for d in found["drivers"] if not d.get("error")]
    folders = sorted({folder for d in drivers for folder in (Path(d["project"]) / "tests" / "data" / "plugged").glob("*/")
                      if (folder / "idVendor").is_file()})
    if not folders:
        print("[FAIL] parity: no recorded plugged device in any driver repo to compare on")
        return False, ""
    # WHY the folders before --roots: --roots takes every word after it
    # WHY no --roots by default: robot-drivers match then reads the same deployment RobotDx does (PEP 0006 "deploy")
    command = [UV, "run", "-q", "--project", str(robot_drivers), "--frozen", "robot-drivers", "match", "--json",
               *map(str, folders), *(["--roots", *map(str, roots)] if roots else [])]
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
                          env={key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"})
    if done.returncode != 0:
        print(f"[FAIL] parity: robot-drivers match failed: {done.stderr.strip()[-400:]}")
        return False, done.stderr
    theirs = {row["device"]: sorted((c["driver"], c["strength"]) for c in row["claims"]) for row in json.loads(done.stdout)}
    ok, lines = True, []
    for folder in folders:
        ours, other = host_claims(folder, drivers), theirs.get(str(folder), [])
        same = ours == other
        ok &= same and len(ours) == 1 and ours[0][1] == "strong"
        lines.append(f"    {'=' if same else '≠'} {folder.parent.parent.parent.parent.name}/{folder.name}: robot-drivers {other} · "
                     f"RobotDx {ours}")
    print(f"[{'PASS' if ok else 'FAIL'}] parity: {len(folders)} recorded devices, robot-drivers and RobotDx agree, each "
          "claimed strongly by exactly one driver" if ok else f"[FAIL] parity on {len(folders)} recorded devices")
    print("\n".join(lines))
    return ok, "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="release_gate")
    parser.add_argument("--checkout", type=Path, default=HERE, help="the io-monitor checkout whose env and tests run")
    parser.add_argument("--robot-drivers", type=Path, default=ROBOT_DRIVERS)
    parser.add_argument("--roots", nargs="*", type=Path, default=None,
                        help="folders whose */robot-driver.toml count (default: the deployed drivers, as RobotDx reads them)")
    args = parser.parse_args(argv)
    print(f"release gate · {time.strftime('%Y-%m-%d %H:%M:%S')} · source {HERE} · checkout {args.checkout}")
    results = [
        step("Developer view + registry tests", [UV, "run", "-q", "--project", str(args.checkout), "--frozen", "python", "-m", "pytest",
                                                 "-q", "-p", "no:cacheprovider", *(str(args.checkout / test) for test in TESTS)],
             args.checkout)[0],
        step("robot-drivers check (every registered driver)", [UV, "run", "-q", "--project", str(args.robot_drivers), "--frozen",
                                                              "robot-drivers", "check", *map(str, projects_of(args.roots))],
             args.robot_drivers)[0],
        parity(args.roots, args.robot_drivers)[0],
    ]
    verdict = all(results)
    print(f"\nrelease gate: {'GREEN' if verdict else 'RED'} ({sum(results)}/{len(results)} checks pass)")
    return 0 if verdict else 1


if __name__ == "__main__":
    raise SystemExit(main())
