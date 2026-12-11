"""The plugin registry: ``plugins.d/*.toml`` -> ``PluginSpec``, and which OS skeleton device each plugin diagnoses.

A plugin is an EXECUTABLE that speaks JSON lines (docs/build-plan-v1.md, "Plugin boundary"; format and examples:
plugins.d/README.md). WHY a declaration file instead of entry points: the driver's dependencies (moteus,
pyrealsense2) stay in the driver's own uv environment, so the host only needs an argv, a working directory and the
devices to hand it. The host never imports a driver.

    name = "moteus_servo"
    command = ["uv", "run", "--project", "/home/bam/bam_ws/...", "python", "-m", "moteus_servo.diagnostics"]
    cwd = "/home/bam/bam_ws"           # optional; default: this file's directory
    timeout_s = 20                     # one run's wall-clock limit
    period_s = 30                      # how often to run it per matched device
    matches = ["usb:0483:5740", "by-id:*fdcanusb*"]
    exclusive = "rack-bus"             # optional: never two runs of this group at once (queued, not failed)
    pause_while = ["~/.local/state/rack/queue/running/*.json"]  # optional: start nothing while a glob matches a path
    pause_tail_s = 180                 # optional, with pause_tail_dirs: ... nor this long after the newest file in them
    pause_tail_dirs = ["~/.local/state/rack/queue/done"]
    pause_while_json = [{glob = "~/.local/state/rack/queue/pending/*.json", match = {priority = 0, ready = true},
                         reason = "a p0 job is ready"}]  # optional: ... nor while a JSON file has these top-level values

A ``kind = "check"`` declaration instead runs any Monitoring Plugins (Nagios) command and attaches its one result to
``attach`` (``"host"``, a hardware_id or ``"rig:<name>"``): exit code = level (runner.run_check).

A skeleton device is the frozen lane-B dict ``{"bus", "id", "path", "label", "vendor", "product", "serial",
"parent", "attrs"}``; matching reads only those keys, defensively, so any OS source can feed it.
"""

from __future__ import annotations

import fnmatch
import glob
import json
import os
import re
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from io_diagnostics import ROOT

DEFAULT_TIMEOUT_S = 20.0
DEFAULT_PERIOD_S = 30.0
# WHY far longer than a diagnose: an act may flash firmware (rs-fw-update is given 300 s) or calibrate (~30-120 s);
# a diagnose timeout would kill it half-way. Used only by act, never by diagnose.
DEFAULT_ACT_TIMEOUT_S = 900.0
MATCH_KINDS = ("usb", "pci", "pci-class", "by-id", "tty", "v4l", "netdev", "host", "composite")
KNOWN_KEYS = {"name", "command", "cwd", "timeout_s", "period_s", "timeout", "period", "matches", "enabled", "replay", "env",
              "description", "diagnose_args", "exclusive", "act_timeout_s", "act_timeout", "kind", "attach", "pause_while",
              "pause_tail_s", "pause_tail_dirs", "pause_while_json", "console", "component", "registry"}
CONSOLE_KEYS = {"command", "entities", "backend", "panel", "verbs", "images", "syntax", "serial_flag", "serial_from"}
# WHY serial_from (lane camera-routes, 2026-12-10): a RealSense's USB serial is not its RealSense serial, and with two D435s on one
# host only the RealSense serial opens the right one. The driver already pairs the two (driver_realsense.diagnostics match_sdk:
# by physical port or an exact serial, never by elimination) and reports the RealSense serial as the entity's
# identity.serial_number; "identity" hands THAT to the console. "device" (the default) is the skeleton's USB serial, as before.
CONSOLE_SERIAL_FROM = ("device", "identity")
# WHY a syntax per console (2026-12-10, camera Command tabs): each device speaks its own line language (tview for moteus, the
# obsbot-agent verbs for the OBSBOT, the driver's Python calls for RealSense); the host refuses a bad line with that language's
# parser (io_diagnostics/consoles/<syntax>.py, stdlib) before it reaches the device. Default "tview" keeps moteus' files as they were.
CONSOLE_SYNTAXES = ("tview", "obsbot_agent", "rs_probe")
CONSOLE_BACKENDS = ("firmware_twin", "real")
# WHY two kinds: a "driver" speaks describe | diagnose | act in JSON lines; a "check" is ANY command that speaks the
# stock Monitoring Plugins API (exit 0/1/2/3, first stdout line, perfdata after "|"), so a simple check needs no code
# (round 3 brief, "CLI as the seam"; https://www.monitoring-plugins.org/doc/guidelines.html). A check has no matches:
# it declares the one entity its result attaches to.
KINDS = ("driver", "check")
# WHY a third declared kind (Zach, 2026-12-11: "from now on robotdx should only communicate to component via like keras component"):
# a "component" declaration names parts, not a driver's diagnostics module. The host runs ONE subscriber of its own
# (plugins/component_subscriber.py) that reads each part's like_keras component ports (current_state, current_config,
# diagnostics) and nothing else; it is then an ordinary "driver" spec to the runner (same verbs, same JSON lines), with
# ``via = "like_keras"``. docs/component-plugins.md, docs/peps/0012.
DECLARED_KINDS = (*KINDS, "component")
COMPONENT_KEYS = {"contract", "contracts", "parts", "groups", "wait_s", "owner", "owner_hint"}
PART_KEYS = {"entity", "title", "name", "driver", "args", "args_list", "attach", "ports", "hz", "hardware_id"}
SUBSCRIBER = ROOT / "plugins" / "component_subscriber.py"
# The drivers that have a like_keras component (robot_drivers.component puts them in robot_components' component of their
# type). Their own diagnostics subprocess is retired: a "driver" declaration that runs one is refused, naming the fix. A driver
# not listed here (cameras, the computer, the lamps) keeps its subprocess until it moves; add it here when it does.
# driver_obsbot (2026-12-11): its owner (driver_obsbot:from_device, a read-only idle part) is what RobotDx reads.
COMPONENT_DRIVERS = {"driver_moteus": "servo", "driver_obsbot": "camera/rgb"}
# WHY aliases: docs/build-plan-v1.md names the keys "timeout, period"; the lane spec and this README say timeout_s /
# period_s. Both mean seconds; the _s spelling wins when a file has both.
KEY_ALIASES = {"timeout_s": "timeout", "period_s": "period", "act_timeout_s": "act_timeout"}
_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


