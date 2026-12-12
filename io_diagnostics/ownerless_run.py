"""How RobotDx runs an owner-free utility (PEP 0018): in robot_drivers' ONE runner stack, as a subprocess.

    <runner python> -I -c <SHIM> <driver repo> <module> --device <name> --utility <u> [--node <path>] [--new-id N] [--dry-run]

The runner is robot_drivers' own interpreter (``$IO_DIAGNOSTICS_RUNNER_PYTHON``, default ``~/robot_drivers/.venv/bin/python3``);
the shim calls ``robot_drivers.launcher.compose(<repo>)`` (the driver's ``src`` in front, its ``.venv`` site-packages behind the
runner's own) and runs ``<module>`` as ``__main__`` with the argv after it. WHY (PEP 0018 fix lane, 2026-12-11; robot_drivers PEP
0006 amendment "one runner stack"): the launcher runs every owner this way, and a deployed driver
(``~/.local/share/robot-drivers/drivers/<name>``, pinned by ``robot-drivers deploy``) need not carry an env of its own; running
``<driver>/.venv/bin/python`` refused NotInstalled there and mixed the driver's older robot_msgs with a newer robot_drivers.
RobotDx itself never imports a driver or robot_drivers: this is a subprocess.

Stdlib only.
"""

from __future__ import annotations

import os
from pathlib import Path

RUNNER_ENV = "IO_DIAGNOSTICS_RUNNER_PYTHON"

# WHY PYTHONPATH for the children: a utility's steps start ``sys.executable -m moteus.moteus_tool`` / ``-m driver_moteus.diagnostics``;
# sys.executable is the runner, which has neither, so a child gets the same driver paths (there the driver's site-packages precede
# the runner's: a vendor-tool child runs against the driver's own pins, as it did from the driver's env)
# WHY a refusal line when the runner and the driver's env differ in Python minor: its compiled libraries would not load; the
# module's contract is one UtilityResult line, exit 2 = refused (robot_drivers.launcher.runner_version_problem says why)
SHIM = """import json, os, runpy, sys
from robot_drivers import launcher
repo, module = sys.argv[1], sys.argv[2]
problem = launcher.runner_version_problem(repo)
if problem:
    rest = sys.argv[3:]
    name = rest[rest.index("--utility") + 1] if "--utility" in rest[:-1] else ""
    print(json.dumps({"name": name, "ok": False, "message": problem, "dry_run": "--dry-run" in rest, "values": {}}))
    raise SystemExit(2)
launcher.compose(repo)
front, back = launcher.driver_paths(repo)
os.environ["PYTHONPATH"] = os.pathsep.join([*front, *back, *filter(None, [os.environ.get("PYTHONPATH")])])
sys.argv = [module, *sys.argv[3:]]
runpy.run_module(module, run_name="__main__", alter_sys=True)
"""


def runner_python() -> Path:
    """robot_drivers' interpreter: ``$IO_DIAGNOSTICS_RUNNER_PYTHON``, else ``~/robot_drivers/.venv/bin/python3``."""

    return Path(os.environ.get(RUNNER_ENV) or Path.home() / "robot_drivers" / ".venv" / "bin" / "python3").expanduser()


def argv(python: Path, repo: Path, module: str, *, device: str, utility: str, node: str | None = None, new_id: int | None = None,
         dry_run: bool = False) -> list[str]:
    """The whole command line, exactly what runs (the page's ``argv``)."""

    out = [str(python), "-I", "-c", SHIM, str(repo), module, "--device", device, "--utility", utility]
    if node is not None:
        out += ["--node", node]
    if new_id is not None:
        out += ["--new-id", str(new_id)]  # WHY passed through: set_id's new bus id (the module checks it)
    if dry_run:
        out.append("--dry-run")
    return out
