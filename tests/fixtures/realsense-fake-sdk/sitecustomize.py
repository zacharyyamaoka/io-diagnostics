"""THE test seam (lane rs-config, 2026-12-10): run the SHIPPED ``plugins.d/intel_rgbd.toml`` command and console, unchanged, on
driver_realsense's own fake SDK and fake sysfs (``fake_world.py``), with hardware off.

Active only when BOTH are set in the environment the host hands its plugins (``runner.plugin_env`` passes the host's own through):

    PYTHONPATH=<io-diagnostics>/tests/fixtures/realsense-fake-sdk
    IO_DIAGNOSTICS_FAKE_REALSENSE=<a world directory fake_world.build made>

and only in the two programs the declaration runs: ``python -m driver_realsense.diagnostics ...`` (taken over here: the same
``diagnostics.main`` with the world's Environment, then exit) and ``.../io_diagnostics/consoles/realsense_console.py`` (its SDK and
sysfs patched, then it runs as shipped). Any other Python that sees this PYTHONPATH (the host itself, uv's helpers) is untouched.
WHY a sitecustomize and not a driver edit: the brief keeps driver_realsense unchanged, and its Environment has no env-var switch.
"""

import os
import sys

_world = os.environ.get("IO_DIAGNOSTICS_FAKE_REALSENSE", "")
_argv = list(getattr(sys, "orig_argv", []))
if _world:
    if "-m" in _argv and _argv[_argv.index("-m") + 1:_argv.index("-m") + 2] == ["driver_realsense.diagnostics"]:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import fake_world

        _code = fake_world.run_diagnostics(fake_world.Path(_world), _argv[_argv.index("-m") + 2:])
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(_code)  # WHY not sys.exit: SystemExit inside site is a fatal init error; the run is over, the module never runs
    if any(part.endswith("io_diagnostics/consoles/realsense_console.py") for part in _argv):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import fake_world

        fake_world.patch_for_console(fake_world.Path(_world))