@dataclass(frozen=True)
class ConsoleSpec:
    """A plugin's Command-tab console (docs/command-v1.md): the process the host starts per entity, run with
    ``--entity <relative path> --device <id> --backend <backend>``, and which of its entities get the tab.

    WHY declared beside the plugin and not a verb of it: a console is a long-lived process that holds the device and
    owns the board's resend loop (docs/peps/0011), while the plugin's verbs are short, query-first runs. WHY ``backend``
    has no default: driver_moteus' ``Servo`` has none either; driving real hardware must be a word in this file."""

    command: tuple[str, ...]
    entities: tuple[str, ...]
    backend: str
    # the page's pieces (docs/command-v1.md): the GUI beside the console (web/detail/command.js registers "servo"; a camera's
    # viewer-style panel is the next) and the console's verb table (web/detail/verbs/<verbs>.js)
    panel: str = "servo"
    verbs: str = ""
    # the firmware twin's board image per board type: ``(robotparts id, dump path)`` pairs, e.g. a moteus c1's own dump. An entity
    # whose identity's model_id is listed starts the twin from that dump (``--model-id <id> --image <path>``); any other gets the
    # driver's default. WHY here and not in the page: the board type is the driver's report (model_id), the dump is data the plugin
    # declares; the page never knows a board type (lane moteus-parts, 2026-12-10).
    images: tuple[tuple[str, str], ...] = ()
    # the line language the host parses (io_diagnostics/consoles/<syntax>.py) and the flag that names the device's serial to a
    # real console (moteus: its fdcanusb's; a camera: its own)
    syntax: str = "tview"
    serial_flag: str = "--fdcanusb"
    serial_from: str = "device"

    def image_for(self, model_id: str) -> str:
        """The declared dump for this board type, or ""."""

        return next((path for model, path in self.images if model == model_id), "") if model_id else ""

    def accepts(self, rel: str) -> bool:
        """``rel`` (an entity's path under its device) matches one of ``entities``, segment by segment (``can/*``); ``"."`` is
        the device row itself (a camera is its own entity)."""

        parts = rel.split("/") if rel else []
        for pattern in self.entities:
            if pattern == ".":
                if not parts:
                    return True
                continue
            wanted = pattern.split("/")
            if len(wanted) == len(parts) and all(fnmatch.fnmatchcase(part, glob) for part, glob in zip(parts, wanted)):
                return True
        return False


class PluginConfigError(ValueError):
    """A ``plugins.d`` file the host refuses to load (the reason is shown in /api/v1/plugins)."""


def _hex(text: Any) -> str:
    return str(text or "").strip().lower().removeprefix("0x")


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return [str(value)]


def usb_ids(device: dict) -> tuple[str, str]:
    """``(vid, pid)`` of a USB skeleton device, read from whichever attribute names its source used."""

    attrs = device.get("attrs") or {}
    for vid_key, pid_key in (("vid", "pid"), ("idVendor", "idProduct"), ("vendor_id", "product_id")):
        if attrs.get(vid_key):
            return _hex(attrs.get(vid_key)), _hex(attrs.get(pid_key))
    usb_id = attrs.get("usb_id") or ""
    if ":" in usb_id:
        vid, _, pid = usb_id.partition(":")
        return _hex(vid), _hex(pid)
    found = re.match(r"^usb:([0-9a-fA-F]{4}):([0-9a-fA-F]{4})", str(device.get("id", "")))
    return (found[1].lower(), found[2].lower()) if found else ("", "")


