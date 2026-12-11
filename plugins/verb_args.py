"""Run a driver's RobotDx plugin module with extra options added to the verbs you name (stdlib, runs in the driver's own env).

    python verb_args.py MODULE VERBS EXTRA... -- <the host's verb and its options>

    python verb_args.py driver_iot_relay.diagnostics diagnose,act --relay firmware_twin -- act --device host --action switch_on
    -> python -m driver_iot_relay.diagnostics act --relay firmware_twin --device host --action switch_on

WHY (lane three-parts, 2026-12-10): a declaration's ``diagnose_args`` reach only ``diagnose``; a person's ``act`` gets none. The
lamps' driver (driver_iot_relay) defaults BOTH verbs to the real relay server on the hyper box (``--relay
http://192.168.1.66:8765``), so a twin-only declaration needs the transport on ``act`` too, or a person's "Switch on" from a twin
row would reach the real lamps. A wrapper here keeps the host's plugin contract (plugins.py) unchanged and the driver repo
untouched; a host-level ``act_args`` key would replace it.

Verbs not named (``describe``) pass through unchanged. The wrapper's own folder is taken off ``sys.path`` before the module runs.
"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def rewrite(argv: list[str]) -> tuple[str, list[str]]:
    """``[MODULE, VERBS, *EXTRA, "--", VERB, *OPTIONS]`` -> ``(MODULE, [VERB, *EXTRA if VERB is named, *OPTIONS])``."""

    if len(argv) < 3 or "--" not in argv[2:]:
        raise SystemExit("usage: verb_args.py MODULE VERBS EXTRA... -- VERB [OPTIONS...]")
    module, verbs, rest = argv[0], {verb for verb in argv[1].split(",") if verb}, argv[2:]
    cut = rest.index("--")
    extra, host = rest[:cut], rest[cut + 1:]
    if host and host[0] in verbs:
        host = [host[0], *extra, *host[1:]]
    return module, host


def main() -> None:
    module, args = rewrite(sys.argv[1:])
    sys.path[:] = [entry for entry in sys.path if entry and Path(entry).resolve() != HERE]
    sys.argv = [module, *args]
    runpy.run_module(module, run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