@dataclass(frozen=True)
class Match:
    """One ``matches`` entry: ``"<kind>:<pattern>"`` (or ``{kind = "pattern"}`` in TOML)."""

    kind: str
    pattern: str
    # the USB strings a registry claim wants beside its ids (robot-driver.toml's manufacturer / product): a generic vid:pid
    # (0483:5740 is ST's VCP) with another string is not this driver's device. Empty = not asked.
    manufacturer: str = ""
    product: str = ""

    def text(self) -> str:
        words = [f"{self.kind}:{self.pattern}", *(f"{name} {value!r}" for name, value in
                                                    (("manufacturer", self.manufacturer), ("product", self.product)) if value)]
        return " + ".join(words)

    def accepts(self, device: dict) -> bool:
        for want, have in ((self.manufacturer, device.get("vendor")), (self.product, device.get("product"))):
            if want and want.lower() not in str(have or "").lower():
                return False
        attrs = device.get("attrs") or {}
        bus = device.get("bus")
        # WHY composite is its own kind, and the only one that sees a composite (docs/composition-v1.md section 4): a composite is
        # a name in a file, not a device, so no device glob may claim one and a composite pattern never claims a device
        if self.kind == "composite" or bus == "composite":
            return self.kind == "composite" and bus == "composite" and fnmatch.fnmatchcase(str(attrs.get("kind") or ""), self.pattern)
        # WHY host is its own kind, and the only one that sees the host: the Computer is THE host entity (Zach,
        # 2026-10-23: "we kinda have the Computer as an entity"); a device glob must never claim it by accident
        if self.kind == "host" or is_host(device):
            names = [str(device.get("label") or ""), str(device.get("id") or "")]
            return self.kind == "host" and is_host(device) and any(fnmatch.fnmatchcase(name, self.pattern) for name in names)
        if self.kind == "usb":
            if bus != "usb":
                return False
            want_vid, _, want_pid = self.pattern.lower().partition(":")
            vid, pid = usb_ids(device)
            return bool(vid) and fnmatch.fnmatchcase(vid, want_vid) and fnmatch.fnmatchcase(pid, want_pid or "*")
        if self.kind == "pci":
            if bus != "pci":
                return False
            want_vendor, _, want_device = self.pattern.lower().partition(":")
            vendor = _hex(attrs.get("vendor_id") or attrs.get("vendor"))
            product = _hex(attrs.get("device_id") or attrs.get("device"))
            return bool(vendor) and fnmatch.fnmatchcase(vendor, want_vendor) and fnmatch.fnmatchcase(product, want_device or "*")
        if self.kind == "pci-class":
            if bus != "pci":
                return False
            # lane B writes the 24-bit code as hex (attrs.class_code "0c0330") and its name (attrs.class); match either
            code = _hex(attrs.get("class_code") or attrs.get("pci_class"))
            if re.fullmatch(r"(0x)?[0-9a-fA-F]+", self.pattern) and code:
                return code.startswith(_hex(self.pattern))
            return any(fnmatch.fnmatch(str(text).lower(), self.pattern.lower()) for text in (attrs.get("class"), attrs.get("kind")) if text)
        # A by-id link, tty or video node usually belongs to a FUNCTION node (lane B hangs /dev/ttyACM0 under its USB
        # device), so these kinds also look at the device's function nodes: "by-id:*fdcanusb*" selects the fdcanusb.
        scopes = [device, *(device.get("functions") or [])]
        if self.kind == "by-id":
            links = [link for scope in scopes for link in _as_list((scope.get("attrs") or {}).get("by_id"))]
            return any(fnmatch.fnmatchcase(link, self.pattern) or fnmatch.fnmatchcase(Path(link).name, self.pattern) for link in links)
        if self.kind in ("tty", "v4l"):
            own_bus = "tty" if self.kind == "tty" else "v4l"
            nodes = []
            for scope in scopes:
                scope_attrs = scope.get("attrs") or {}
                nodes += _as_list(scope_attrs.get("ttys" if self.kind == "tty" else "video_nodes"))
                if scope.get("bus") == own_bus:
                    nodes += [str(scope.get("id", "")), str(scope.get("label", "")).split(" · ")[0], *_as_list(scope_attrs.get("devnode"))]
            return any(fnmatch.fnmatchcase(node, self.pattern) or fnmatch.fnmatchcase(Path(node).name, self.pattern) for node in nodes if node)
        if self.kind == "netdev":
            if bus != "net":
                return False
            names = [str(device.get("id", "")), str(device.get("label", "")), *_as_list(attrs.get("interface")), *_as_list(attrs.get("name"))]
            return any(fnmatch.fnmatchcase(name, self.pattern) for name in names if name)
        return False


def is_host(device: dict) -> bool:
    """The skeleton's host node (lane B: bus "host", attrs.kind "host"): the Computer itself."""

    return device.get("bus") == "host" or (device.get("attrs") or {}).get("kind") == "host"


def _match_from_bus_dict(item: dict) -> tuple[str, str]:
    """``{"bus": "usb", "vid": "8086", "pid": "0b*"}`` (the shape a plugin's ``describe`` may use) -> kind, pattern."""

    bus = str(item["bus"]).lower()
    if bus == "host":
        return "host", str(item.get("name") or "*")
    if bus == "composite":
        return "composite", str(item.get("kind") or item.get("name") or "*")
    if bus == "usb":
        return "usb", f"{item.get('vid', '*')}:{item.get('pid', '*')}"
    if bus == "pci":
        if item.get("class") or item.get("class_code"):
            return "pci-class", str(item.get("class_code") or item.get("class"))
        return "pci", f"{item.get('vendor', item.get('vendor_id', '*'))}:{item.get('device', item.get('device_id', '*'))}"
    if bus == "net":
        return "netdev", str(item.get("interface") or item.get("name") or "*")
    if bus in ("tty", "v4l"):
        return bus, str(item.get("devnode") or item.get("name") or "*")
    raise PluginConfigError(f"match {item!r}: bus {bus!r} must be host, composite, usb, pci, net, tty or v4l")


def registry_matches(path: Path, name: Any, roots: Any = None) -> tuple[Match, ...]:
    """The devices driver ``name`` claims, read from its own repo's robot-driver.toml through the driver registry
    (io_facts.registry, PEP 0015): one source for which device is whose. Raises PluginConfigError naming what is missing.

    WHY (2026-12-11, the plug-in chat: "replace plugins.d/moteus_servo.toml's hardcoded matches with a lookup ... so there's one
    source"): the Developer view, ``robot-drivers match`` and this host then agree on every device by construction."""

    from io_facts import registry

    if not isinstance(name, str) or not name:
        raise PluginConfigError(f"{path.name}: registry names the driver (a [[driver]] name in its robot-driver.toml)")
    projects = registry.find_driver_projects(registry.roots_from_env() if roots is None else roots)
    drivers = [row for project in projects for row in registry.declared_drivers(project) if row["name"] == name]
    if not drivers:
        raise PluginConfigError(f"{path.name}: driver {name!r} is not in the driver registry ({len(projects)} robot-driver.toml read)")
    found: list[Match] = []
    for item in drivers[0]["matches"]:
        transport, _, rest = item["key"].partition(":")
        if transport != "usb":
            continue  # WHY: only a USB claim names a device this host sees; can:pi3hat:N is a bus on a Pi
        ids = ":".join(rest.partition("@")[0].split(":")[:2])  # vid:pid (a serial or port the key pins is not a Match field)
        found.append(Match("usb", ids, str(item.get("manufacturer") or ""), str(item.get("product") or "")))
    if not found:
        raise PluginConfigError(f"{path.name}: driver {name!r} claims no USB device in its robot-driver.toml")
    return tuple(found)


def parse_match(item: Any) -> Match:
    if isinstance(item, dict) and "bus" in item:
        kind, pattern = _match_from_bus_dict(item)
    elif isinstance(item, dict) and len(item) == 1:
        (kind, pattern), = item.items()
    elif isinstance(item, str) and item.strip().lower() == "host":
        kind, pattern = "host", "*"  # `matches = ["host"]`: this computer, whatever its name
    elif isinstance(item, str) and ":" in item:
        kind, _, pattern = item.partition(":")
    else:
        raise PluginConfigError(f"match {item!r} must be '<kind>:<pattern>' with kind one of {MATCH_KINDS}")
    kind = str(kind).strip().lower()
    if kind not in MATCH_KINDS:
        raise PluginConfigError(f"match kind {kind!r} must be one of {MATCH_KINDS}")
    if not str(pattern).strip():
        raise PluginConfigError(f"match {item!r} has an empty pattern")
    return Match(kind, str(pattern).strip())


@dataclass(frozen=True)
class PluginSpec:
    name: str
    command: tuple[str, ...]
    cwd: Path
    file: Path
    timeout_s: float = DEFAULT_TIMEOUT_S
    # PEP 0016: the plugin reads a device's like_keras owner, whose own description is the device's COMPLETE layout every run,
    # so rows remembered from before (another layout, a retired driver) are never brought back (roster.restore)
    owner_layout: bool = False
    period_s: float = DEFAULT_PERIOD_S
    act_timeout_s: float = DEFAULT_ACT_TIMEOUT_S  # act only (firmware updates, calibration); diagnose uses timeout_s
    matches: tuple[Match, ...] = ()
    enabled: bool = True
    # WHY replay is declared, not inferred: a replay plugin re-delivers a RECORDING, so a "received" time in its
    # lines is the recorded receive time and the host keeps it; for a live plugin the host's own clock always
    # wins (staleness is judged on the observer's clock, docs/diagnostics-record-v0.md rule 2).
    replay: bool = False
    env: dict[str, str] = field(default_factory=dict)
    description: str = ""
    # WHY a separate list: options of the diagnose VERB (a driver's ``--passive``) must follow
    # ``diagnose --device <id>``; ``command`` holds only what goes before the verb.
    diagnose_args: tuple[str, ...] = ()
    # WHY a declared group: plugins that share one resource the OS cannot arbitrate for them (the rack bus lock is
    # flock LOCK_NB, so the loser FAILS) must take turns. The host runs at most one job (diagnose or act) per group
    # at a time, across plugins and across one plugin's devices; "" = no group, runs in parallel.
    exclusive: str = ""
    kind: str = "driver"  # driver | check (KINDS)
    # a check only: the entity its result lands on: "host" (the Computer), a hardware_id (usb:<vid>:<pid>:<serial>,
    # moteus:<uuid>, ...) or "rig:<rig name>" (a rig row of the expected setup)
    attach: str = ""
    # WHY a declared list of path globs (2026-11-16 05:42:42Z: a pick's look on the overhead D435 got "Device or resource busy"
    # mid arm session; the rig dispatcher's rule: nothing outside the arm session opens the camera while an arm job runs):
    # while one matches an existing path the host starts none of this plugin's processes (``pause_of``). Absolute, ``~`` expanded.
    pause_while: tuple[str, ...] = ()
    # WHY two more conditions (the rig dispatcher, 2026-11-16): a pick's look runs just BEFORE its rackq job starts, so running/
    # alone misses the moment that matters. A tail (paused for pause_tail_s after the newest file in pause_tail_dirs, on the wall
    # clock: file times are wall time) and JSON rules (a pending job file with priority 0 and ready true).
    pause_tail_s: float = 0.0
    pause_tail_dirs: tuple[str, ...] = ()
    pause_while_json: tuple["JsonPause", ...] = ()
    console: ConsoleSpec | None = None
    # how the host reaches the parts: "subprocess" (the driver's own diagnostics module) or "like_keras" (a kind = "component"
    # declaration: the host's subscriber reads the parts' component ports only)
    via: str = "subprocess"

    def accepts(self, device: dict) -> bool:
        return self.enabled and self.kind == "driver" and any(match.accepts(device) for match in self.matches)


# The code of a paused plugin's plugin-run check (host ``_mark_paused``); the tree lets it be an OK row's headline (tree.build_rows)
PAUSED_CODE = "PausedForArm"


@dataclass(frozen=True)
class JsonPause:
    """One ``pause_while_json`` rule: a JSON file matching ``glob`` whose top-level values equal every ``match`` value pauses."""

    glob: str
    match: tuple[tuple[str, Any], ...]
    reason: str = ""  # the row's words, "a p0 job is ready"; the matching file's name follows in brackets


@dataclass(frozen=True)
class Pause:
    """Why a plugin is paused now: the file that says so, and plain words for the row (``reason``)."""

    path: str
    reason: str


def _expand(text: str, here: Path) -> str:
    # {python}: the host's own interpreter, so a stdlib-only plugin (the fixture) runs in uv's 3.14 and the tray's
    # system 3.12 alike; {root}: the io-diagnostics checkout; {here}: the declaring file's directory.
    return text.replace("{python}", sys.executable).replace("{root}", str(ROOT)).replace("{here}", str(here))


def _absolute_paths(path: Path, key: str, values: Any) -> list[str]:
    """A declaration's list of absolute (or ``~``) paths or globs, ``~`` expanded; raises PluginConfigError otherwise."""

    if not isinstance(values, list) or not values or not all(isinstance(value, str) and value for value in values):
        raise PluginConfigError(f"{path.name}: {key} must be a list of absolute paths, got {values!r}")
    expanded = [os.path.expanduser(value) for value in values]
    relative_paths = [value for value in expanded if not os.path.isabs(value)]
    if relative_paths:
        raise PluginConfigError(f"{path.name}: {key} must be absolute (or start with ~), got {relative_paths[0]!r}")
    return expanded


def load_plugin(path: Path) -> tuple[PluginSpec, list[str]]:
    """One declaration file -> its spec and non-fatal notes (unknown keys). Raises PluginConfigError."""

    try:
        data = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise PluginConfigError(f"{path.name}: {type(error).__name__}: {error}") from error
    notes = [f"{path.name}: unknown key {key!r} ignored" for key in sorted(set(data) - KNOWN_KEYS)]
    here = path.resolve().parent
    name = data.get("name")
    if not isinstance(name, str) or not _NAME.match(name):
        raise PluginConfigError(f"{path.name}: name must be a word ([A-Za-z0-9_.-]), got {name!r}")
    command = data.get("command")
    if isinstance(command, str):
        raise PluginConfigError(f"{path.name}: command must be an argv list (no shell), got a string")
    if not isinstance(command, list) or not command or not all(isinstance(part, str) and part for part in command):
        raise PluginConfigError(f"{path.name}: command must be a non-empty list of strings")
    cwd = Path(_expand(str(data.get("cwd", here)), here))
    cwd = cwd if cwd.is_absolute() else (here / cwd).resolve()
    argv = [_expand(part, here) for part in command]
    if "/" in argv[0] and not Path(argv[0]).is_absolute():
        argv[0] = str((cwd / argv[0]).resolve())
    numbers = {}
    for key, default in (("timeout_s", DEFAULT_TIMEOUT_S), ("period_s", DEFAULT_PERIOD_S),
                         ("act_timeout_s", DEFAULT_ACT_TIMEOUT_S)):
        value = data.get(key, data.get(KEY_ALIASES[key], default))
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
            raise PluginConfigError(f"{path.name}: {key} must be a positive number, got {value!r}")
        numbers[key] = float(value)
    raw_matches = data.get("matches", [])
    if not isinstance(raw_matches, list):
        raise PluginConfigError(f"{path.name}: matches must be a list")
    try:
        matches = tuple(parse_match(item) for item in raw_matches)
    except PluginConfigError as error:
        raise PluginConfigError(f"{path.name}: {error}") from error
    if "registry" in data:
        if raw_matches:
            raise PluginConfigError(f"{path.name}: a declaration takes its matches from the registry or lists them, not both")
        matches = registry_matches(path, data["registry"])
        raw_matches = [match.text() for match in matches]
    env = data.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(value, str) for value in env.values()):
        raise PluginConfigError(f"{path.name}: env must be a table of strings")
    for flag in ("enabled", "replay"):
        if flag in data and not isinstance(data[flag], bool):
            raise PluginConfigError(f"{path.name}: {flag} must be true or false")
    diagnose_args = data.get("diagnose_args", [])
    if not isinstance(diagnose_args, list) or not all(isinstance(part, str) and part for part in diagnose_args):
        raise PluginConfigError(f"{path.name}: diagnose_args must be a list of strings")
    exclusive = data.get("exclusive", "")
    if not isinstance(exclusive, str) or (exclusive and not _NAME.match(exclusive)):
        raise PluginConfigError(f"{path.name}: exclusive must be a group name ([A-Za-z0-9_.-]), got {exclusive!r}")
    kind = data.get("kind", "driver")
    if kind not in DECLARED_KINDS:
        raise PluginConfigError(f"{path.name}: kind must be one of {DECLARED_KINDS}, got {kind!r}")
    via = "subprocess"
    if kind == "component":
        argv = [*argv, str(SUBSCRIBER), "--component", _component_json(path, data, name, numbers["period_s"], raw_matches)]
        kind, via = "driver", "like_keras"
    elif "component" in data:
        raise PluginConfigError(f"{path.name}: a [component] table needs kind = \"component\"")
    elif kind == "driver":
        _refuse_retired_driver(path, argv)
    attach = data.get("attach", "")
    if kind == "check":
        if not isinstance(attach, str) or not attach.strip():
            raise PluginConfigError(f"{path.name}: a check needs attach: \"host\", a hardware_id, or \"rig:<rig name>\"")
        if raw_matches or diagnose_args or "act_timeout_s" in data or "act_timeout" in data or "replay" in data:
            raise PluginConfigError(f"{path.name}: a check takes no matches, diagnose_args, act_timeout_s or replay "
                                    "(it attaches to one entity, and its command is run as written)")
    elif "attach" in data:
        raise PluginConfigError(f"{path.name}: attach is for kind = \"check\"; a driver declares matches")
    pause_while = data.get("pause_while", [])
    if not isinstance(pause_while, list) or not all(isinstance(pattern, str) and pattern for pattern in pause_while):
        raise PluginConfigError(f"{path.name}: pause_while must be a list of path globs")
    pause_while = [os.path.expanduser(pattern) for pattern in pause_while]
    relative_globs = [pattern for pattern in pause_while if not os.path.isabs(pattern)]
    if relative_globs:
        raise PluginConfigError(f"{path.name}: pause_while globs must be absolute (or start with ~), got {relative_globs[0]!r}")
    tail_s, tail_dirs = data.get("pause_tail_s"), data.get("pause_tail_dirs")
    if (tail_s is None) != (tail_dirs is None):
        raise PluginConfigError(f"{path.name}: pause_tail_s and pause_tail_dirs go together")
    if tail_s is not None:
        if isinstance(tail_s, bool) or not isinstance(tail_s, (int, float)) or not tail_s > 0:
            raise PluginConfigError(f"{path.name}: pause_tail_s must be a positive number, got {tail_s!r}")
        tail_dirs = _absolute_paths(path, "pause_tail_dirs", tail_dirs)
    json_rules = []
    for rule in data.get("pause_while_json", []) if isinstance(data.get("pause_while_json", []), list) else [None]:
        if not isinstance(rule, dict) or set(rule) - {"glob", "match", "reason"} or not isinstance(rule.get("match"), dict) \
                or not rule["match"] or not all(isinstance(value, (str, int, float, bool)) for value in rule["match"].values()) \
                or not isinstance(rule.get("reason", ""), str):
            raise PluginConfigError(f"{path.name}: pause_while_json must be a list of {{glob = \"/abs/*.json\", match = {{key = value, ...}}, "
                                    f"reason = \"...\"}} with plain values, got {rule!r}")
        [glob_text] = _absolute_paths(path, "pause_while_json glob", [rule.get("glob")])
        json_rules.append(JsonPause(glob_text, tuple(rule["match"].items()), rule.get("reason", "")))
    console = _console(path, data.get("console"), here, cwd)
    spec = PluginSpec(name=name, command=tuple(argv), cwd=cwd, file=path.resolve(), matches=matches,
                      owner_layout=data.get("kind") == "component" and bool((data.get("component") or {}).get("owner")),
                      enabled=data.get("enabled", True), replay=data.get("replay", False),
                      env={key: _expand(value, here) for key, value in env.items()},
                      description=str(data.get("description", "")),
                      diagnose_args=tuple(_expand(part, here) for part in diagnose_args), exclusive=exclusive, kind=kind,
                      attach=str(attach).strip(), pause_while=tuple(pause_while),
                      pause_tail_s=float(tail_s or 0.0), pause_tail_dirs=tuple(tail_dirs or ()), pause_while_json=tuple(json_rules),
                      console=console, via=via, **numbers)
    return spec, notes


def _refuse_retired_driver(path: Path, argv: list[str]) -> None:
    """A "driver" declaration that runs the diagnostics of a driver that has a like_keras component is refused (Zach,
    2026-12-11): RobotDx reaches that driver only through its component."""

    for driver, contract in COMPONENT_DRIVERS.items():
        # WHY the diagnostics module, not any word naming the driver: obsbot_door.toml runs the obsbot-net LAN door (the mini
        # PC's camera) from driver_obsbot's project, which is not the retired subprocess.
        if any(re.search(rf"(^|[/\s]){driver}[./]diagnostics(\.py)?$", part) for part in argv):
            raise PluginConfigError(
                f"{path.name}: {driver} has a like_keras component ({contract!r}), and RobotDx talks to it only through that "
                f"component's ports (Zach, 2026-12-11); its own diagnostics subprocess is retired. Declare kind = \"component\" "
                "with [[component.parts]] instead (plugins.d/README.md, docs/component-plugins.md)")


def _component_json(path: Path, data: dict, name: str, period_s: float, matches: list) -> str:
    """The ``[component]`` table, checked, as the subscriber's ``--component`` JSON. Raises PluginConfigError."""

    table = data.get("component")
    if not isinstance(table, dict) or set(table) - COMPONENT_KEYS:
        raise PluginConfigError(f"{path.name}: kind = \"component\" needs a [component] table of {sorted(COMPONENT_KEYS)}")
    if not isinstance(table.get("contract"), str) or not table["contract"]:
        raise PluginConfigError(f"{path.name}: component.contract names the parts' robot_drivers contract (\"servo\")")
    parts = table.get("parts", [])
    owner = table.get("owner")
    if owner is not None and (not isinstance(owner, str) or ":" not in owner):
        raise PluginConfigError(f"{path.name}: component.owner names the driver's owner deployment builder as \"module:Callable\"")
    if not isinstance(parts, list) or (not parts and not owner):
        raise PluginConfigError(f"{path.name}: a component declaration lists its parts as [[component.parts]], or names its "
                                "owner = \"module:Callable\" (the driver's like_keras owner: its components are the parts, PEP 0016)")
    for part in parts:
        if not isinstance(part, dict) or set(part) - PART_KEYS or not isinstance(part.get("entity"), str) or not part["entity"]:
            raise PluginConfigError(f"{path.name}: each [[component.parts]] has an entity path and only {sorted(PART_KEYS)}, got {part!r}")
        if bool(part.get("driver")) == bool(part.get("attach")):
            raise PluginConfigError(f"{path.name}: part {part['entity']!r} names exactly one of driver = \"module:Callable\" "
                                    "(RobotDx runs its component) or attach = \"unix:...\" (a running deployment's ports)")
    if "console" in data and data["console"] is not None and not isinstance(data["console"], dict):
        raise PluginConfigError(f"{path.name}: console must be a table")
    return json.dumps({**table, "plugin": name, "period_s": period_s, "matches": matches}, sort_keys=True)


def _console(path: Path, table: Any, here: Path, cwd: Path) -> ConsoleSpec | None:
    """The ``[console]`` table, checked; None when the plugin declares none. Raises PluginConfigError."""

    if table is None:
        return None
    if not isinstance(table, dict) or set(table) - CONSOLE_KEYS:
        raise PluginConfigError(f"{path.name}: console is a table of {sorted(CONSOLE_KEYS)}, got {table!r}")
    command = table.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(part, str) and part for part in command):
        raise PluginConfigError(f"{path.name}: console.command must be a non-empty argv list")
    entities = table.get("entities")
    if not isinstance(entities, list) or not entities or not all(isinstance(item, str) and item for item in entities):
        raise PluginConfigError(f"{path.name}: console.entities must be a list of entity path globs (\"can/*\")")
    backend = table.get("backend")
    if backend not in CONSOLE_BACKENDS:
        raise PluginConfigError(f"{path.name}: console.backend must be one of {CONSOLE_BACKENDS} (no default), got {backend!r}")
    argv = [_expand(part, here) for part in command]
    if "/" in argv[0] and not Path(argv[0]).is_absolute():
        argv[0] = str((cwd / argv[0]).resolve())
    panel, verbs = table.get("panel", "servo"), table.get("verbs", "")
    if not isinstance(panel, str) or not _NAME.match(panel) or not isinstance(verbs, str) or (verbs and not _NAME.match(verbs)):
        raise PluginConfigError(f"{path.name}: console.panel and console.verbs are names ([A-Za-z0-9_.-])")
    images = table.get("images", {})
    if not isinstance(images, dict) or not all(isinstance(key, str) and key and isinstance(value, str) and value
                                               for key, value in images.items()):
        raise PluginConfigError(f"{path.name}: console.images is a table of robotparts id = \"dump path\"")
    resolved = []
    for model_id, image in images.items():
        image = _expand(image, here)
        resolved.append((model_id, image if Path(image).is_absolute() else str((cwd / image).resolve())))
    syntax, serial_flag = table.get("syntax", "tview"), table.get("serial_flag", "--fdcanusb")
    if syntax not in CONSOLE_SYNTAXES:
        raise PluginConfigError(f"{path.name}: console.syntax must be one of {CONSOLE_SYNTAXES}, got {syntax!r}")
    if not isinstance(serial_flag, str) or not re.match(r"^--[a-z][a-z0-9-]*$", serial_flag):
        raise PluginConfigError(f"{path.name}: console.serial_flag is a long option (\"--serial\"), got {serial_flag!r}")
    serial_from = table.get("serial_from", "device")
    if serial_from not in CONSOLE_SERIAL_FROM:
        raise PluginConfigError(f"{path.name}: console.serial_from must be one of {CONSOLE_SERIAL_FROM}, got {serial_from!r}")
    return ConsoleSpec(tuple(argv), tuple(entities), backend, panel, verbs, tuple(resolved), syntax=syntax, serial_flag=serial_flag,
                       serial_from=serial_from)


def shown_path(path: str) -> str:
    """``path`` with ``~`` for the home directory, as a row shows it."""

    home = str(Path.home())
    return "~" + path[len(home):] if path.startswith(home + "/") else path


def _same(value: Any, wanted: Any) -> bool:
    """JSON equality that keeps bool and number apart: ``"priority": false`` is not priority 0, ``"ready": 1`` is not ready."""

    if isinstance(value, bool) or isinstance(wanted, bool):
        return isinstance(value, bool) and isinstance(wanted, bool) and value == wanted
    return value == wanted


def pause_of(spec: PluginSpec, now: float | None = None) -> Pause | None:
    """Why the plugin must start nothing now, or None (it may run). ``now``: the wall clock (file times are wall time).

    In order: a ``pause_while`` glob matches an existing path; a ``pause_while_json`` file has every ``match`` value (a file that
    does not parse, e.g. one being written, is skipped); the newest file in ``pause_tail_dirs`` is younger than ``pause_tail_s``.
    A few globs, small reads and one directory listing per tail directory: cheap enough to ask before every process."""

    for pattern in spec.pause_while:
        found = sorted(glob.glob(pattern))
        if found:
            return Pause(found[0], f"an arm job is running ({shown_path(found[0])})")
    for rule in spec.pause_while_json:
        for found in sorted(glob.glob(rule.glob)):
            try:
                data = json.loads(Path(found).read_text())
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and all(key in data and _same(data[key], wanted) for key, wanted in rule.match):
                return Pause(found, f"{rule.reason or 'a job file matches'} ({Path(found).stem})")
    if spec.pause_tail_s > 0:
        newest, newest_path = None, ""
        for directory in spec.pause_tail_dirs:
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        try:
                            if entry.is_file():
                                mtime = entry.stat().st_mtime
                                if newest is None or mtime > newest:
                                    newest, newest_path = mtime, entry.path
                        except OSError:
                            continue  # gone between the listing and the stat (moved from running/ to done/)
            except OSError:
                continue
        now = time.time() if now is None else now
        if newest is not None and now - newest < spec.pause_tail_s:
            ended = time.strftime("%H:%M:%S", time.localtime(newest))
            return Pause(newest_path, f"within {spec.pause_tail_s:g} s of the last arm job (ended {ended})")
    return None


# WHY these: what a plugin's ``describe`` is made of is its Python source. The newest modification time and the number of files
# are the cheapest signal that cannot miss an edit (a deletion changes the count); a build directory or a virtual environment
# would change under a running driver without the driver changing.
SOURCE_SKIP_DIRS = frozenset({"__pycache__", "node_modules", "tests", "test", "build", "dist"})


def source_stamp(spec: PluginSpec) -> tuple[int, int] | None:
    """``(newest mtime in ns, file count)`` of the plugin's Python source, or None when it has none the host can see.

    The source is the ``.py`` files under the plugin's ``cwd`` project's ``src/`` (the whole ``cwd`` when it has no ``src/``),
    and any ``.py`` file the command itself names (a script plugin). Hidden directories (``.venv``, ``.git``) and tests are
    skipped. A change of this stamp is the host's cue to ask ``describe`` again (``Host.check_plugin_sources``)."""

    roots: list[Path] = []
    project = spec.cwd / "src" if (spec.cwd / "src").is_dir() else spec.cwd
    if project.is_dir():
        roots.append(project)
    for argument in spec.command:
        script = Path(argument) if Path(argument).is_absolute() else spec.cwd / argument
        if script.suffix == ".py" and script.is_file():
            roots.append(script)
    newest = count = 0
    seen: set[Path] = set()
    stack = list(roots)
    while stack:
        path = stack.pop()
        if path in seen:
            continue
        seen.add(path)
        try:
            if path.is_dir():
                stack.extend(child for child in path.iterdir()
                             if not (child.is_dir() and (child.name.startswith(".") or child.name in SOURCE_SKIP_DIRS)))
            elif path.suffix == ".py":
                newest, count = max(newest, path.stat().st_mtime_ns), count + 1
        except OSError:
            continue  # gone between the listing and the stat: the next look sees the new count
    return (newest, count) if count else None


def load_plugins(directory: Path) -> tuple[list[PluginSpec], list[str]]:
    """Every ``*.toml`` in ``directory`` (not recursive), sorted by file name. A broken file is skipped with a
    problem line; two files with one name keep the first."""

    specs: list[PluginSpec] = []
    problems: list[str] = []
    if not directory.is_dir():
        return specs, [f"{directory}: no such directory (no plugins loaded)"]
    for path in sorted(directory.glob("*.toml")):
        try:
            spec, notes = load_plugin(path)
        except PluginConfigError as error:
            problems.append(str(error))
            continue
        problems += notes
        if any(existing.name == spec.name for existing in specs):
            problems.append(f"{path.name}: a plugin named {spec.name!r} is already loaded; skipped")
            continue
        specs.append(spec)
    return specs, problems


STRUCTURE_KINDS = ("host", "bus", "group", "port")


def match_devices(specs: list[PluginSpec], devices: list[dict]) -> list[tuple[PluginSpec, dict]]:
    """Every (plugin, device) pair to diagnose. A device may have several plugins. Host structure (buses, groups,
    ports) never matches; the host itself matches only a ``host`` match (the computer plugin); a function node never
    matches a plugin that already matched the device exposing it (the fdcanusb, not also its /dev/ttyACM0)."""

    pairs = []
    for device in devices:
        if (device.get("attrs") or {}).get("kind", "device") in STRUCTURE_KINDS and not is_host(device):
            continue
        for spec in specs:
            if spec.accepts(device):
                pairs.append((spec, device))
    chosen = {(spec.name, str(device.get("id"))) for spec, device in pairs}
    return [(spec, device) for spec, device in pairs if (spec.name, str(device.get("parent"))) not in chosen]
