"""RobotDx's ONE way to a part: subscribe to its like_keras component's ports (``current_state``, ``current_config``,
``diagnostics``) and hand what arrives to the host as diagnostics-record/0 lines, drawn with the contract's page.

    python component_subscriber.py --component '<json>' describe
    python component_subscriber.py --component '<json>' diagnose --device <id>
    python component_subscriber.py --component '<json>' watch --device <id> --path ''   # a camera page is open

The host builds this argv from a ``kind = "component"`` declaration (io_diagnostics/plugins.py, plugins.d/README.md); the
JSON is its ``[component]`` table. Each ``[[component.parts]]`` entry is reached one of two ways, both over the same like_keras
attach socket, so RobotDx's side is identical:

- ``attach = "unix:..."``: the part's component already runs in a deployment that exposes its ports; subscribe to them.
- ``driver = "module:Callable"`` (+ ``args``): build the driver, put it in its type's component (``robot_drivers.component``),
  run that in a one-component like_keras deployment exposing the three ports, subscribe like any outside client, stop it.

WHY (Zach, 2026-12-11): "from now on robotdx should only communicate to component via like keras component". Before this,
RobotDx ran each driver's own ``diagnostics`` subprocess, which opened the device itself: a second, private path beside the
component every other consumer uses. Here RobotDx only ever sees what the component publishes on its ports.
Docs: docs/component-plugins.md; decision: docs/peps/0012-robotdx-reaches-a-part-only-through-its-like.md.

Runs in an env that can import like_keras, robot_drivers (+ robot_components) and the driver (the declaration's ``command``);
io-diagnostics itself never imports any of them.
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib
import json
import math
import os
import re
import subprocess
import sys
import time
import typing
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SCHEMA = "diagnostics-record/0"
PAGE_SCHEMA = "contract-page/0"
PORTS = {"state": "current_state", "settings": "current_config", "diagnostics": "diagnostics"}
"""What RobotDx reads, by page source: the standard robot ports every robot_components part publishes."""
EXTRA_PORTS = {"depth": "depth"}
"""Ports some components add, read when the component has them: an RGBD camera's component splits its RgbdFrame into its
colour Image (``current_state``) and its depth Image (``depth``) so one port type serves every camera (like_keras CONTRACT
§15 A71/A73, robot_components.RgbdCameraComponent). WHY joined back here: the camera/rgbd page reads an RgbdFrame
(``color``, ``depth``), and RobotDx reaches a part only through its component's ports (2026-12-11, robot_drivers' D4)."""
WAIT_S = 5.0  # for a first value on every port; a port silent this long is an error status naming it
BIG_ARRAY = 64  # an array longer than this (an image, a cube) is shown by its shape, never inlined into a JSON line
LEVELS = ("ok", "warn", "error", "unknown")


# ---------------------------------------------------------------------------------------------------- values -> JSON


def plain(value: Any) -> Any:
    """A message as plain JSON: dataclasses field by field, arrays as lists (a big one by its shape), NaN/inf as None."""

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {spec.name: plain(getattr(value, spec.name)) for spec in dataclasses.fields(value)}
    if hasattr(value, "shape") and hasattr(value, "tolist"):
        if getattr(value, "size", 0) > BIG_ARRAY:
            return {"shape": list(value.shape), "dtype": str(getattr(value, "dtype", ""))}
        return plain(value.tolist())
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): plain(item) for key, item in value.items()}
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (bytes, bytearray)):
        return {"bytes": len(value)}
    if hasattr(value, "item") and callable(value.item):  # a numpy scalar
        return plain(value.item())
    return value


def field_of(value: Any, path: str) -> Any:
    """``value``'s dotted ``path`` (``header.stamp``), or None when a step is missing."""

    for step in path.split(".") if path else []:
        if not isinstance(value, dict) or step not in value:
            return None
        value = value[step]
    return value


# ---------------------------------------------------------------------------------------------------- the contract's page


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _message_fields(kind: Any) -> list[dict]:
    if kind is None or not dataclasses.is_dataclass(kind):
        return []
    hints = typing.get_type_hints(kind)

    def type_name(annotation: Any) -> str:
        args = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
        if typing.get_origin(annotation) is tuple:
            return f"tuple[{type_name(args[0])}]" if args else "tuple"
        if args and len(args) == 1 and typing.get_origin(annotation) is not None:
            return type_name(args[0])
        if getattr(annotation, "__name__", "") == "ndarray":
            return "array"
        return getattr(annotation, "__name__", str(annotation))

    return [{"path": spec.name, "unit": "", "label": spec.name.replace("_", " "), "type": type_name(hints[spec.name])}
            for spec in dataclasses.fields(kind) if spec.name != "header"]


def page_json(contract: Any) -> dict | None:
    """The contract's page (robot_drivers.page vocabulary) as ``contract-page/0`` JSON, as driver_moteus.diagnostics.page_json
    writes it, field for field; a form naming no fields lists its message type's (``generated``). None: the contract has none."""

    page = getattr(contract, "page", None)
    if page is None:
        return None
    sources = {"state": contract.read_type, "command": contract.command_type, "settings": contract.settings_type}

    def panel_json(panel: Any) -> dict:
        kind = _snake(type(panel).__name__)
        out: dict[str, Any] = {"kind": kind, "title": panel.title, "source": panel.source, "side_effect": panel.side_effect}
        if hasattr(panel, "fields"):
            out["fields"] = [{"path": item.path, "unit": item.unit, "label": item.label} for item in panel.fields]
            if kind in ("settings_form", "command_form") and not panel.fields:
                out["fields"] = _message_fields(sources.get(panel.source))
                out["generated"] = True
        if kind == "stream":
            out.update(field=panel.field, show=panel.show)
        if kind == "link":
            out.update(field=panel.field, to=panel.to)
        if kind == "custom":
            out["plugin"] = panel.plugin
        return out

    return {"schema": PAGE_SCHEMA, "title": page.title,
            "sections": [{"title": section.title, "panels": [panel_json(panel) for panel in section.panels]}
                         for section in page.sections]}


def optional_fields(contract: Any) -> dict[str, set[str]]:
    """{page source: the top-level fields its message type declares ``X | None``}: what a driver may leave unreported."""

    out: dict[str, set[str]] = {}
    for source, kind in (("state", contract.read_type), ("settings", contract.settings_type)):
        if kind is None or not dataclasses.is_dataclass(kind):
            continue
        hints = typing.get_type_hints(kind)
        out[source] = {spec.name for spec in dataclasses.fields(kind) if type(None) in typing.get_args(hints[spec.name])}
    return out


def contract_for(key: str) -> Any:
    from robot_drivers import CONTRACTS  # noqa: PLC0415

    if key not in CONTRACTS:
        raise SystemExit(f"component.contract {key!r} is not a robot_drivers contract ({sorted(CONTRACTS)})")
    return CONTRACTS[key]


def empty_fields(page: dict | None, reading: dict, optional: Mapping[str, Any] | None = None) -> list[str]:
    """Every field a page's state/settings panel names that the reading leaves empty ("State / Now / position"): the D4 check
    that a tab FILLS, not merely renders. Generated forms list the type's fields and are judged the same way. ``optional``
    ({source: paths}) names fields the contract lets a driver leave unreported (an ``X | None`` field: an ideal servo has no
    thermometer); those may be None, never absent."""

    optional = optional or {}

    if not page:
        return []
    found = []
    for section in page["sections"]:
        for panel in section["panels"]:
            source = panel.get("source")
            value = reading.get("value") if source == "state" else (reading.get("sources") or {}).get(source)
            if source not in ("state", "settings") or panel["kind"] == "command_form":
                continue
            paths = [item["path"] for item in panel.get("fields", [])]
            paths += [panel["field"]] if panel["kind"] in ("stream", "link") and panel.get("field") else []
            if value is None:
                found.append(f"{section['title']} / {panel['title']}: no {source} at all")
                continue
            for path in paths:
                head, _, rest = path.partition(".")
                allowed = path in optional.get(source, ()) or head in optional.get(source, ())
                present = isinstance(value, dict) and head in value and (not rest or field_of(value, path) is not None or allowed)
                if field_of(value, path) is None and not (allowed and present):
                    found.append(f"{section['title']} / {panel['title']} / {path}")
    return found


# ---------------------------------------------------------------------------------------------------- the subscription


def _client(address: str, who: str, timeout_s: float):
    from like_keras import ports  # noqa: PLC0415

    return ports, ports.PortClient(address, who, timeout_s=timeout_s)


def subscribe(address: str, port_names: dict[str, str], *, who: str, wait_s: float = WAIT_S) -> tuple[dict[str, Any], dict[str, str]]:
    """Subscribe to ``port_names`` (page source -> exposed port, as `lk echo` names it) at ``address``; wait up to ``wait_s``
    for a value on each, then a little longer for a fresh one. Returns ``({source: value}, {source: why it has none})``."""

    ports, client = _client(address, who, min(wait_s, 2.0))
    try:
        resolved, missing = {}, {}
        for source, spec in port_names.items():
            try:
                resolved[source] = client.port(spec, "out")
            except ports.Answer as answer:
                missing[source] = str(answer.reply.get("refused") or answer)
        client.subscribe(sorted(set(resolved.values())))
        got: dict[str, Any] = {}
        deadline, settle = time.monotonic() + wait_s, None
        while time.monotonic() < deadline:
            client.pump(0.05, early=True)
            while client.news:
                _, name, value = client.news.popleft()
                for source, port in resolved.items():
                    if port == name:
                        got[source] = value
            if settle is None and len(got) == len(resolved):
                # WHY one more beat: a subscriber first gets each Out's CACHED latest; a step later every port has spoken anew
                settle = time.monotonic() + 0.1
            if settle is not None and time.monotonic() >= settle:
                break
        for source, port in resolved.items():
            if source not in got:
                missing[source] = f"port {port!r} at {address} sent nothing in {wait_s:g} s"
        return got, missing
    finally:
        client.close()


def load_callable(target: str) -> Any:
    module, _, attribute = target.partition(":")
    if not module or not attribute:
        raise ValueError(f"driver {target!r}: write it as 'package.module:Callable'")
    value: Any = importlib.import_module(module)
    for step in attribute.split("."):
        value = getattr(value, step)
    return value


def build_component(part: dict) -> tuple[Any, Any]:
    """``(component, contract)`` for a ``driver = "module:Callable"`` part: the driver inside its type's like_keras component
    (robot_drivers.component). Raises NoComponent when its contract has no robot_components class."""

    from robot_drivers.component import COMPONENT_CLASS, component, contract_of  # noqa: PLC0415

    driver = load_callable(part["driver"])(*part.get("args_list", ()), **(part.get("args") or {}))
    contract = contract_of(driver)
    if contract.key not in COMPONENT_CLASS:
        raise NoComponent(f"{type(driver).__name__} is a {contract.key!r} driver, and robot_components has no component for "
                          f"{contract.key!r} (robot_drivers.component.COMPONENT_CLASS: {sorted(COMPONENT_CLASS)}). RobotDx reaches a "
                          "part only through its like_keras component: add one there, then declare it here")
    return component(driver), contract


class NoComponent(RuntimeError):
    """The part's type has no like_keras component: RobotDx has no way to it (and opens no other)."""


def served(component: Any, name: str, hz: float):
    """A one-component like_keras deployment exposing the component's three standard ports on its attach socket."""

    import like_keras as lk  # noqa: PLC0415

    system_name = re.sub(r"[^A-Za-z0-9_]", "_", f"robotdx_{name}_{os.getpid()}")
    with lk.System(system_name) as system:
        system.add(component, "part")
        system.expose(*(getattr(component.o, port) for port in _ports_of(component).values()))
    deployment = lk.Deployment(system)
    deployment.place(system.part, hz=hz)
    return deployment


def _ports_of(component: Any) -> dict[str, str]:
    """The standard ports plus every EXTRA_PORTS one this component has (page source -> port name)."""

    return {**PORTS, **{source: port for source, port in EXTRA_PORTS.items() if hasattr(component.o, port)}}


def joined_state(got: Mapping[str, Any]) -> Any:
    """The part's state as its page reads it: the ``state`` port's value, or, with a ``depth`` port beside it, the RgbdFrame
    the RGBD component split ({color, depth}, header from the colour image)."""

    state = plain(got["state"])
    if "depth" not in got:
        return state
    return {"color": state, "depth": plain(got["depth"]), "header": state.get("header") if isinstance(state, dict) else None}


def read_component(component: Any, *, name: str = "part", hz: float = 100.0, wait_s: float = WAIT_S) -> tuple[dict, dict, str]:
    """Run ``component`` in its own like_keras deployment and read it as RobotDx does: through its exposed ports only.
    Returns ``(values by page source, why a source is missing, the attach address it was read at)``."""

    deployment = served(component, name, hz)
    deployment.start()
    try:
        address = deployment.describe()["attach"]["socket"]
        got, missing = subscribe(address, _ports_of(component), who=f"robotdx pid {os.getpid()}", wait_s=wait_s)
        return got, missing, address
    finally:
        deployment.stop()


# ---------------------------------------------------------------------------------------------------- records


def _edge(parent: str, via: str | None) -> dict:
    """The row's one parent edge: ``via`` (an owner deployment's row: what it is connected through) or ``part_of``."""

    return {"via": via or None} if via is not None else {"part_of": parent or None}


# WHY: a part's contract says what it is, so its row draws that type's icon (a moteus is a servo controller, not a generic
# chip); Zach, 2026-12-10: "we should at a glance clearly see exactly what each type is" — icons in docs/type_icons.py
CONTRACT_ICONS = {"servo": "servo", "motor": "motor", "joint": "joint", "camera": "camera", "can_bus": "adapter"}


# WHY health is the state and diagnostics ports and never current_config (2026-12-12, the stable RobotDx on the real fdcanusb
# 272813EF: every servo row read error "canN__current_config sent nothing in 5 s" while its state streamed ~75 Hz): a component
# publishes its config once and on a change, so a reader that comes later hears nothing until like_keras latches it for late
# subscribers. When it does, subscribe() takes that latched value like any other (a subscriber first gets each Out's cached latest);
# until then a silent config is a fact about when it last changed, not about the device's health.
ON_CHANGE = frozenset({"settings"})


def records_for(entity: str, title: str, contract_key: str, got: dict, missing: dict, *, source: str, period_s: float,
                address: str, hardware_id: str = "", parent: str = "", via: str | None = None, kind: str = "node",
                status_title: str | None = None) -> list[dict]:
    """The lines for one part: its entity, its ``component`` status (the component's own diagnostics verdict), one ``ports``
    status (which of its health ports, state and diagnostics and any EXTRA_PORTS, stayed silent), and its ``reading`` on the
    contract's page (state as ``value``, settings as ``sources.settings``).

    ``status_title`` names the statuses (default ``title``). WHY every status, every run, under a name that never depends on what
    arrived (2026-12-12, the D405 read "stale, no update for 5533 s" while it streamed ~29 Hz): the host keeps each status name's
    last report (runner.JobCache merges), so a name sent once and never again ages to STALE and outranks the live verdict."""

    named = status_title or title

    stamp = time.time()
    common = {"schema": SCHEMA, "path": entity, "source": source, "stamp": stamp, "expected_period_s": period_s}
    # WHY no "via": in the record contract via is the tree's parent edge, and part_of already is one; how the part is reached
    # rides on the component status's "via" value (2026-12-11: "has both via and part_of" on every subscriber row)
    lines: list[dict] = [{"schema": SCHEMA, "record": "entity", "path": entity, "name": title, "kind": kind, **_edge(parent, via),
                          "hardware_id": hardware_id or f"like_keras:{source}/{entity}", "owner": source}]
    if contract_key.split("/")[0] in CONTRACT_ICONS:
        lines[0]["icon"] = CONTRACT_ICONS[contract_key.split("/")[0]]
    via_value = [{"key": "via", "value": f"like_keras component ports at {address}"}]
    record = got.get("diagnostics")
    if record is not None:
        level = record.level if record.level in LEVELS else "unknown"
        status = {**common, "record": "status", "name": f"{named}: component", "level": level, "message": record.message,
                  "values": via_value}
        if level != "ok":
            status["code"] = record.code or "ComponentDiagnostics"
        if record.mode:
            status["mode"] = record.mode
        if record.uptime_s is not None and math.isfinite(record.uptime_s):
            status["uptime_s"] = record.uptime_s
    else:
        # WHY still sent: its last verdict must not linger and go stale; the ports status says which port was silent
        status = {**common, "record": "status", "name": f"{named}: component", "level": "unknown", "code": "NoDiagnostics",
                  "message": "no diagnostics this run (see ports)", "values": via_value}
    lines.append(status)
    lines.append(ports_status(missing, named=named, common=common))
    if "state" in got:
        reading = {**common, "record": "reading", "page": contract_key, "value": joined_state(got)}
        if "settings" in got:
            reading["sources"] = {"settings": plain(got["settings"])}
        lines.append(reading)
    if "settings" in got:
        lines += config_lines(entity, got["settings"], source=source)
    return lines


def ports_status(missing: Mapping[str, str], *, named: str, common: dict) -> dict:
    """The row's one ``ports`` status: error ``NoPortValue`` naming each silent health port, else ok; a silent on-change port
    (current_config) is said in the message, never a level."""

    names = {**PORTS, **EXTRA_PORTS}
    silent = {source: why for source, why in sorted(missing.items()) if source not in ON_CHANGE}
    quiet = [names.get(source, source) for source in sorted(missing) if source in ON_CHANGE]
    later = f"; {', '.join(quiet)} not heard (published on change)" if quiet else ""
    if silent:
        return {**common, "record": "status", "name": f"{named}: ports", "level": "error", "code": "NoPortValue",
                "message": "; ".join(silent.values()) + later}
    return {**common, "record": "status", "name": f"{named}: ports", "level": "ok", "message": "health ports answer" + later}


# robot_components' tiers (``current_config.header.meta["apply"]``) -> the config record's ``applies`` (docs/state-config-v1.md §8).
# WHY "fixed" reads as "restart": a fixed field takes no live set_config; it changes only when the component is rebuilt with its
# Config, i.e. after a restart. The record knows two words; the host never guesses a tier the component did not declare.
APPLIES = {"live": "live", "restart": "restart", "fixed": "restart"}


def config_lines(entity: str, settings: Any, *, source: str) -> list[dict]:
    """One read-only ``config`` record per field of the part's ``current_config`` (dotted for a nested message), with the
    tier the component declares for it in ``header.meta["apply"]`` as ``applies``. The header itself is not a setting.

    WHY read-only: RobotDx writes a setting only through an edit session's set_config (docs/state-config-v1.md §8); a component's
    set_config port is not wired to it yet, so the page shows the values and their tiers and offers no edit."""

    value = plain(settings)
    if not isinstance(value, Mapping):
        return []
    header = value.get("header") if isinstance(value.get("header"), Mapping) else {}
    meta = header.get("meta") if isinstance(header.get("meta"), Mapping) else {}
    try:
        tiers = json.loads(meta.get("apply") or "{}")
    except (TypeError, ValueError):
        tiers = {}
    stamp = time.time()
    out: list[dict] = []

    def walk(prefix: str, node: Any, tier: str | None) -> None:
        for name, item in node.items():
            key = f"{prefix}{name}"
            own = tiers.get(key, tier) if isinstance(tiers, Mapping) else tier
            if isinstance(item, Mapping) and "shape" not in item and "bytes" not in item:
                walk(f"{key}.", item, own)
                continue
            if isinstance(item, list):
                item = item[0] if len(item) == 1 else json.dumps(item)  # a record's value is a JSON scalar
            if isinstance(item, Mapping):
                item = json.dumps(item)
            line = {"schema": SCHEMA, "record": "config", "path": entity, "key": key, "value": item, "source": source, "stamp": stamp}
            if own in APPLIES:
                line["applies"] = APPLIES[own]
            out.append(line)

    walk("", {name: item for name, item in value.items() if name != "header"}, None)
    return out


def error_lines(entity: str, title: str, code: str, message: str, *, source: str, period_s: float, parent: str = "",
                via: str | None = None, kind: str = "node") -> list[dict]:
    return [{"schema": SCHEMA, "record": "entity", "path": entity, "name": title, "kind": kind, **_edge(parent, via),
             "owner": source, "hardware_id": f"like_keras:{source}/{entity}"},
            {"schema": SCHEMA, "record": "status", "path": entity, "name": f"{title}: component", "level": "error", "code": code,
             "message": message, "source": source, "stamp": time.time(), "expected_period_s": period_s}]


# ---------------------------------------------------------------------------------------------------- the device's owner (PEP 0016)
# WHY (Zach, 2026-12-11: "the usb tells us the driver. and then I guess the driver can tell us the layout for like it and any
# children"; "it all needs to be via like keras"): the process that owns a plugged device runs the driver's like_keras system,
# and that deployment's own description IS the tree under the device: one row per component, its page from its contract.
# RobotDx holds no moteus code: a new driver's owner system gets rows and pages with nothing added here.
# Decision: docs/peps/0016-the-owner-deployment-is-the-device-s-layout.md.

SELF = "self"  # the component named self IS the device row (the adapter's own status and page); the rest are its children


def device_keys(device: Mapping) -> list[str]:
    """The names the device's owner socket may have, newest rule first: ``usb:1209:2323:272813EF`` (a device with a serial is
    named by it, wherever it is plugged: the launcher lane's rule, 2026-12-11) and ``usb:1209:2323:272813EF@1-3`` (PEP 0013's
    first rule, what driver_moteus_owner 198c78b serves). A device without a serial is named by its port."""

    attrs = device.get("attrs") or {}
    vid, pid, port = attrs.get("vid"), attrs.get("pid"), attrs.get("port")
    if not (vid and pid):
        return []
    serial = device.get("serial") or attrs.get("serial")
    if serial:
        return [f"usb:{vid}:{pid}:{serial}", *([f"usb:{vid}:{pid}:{serial}@{port}"] if port else [])]
    return [f"usb:{vid}:{pid}@{port}"] if port else []


def sockets_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "like_keras"


def answers(path: Path) -> bool:
    import socket  # noqa: PLC0415

    probe = socket.socket(socket.AF_UNIX)
    probe.settimeout(0.5)
    try:
        probe.connect(str(path))
        return True
    except OSError:
        return False
    finally:
        probe.close()


def row_path(component: str, system: str) -> str:
    """A component's dotted lk path -> its row under the device: ``fdcanusb.self`` -> ``""`` (the device row itself),
    ``fdcanusb.can11`` -> ``can11``, a nested ``fdcanusb.hub.port2`` -> ``hub/port2``."""

    steps = component[len(system) + 1:].split(".") if component.startswith(system + ".") else component.split(".")
    if steps and steps[-1] == SELF:
        steps = steps[:-1]
    return "/".join(steps)


REQUEST, RESPONSE = "request", "response"  # a part's utility port pair (driver_moteus_owner 4ec5c25; lk call's <x>_request/<x>_response)


def _port_dir(sheet: Mapping, ref: str) -> str:
    """The direction ("in" / "out") of the leaf port an exposed name points at, from the DESCRIBE sheet; "" when it does not say."""

    leaf, _, port = ref.split(",")[0].strip().rpartition(".")
    return str((((sheet.get("components") or {}).get(leaf) or {}).get("ports") or {}).get(port, {}).get("dir") or "")


def _utility_rows(info: Mapping) -> list[dict] | None:
    """A component's ``params.utilities`` (``[[name, title, summary, side_effect], ...]``, robot_components c5cfeb3) as dicts; None when
    its sheet carries no list (an older robot_components: no live list is known, which is not an empty one)."""

    rows = (info.get("params") or {}).get("utilities")
    if not isinstance(rows, list):
        return None
    out = []
    for row in rows:
        if isinstance(row, (list, tuple)) and len(row) == 4 and all(isinstance(item, str) for item in row):
            out.append(dict(zip(("name", "title", "summary", "side_effect"), row)))
    return out


def owner_rows(sheet: Mapping, contract_of_impl: Mapping[str, str]) -> list[dict]:
    """Every component of the owner's deployment as a row: ``{path, via, contract, ports: {source: exposed name}, request, utilities}``,
    parents first. ``contract_of_impl`` maps a component class name to its contract key (robot_drivers.COMPONENT_CLASS, inverted).

    WHY the direction is read: the owner now exposes each part's ``request`` INPUT beside its outputs (driver_moteus_owner 4ec5c25); an
    exposed input is never a value to read here, only the port a utility is called on."""

    system, rows = sheet["system"], []
    exposed = sheet.get("exposed", {})
    for component, info in sheet.get("components", {}).items():
        path = row_path(component, system)
        impl = str(info.get("impl", "")).rpartition(":")[2]
        ports = {source: name for source, port in {**PORTS, **EXTRA_PORTS}.items() for name, ref in exposed.items()
                 if ref == f"{component}.{port}" and _port_dir(sheet, ref) != "in"}
        request = next((name for name, ref in exposed.items() if ref == f"{component}.{REQUEST}" and _port_dir(sheet, ref) != "out"),
                       None)
        rows.append({"path": path, "via": path.rpartition("/")[0] or None, "contract": contract_of_impl.get(impl, ""),
                     "ports": ports, "request": request, "utilities": _utility_rows(info)})
    if len(rows) == 1:
        # WHY: robot_drivers' default owner (launcher.part_deployment: a driver alone in its component, named "part") has no
        # children; that one component IS the device (a plugged camera), so it is the device row, never a "part" child under it.
        rows[0] = {**rows[0], "path": "", "via": None}
    return sorted(rows, key=lambda row: (row["path"].count("/"), row["path"]))


def utilities_line(row: Mapping, *, source: str) -> dict | None:
    """The row's live utility list as one ``utilities`` record (the host caches it per driver + version), or None when the owner's
    sheet carries none for it."""

    if row.get("utilities") is None:
        return None
    return {"schema": SCHEMA, "record": "utilities", "path": row["path"], "contract": row.get("contract") or "",
            "utilities": [dict(item) for item in row["utilities"]], "source": source, "stamp": time.time()}


def decode_reply(reply: Mapping) -> dict:
    """A utility's answer on ``<part>__response`` (a ``plain()`` UserResponse) as a UtilityResult dict, decoded the way
    robot_components.hardware.utility_result does: ``done`` carries ``header.meta`` {utility, ok, dry_run, value.<key>} as JSON
    strings; anything else is a refusal whose text says why."""

    meta = ((reply.get("header") or {}).get("meta") or {}) if isinstance(reply, Mapping) else {}
    name = str(meta.get("utility", ""))
    if reply.get("status") != "done":
        return {"name": name, "ok": False, "message": str(reply.get("text") or reply.get("status") or "refused"), "dry_run": False,
                "values": {}}

    def loads(text, default):
        try:
            return json.loads(text)
        except (TypeError, ValueError):
            return default

    values = {key[len("value."):]: loads(value, value) for key, value in meta.items() if key.startswith("value.")}
    return {"name": name, "ok": bool(loads(meta.get("ok"), False)), "message": str(reply.get("text") or ""),
            "dry_run": bool(loads(meta.get("dry_run"), False)), "values": values}


OPTICAL = "_optical"  # REP 103: a camera's image is stamped in its sensor's optical frame, "<sensor>_optical"


def label_of(state: Any, fallback: str, settings: Any = None) -> str:
    """The part's own name as its reading reports it (ServoState.name, a bus status's header.frame_id), else the row's path.

    WHY the optical frame is not a name (2026-12-11, the real OBSBOT rows read "OBSBOT Tiny 4K_optical"): a camera's Image is
    stamped in ``<sensor>_optical``; its settings carry the sensor's own frame, and without them the suffix is dropped."""

    value = plain(state) if state is not None else {}
    if isinstance(value, dict):
        name = value.get("name")
        if isinstance(name, list) and name and isinstance(name[0], str) and name[0]:
            return name[0]
        frame = field_of(value, "header.frame_id")
        if isinstance(frame, str) and frame:
            if not frame.endswith(OPTICAL) or frame == OPTICAL:
                return frame
            own = field_of(plain(settings), "header.frame_id") if settings is not None else None
            return own if isinstance(own, str) and own else frame[:-len(OPTICAL)]
    return fallback


class NoOwner(RuntimeError):
    """The device is claimed by its driver but no owner deployment answers on its socket: RobotDx starts none (it only attaches)."""


def device_nodes(device: Mapping, *, sys_root: Path = Path("/sys")) -> list[str]:
    """The /dev nodes of a USB device's interfaces (``ttyACM1``, ``video4``), read from sysfs by its port (``1-7``); [] without one."""

    port = str((device.get("attrs") or {}).get("port") or "")
    if not port:
        return []
    found = []
    for interface in sorted((sys_root / "bus" / "usb" / "devices" / port).glob(f"{port}:*")):
        for kind in ("tty", "video4linux"):
            found += [f"/dev/{node.name}" for node in sorted((interface / kind).glob("*"))]
    return found


def held_by(device: Mapping, *, sys_root: Path = Path("/sys"), proc: Path = Path("/proc")) -> list[str]:
    """``"pid N (comm) has /dev/X"`` for every other process with one of the device's nodes open (a /proc pass over those nodes only).

    WHY (2026-12-12): with no deployment answering, the belt's fdcanusb 12038DC8 row said "start it: ..." while the belt's dora node
    (pid 3212) had its port open; pyserial opens an fdcanusb without a lock, so a second opener silently steals bytes. A device
    another process holds is never offered a start: RobotDx names the holder and stops there."""

    nodes = set(device_nodes(device, sys_root=sys_root))
    if not nodes:
        return []
    own, found = os.getpid(), []
    for folder in sorted(proc.glob("[0-9]*"), key=lambda path: int(path.name)):
        if int(folder.name) == own:
            continue
        try:
            targets = {os.readlink(link) for link in (folder / "fd").iterdir()} & nodes
        except OSError:  # gone, or not ours to look at
            continue
        if targets:
            try:
                comm = (folder / "comm").read_text().strip()
            except OSError:
                comm = "?"
            found += [f"pid {folder.name} ({comm}) has {node}" for node in sorted(targets)]
    return found


def owner_address(table: Mapping, device: Mapping) -> str:
    """``unix:<socket>`` of the device's owner, the first of its names that answers. Raises NoOwner (RobotDx starts none here)."""

    keys = device_keys(device)
    socket_path = next((path for key in keys if answers(path := sockets_dir() / f"{key}.sock")), None)
    if socket_path is None:
        holders = held_by(device)
        if holders:
            # WHY no hint at all: following it would open a port another process is using (see held_by)
            raise NoOwner(f"claimed by {table['plugin']}; no like_keras deployment runs for it, and another process holds it: "
                          f"{'; '.join(holders)} (RobotDx offers no start while it does)")
        hint = f" (start it: {table['owner_hint'].format(serial=device.get('serial') or '', key=keys[0] if keys else '')})" \
            if table.get("owner_hint") else ""
        where = sockets_dir() / f"{keys[0]}.sock" if keys else "no socket (the device has no USB ids)"
        # WHY no "owner" (Zach, relayed 2026-12-11): a person reads this row; a device runs as a plain like_keras deployment
        raise NoOwner(f"claimed by {table['plugin']}; no like_keras deployment running at {where}{hint}")
    return f"unix:{socket_path}"


def read_owner(table: dict, device: Mapping, *, wait_s: float) -> tuple[list[dict], str]:
    """Attach to the device's owner, the like_keras deployment serving ``$XDG_RUNTIME_DIR/like_keras/<device key>.sock``, and read
    its rows. Returns ``(rows, the attach address)``; each row gains ``got`` / ``missing`` per page source. Raises NoOwner.

    WHY attach-only (Zach, 2026-12-11: "agreed that robot DX baseically should just attach"): starting the owner is udev + a
    per-device systemd user unit (the plug-in chat's lane, PEP 0013's socket rule); a viewer that launched owners would race them."""

    from robot_drivers.component import COMPONENT_CLASS  # noqa: PLC0415

    contract_of_impl = {impl: key for key, impl in COMPONENT_CLASS.items()}
    address = owner_address(table, device)
    _, client = _client(address, f"robotdx pid {os.getpid()}", 2.0)
    try:
        sheet = client.sheet
    finally:
        client.close()
    rows = owner_rows(sheet, contract_of_impl)
    wanted = {f"{row['path']}|{source}": name for row in rows for source, name in row["ports"].items()}
    got, missing = subscribe(address, wanted, who=f"robotdx pid {os.getpid()}", wait_s=wait_s) if wanted else ({}, {})
    for row in rows:
        row["got"] = {source: got[f"{row['path']}|{source}"] for source in row["ports"] if f"{row['path']}|{source}" in got}
        row["missing"] = {source: missing[f"{row['path']}|{source}"] for source in row["ports"] if f"{row['path']}|{source}" in missing}
        for source in PORTS:
            if source not in row["ports"]:
                row["missing"][source] = f"the owner exposes no {PORTS[source]} for {row['path'] or 'the device'}"
    return rows, address


def owner_lines(table: dict, device: Mapping, *, source: str, period_s: float, wait_s: float) -> list[dict]:
    common = {"schema": SCHEMA, "record": "status", "path": "", "name": f"{source}: owner", "source": source, "stamp": time.time(),
              "expected_period_s": period_s}
    try:
        rows, address = read_owner(table, device, wait_s=wait_s)
    except NoOwner as error:
        # WHY unknown, not error: a plugged adapter nobody owns yet is not broken; RobotDx simply has nothing to read
        return [{**common, "level": "unknown", "code": "NoOwner", "message": str(error)}]
    except Exception as error:  # noqa: BLE001  WHY: an owner that answers badly is the device's error status, never the run's crash
        return [{**common, "level": "error", "code": "OwnerUnreadable", "message": f"{type(error).__name__}: {error}"}]
    lines: list[dict] = [{**common, "level": "ok",
                          "message": f"attached to the device's like_keras deployment: {len(rows)} component{'s' * (len(rows) != 1)} at {address}",
                          "values": [{"key": "via", "value": f"like_keras owner at {address}"}]}]
    for row in rows:
        title = label_of(row["got"].get("state"), row["path"] or source, row["got"].get("settings"))
        if (line := utilities_line(row, source=source)) is not None:
            lines.append(line)
        # WHY the row's path (or the plugin) names its statuses, not ``title``: the title comes from the state, which a silent
        # run does not have, so statuses named after it would change name between runs and leave orphans to go stale
        found = records_for(row["path"], title, row["contract"] or "", row["got"], row["missing"], source=source,
                            period_s=period_s, address=address, via=row["via"] or "", status_title=row["path"] or source)
        if not row["path"]:
            # WHY no entity line for the device row: it is the OS's (name, hardware id); the owner adds its status and page only
            found = [line for line in found if line["record"] != "entity"]
        lines += found
    return lines


# ---------------------------------------------------------------------------------------------------- verbs


def catalog_utilities(keys: list[str]) -> dict[str, list[dict]]:
    """{contract: its standard utilities} from robot_drivers' catalog (the owner-free fallback: what the contract offers when no
    owner says); {} with a robot_drivers that has no catalog yet."""

    try:
        from robot_drivers import catalog  # noqa: PLC0415

        contracts = catalog.build()["contracts"]
    except Exception:  # noqa: BLE001  WHY: an older robot_drivers in the component env; describe must still answer
        return {}
    return {key: [dict(item) for item in (contracts.get(key) or {}).get("utilities") or []] for key in keys if key in contracts}


def describe(table: dict) -> dict:
    keys = list(dict.fromkeys([table["contract"], *table.get("contracts", [])]))
    pages = {key: page for key in keys if (page := page_json(contract_for(key)))}
    return {"schema": SCHEMA, "name": table["plugin"], "matches": table.get("matches", ["host"]), "actions": [],
            "contract": table["contract"], "pages": pages, "utilities": catalog_utilities(keys),
            "via": "like_keras component ports (current_state, current_config, diagnostics)",
            # WHY every component declares a watch (2026-12-11, the acceptance test's CAN line: a board's state at >= 10 Hz): a
            # camera's streams its pictures, any other part streams its current_state as readings (state_watch), read-only
            "watch": {"period_s": WATCH_PERIOD_S, "gates": [], "danger": "query"},
            **({"streams": streams} if (streams := watch_streams(table)) else {})}


# ---------------------------------------------------------------------------------------------------- watch: pixels on ask
# WHY "image" for camera/rgb (2026-12-11, the PIXY and Tiny 4K pages read "no frame"): its page's Stream panel reads the whole
# state (field "", show "image"), and a panel finds its stream by field, else by "image" (detail/contract-page.js streamPanel)
CAMERA_STREAMS = {"camera/rgb": [{"name": "image", "kind": "image", "title": "Image"}],
                  "camera/rgbd": [{"name": "color", "kind": "image", "title": "Colour"},
                                  {"name": "depth", "kind": "image", "title": "Depth", "colormap": "turbo"}]}
"""The frame streams a camera part's page draws (its Stream panels read ``color`` / ``depth``). WHY a watch and not
diagnose (2026-12-11, the real D405): a plugged device's deployment is idle (robot_drivers PEP 0006: it streams nothing on its own), so
pixels exist only when a person looks; RobotDx's ``watch`` runs exactly while a page beats (docs/state-config-v1.md §4)."""
DEVICE_ROW = ""  # a one-component deployment (the launcher's default) IS the device row (owner_rows: a lone component's row)
SNAPSHOT_VERB = "identify"  # the camera contract's standard "Identify (snapshot)": take one frame and report what it shows
WATCH_PERIOD_S = 2.0  # the watch's status beat when no deployment answers (and the host's silence ruler for it)
STALL_S = 3.0  # a switched-on stream that sends no frame this long is switched on again
CONFIG_WAIT_S = 1.0  # how long the watch waits for current_config to learn whether the part has a stream switch
RENEW_S = 1.0
WANTED_S = 2.0  # the host's wanted file older than this: nobody looks, so a warm watch draws nothing (watch, docs/peps/0025)
"""How often the streaming watch asks ``identify`` again while a page looks. WHY (2026-12-11, Zach: "I'm expecting the
performance here to basically be like looking inside of a Foxglove viewer"): a camera part keeps its stream open for a
viewer window after each ask (driver_obsbot part.py VIEW_WINDOW_S) and every frameset it takes
rides its ports; asking once a second keeps that window open, so the page sees the camera at its own rate instead of one
snapshot per 2 s period. Decision: docs/peps/0024-a-camera-page-streams-through-a-viewer-window.md."""


def watch_streams(table: dict) -> list[dict]:
    """describe's ``streams`` for a device deployment whose part is a camera: ``[{path: "", streams: [...]}]`` (the device row), else []."""

    streams = CAMERA_STREAMS.get(table.get("contract", ""))
    return [{"path": table.get("stream_path", DEVICE_ROW), "streams": streams}] if table.get("owner") and streams else []


def _turbo(unit: Any) -> Any:
    """[0, 1] -> RGB uint8, Google's Turbo colormap (its published polynomial fit); numpy only."""

    import numpy as np  # noqa: PLC0415

    x = np.clip(unit, 0.0, 1.0)
    r = 0.13572138 + x * (4.61539260 + x * (-42.66032258 + x * (132.13108234 + x * (-152.94239396 + x * 59.28637943))))
    g = 0.09140261 + x * (2.19418839 + x * (4.84296658 + x * (-14.18503333 + x * (4.27729857 + x * 2.82956604))))
    b = 0.10667330 + x * (12.64194608 + x * (-60.58204836 + x * (110.36276771 + x * (-89.90310912 + x * 27.34824973))))
    return (np.clip(np.stack([r, g, b], axis=-1), 0.0, 1.0) * 255).astype(np.uint8)


def color_picture(image: Any) -> Any:
    """A colour Image's pixels as H x W x 3 RGB uint8: ``rgb8`` as is, ``bgr8`` (OBSBOT, OpenCV) swapped, ``mono8`` repeated;
    None for an encoding this does not draw."""

    import numpy as np  # noqa: PLC0415

    data, encoding = image.data, str(getattr(image, "encoding", "rgb8") or "rgb8").lower()
    if encoding in ("rgb8",) and data.ndim == 3:
        return data
    if encoding in ("bgr8",) and data.ndim == 3:
        return np.ascontiguousarray(data[..., ::-1])
    if encoding in ("mono8", "8uc1") and data.ndim == 2:
        return np.repeat(data[..., None], 3, axis=-1)
    return None


_TURBO_LUT: Any = None


def depth_picture(depth: Any) -> Any:
    """Metres (0 = no data) -> a Turbo picture over the 2-98 percentile of the valid pixels; no data is black.

    WHY a 256-entry table and every 4th pixel's percentile (2026-12-11, streaming at the camera's rate): the polynomial on
    every pixel plus a full percentile cost ~40 ms a 848 x 480 frame; the table and the strided percentile cost a few ms and
    draw the same picture to within one table step."""

    import numpy as np  # noqa: PLC0415

    global _TURBO_LUT  # noqa: PLW0603
    if _TURBO_LUT is None:
        _TURBO_LUT = _turbo(np.linspace(0.0, 1.0, 256))
    valid = depth > 0
    if not valid.any():
        return np.zeros((*depth.shape, 3), np.uint8)
    sample = depth[::4, ::4]
    sample = sample[sample > 0]
    low, high = np.percentile(sample if sample.size else depth[valid], [2, 98])
    index = np.clip((depth - low) * (255.0 / max(float(high - low), 1e-6)), 0, 255).astype(np.uint8)
    picture = _TURBO_LUT[index]
    picture[~valid] = 0
    return picture


PREVIEW_MAX_WIDTH = 1280  # a preview wider than this is scaled (JPEG) or strided (stdlib PNG) down (write_frame)


def png_bytes(rgb: Any) -> bytes:
    """H x W x 3 uint8 -> a PNG, stdlib only (zlib + struct): the frame format when Pillow is not in the component's env."""

    import struct  # noqa: PLC0415
    import zlib  # noqa: PLC0415

    import numpy as np  # noqa: PLC0415

    height, width = rgb.shape[:2]
    rows = np.concatenate([np.zeros((height, 1), np.uint8), np.ascontiguousarray(rgb, np.uint8).reshape(height, width * 3)], axis=1)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows.tobytes(), 3)) + chunk(b"IEND", b""))


def jpeg_size(data: bytes) -> tuple[int, int]:
    """(width, height) from a JPEG's start-of-frame marker (SOF0..SOF15 but DHT/JPG/DAC), (0, 0) when there is none."""

    index, end = 2, len(data)
    while index + 9 < end:
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            index += 1 if marker == 0xFF else 2
            continue
        length = (data[index + 2] << 8) | data[index + 3]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            return (data[index + 7] << 8) | data[index + 8], (data[index + 5] << 8) | data[index + 6]
        index += 2 + length
    return 0, 0


def write_encoded(directory: Path, stream: str, data: bytes, *, stamp: float, seq: int, path: str) -> dict:
    """Write a frame the camera itself encoded (a UVC camera's MJPEG, robot_msgs CompressedImage) as ``<stream>.jpg``, as is,
    atomically; its frame record. WHY no decode and no re-encode (2026-12-11, the live OBSBOT and PIXY at 16 painted fps and a
    p95 of 180-230 ms): a 1080p frame decoded in the driver, sent as 6 MB, scaled and re-encoded here cost more than a frame
    period; the camera's own JPEG is ~150-350 kB and the page decodes it (docs/peps/0025)."""

    target, temporary = directory / f"{stream}.jpg", directory / f".{stream}.{os.getpid()}.jpg"
    temporary.write_bytes(data)
    temporary.replace(target)
    width, height = jpeg_size(data[:65536])
    return {"schema": SCHEMA, "record": "frame", "path": path, "stream": stream, "file": target.name, "format": "jpeg",
            "width": width, "height": height, "stamp": stamp, "seq": seq}


def write_frame(directory: Path, stream: str, rgb: Any, *, stamp: float, seq: int, path: str) -> dict:
    """Write ``rgb`` (H x W x 3 uint8) as ``<stream>.jpg`` (Pillow) or ``<stream>.png`` (stdlib, without Pillow) atomically
    (temporary name, then rename) and return its frame record. WHY both: the camera's component env decides what is there
    (robot_components' has no Pillow; a driver's deployed env may)."""

    try:
        from PIL import Image as PilImage  # noqa: PLC0415
    except ImportError:
        PilImage = None  # noqa: N806
    form, suffix = ("jpeg", "jpg") if PilImage is not None else ("png", "png")
    target, temporary = directory / f"{stream}.{suffix}", directory / f".{stream}.{os.getpid()}.{suffix}"
    if PilImage is not None:
        picture = PilImage.fromarray(rgb)
        if picture.width > PREVIEW_MAX_WIDTH:
            # WHY (2026-12-11, the live 1080p OBSBOT and PIXY): a 1920 x 1080 JPEG cost ~17 ms to encode and more to decode in the
            # page, at 8-10 painted fps; the page shows a preview at most 1280 wide, so it is scaled once here
            picture = picture.resize((PREVIEW_MAX_WIDTH, round(picture.height * PREVIEW_MAX_WIDTH / picture.width)), PilImage.BILINEAR)
        picture.save(temporary, "JPEG", quality=85)
        width, height = picture.width, picture.height
    else:
        # WHY a stride over 1280 px wide (2026-12-11, the live PIXY): a 1920 x 1080 stdlib PNG is 4.5 MB per frame and its first
        # paint took ~15 s; a page preview, not the camera's data, so every 2nd (or nth) pixel is kept
        step = -(-int(rgb.shape[1]) // PREVIEW_MAX_WIDTH)
        rgb = rgb[::step, ::step] if step > 1 else rgb
        temporary.write_bytes(png_bytes(rgb))
        width, height = int(rgb.shape[1]), int(rgb.shape[0])
    temporary.replace(target)
    return {"schema": SCHEMA, "record": "frame", "path": path, "stream": stream, "file": target.name, "format": form,
            "width": width, "height": height, "stamp": stamp, "seq": seq}


def snapshot(address: str, *, who: str, timeout_s: float = 15.0) -> tuple[Any, Any, Any]:
    """Ask the device's part for one snapshot (``request`` <- ``identify``), then read the frame its ports carry after it.
    Returns ``(UserResponse, colour Image or None, depth Image or None)``. Query-only on the device's side: the part streams
    one frameset and goes idle again (driver_realsense ``IdleRealSenseCamera._identify``)."""

    from robot_msgs.interaction import CommandRequest  # noqa: PLC0415
    from robot_msgs.std import Header  # noqa: PLC0415

    ports, client = _client(address, who, 2.0)
    try:
        outs = {}
        for name in ("response", "current_state", "depth"):
            try:
                outs[client.port(name, "out")] = name
            except ports.Answer:
                if name != "depth":  # WHY optional: a colour camera's component (camera/rgb) has no depth port
                    raise
        frames = set(outs.values()) - {"response"}
        client.subscribe(sorted(outs))
        client.pump(0.3)
        client.news.clear()
        request_id = f"robotdx-watch-{os.getpid()}-{time.monotonic_ns()}"
        client.write(client.port("request", "in"), CommandRequest(header=Header(stamp=time.time()), request_id=request_id,
                                                                 text=SNAPSHOT_VERB, verb=SNAPSHOT_VERB, source=who))
        response, got, deadline = None, {}, time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            client.pump(0.05, early=True)
            while client.news:
                _, name, value = client.news.popleft()
                which = outs.get(name)
                if which == "response" and getattr(value, "request_id", None) == request_id:
                    response = value
                elif which and response is not None:
                    got[which] = value  # only a frame published after the answer carries the snapshot
            if response is not None and (response.status != "done" or frames <= set(got)):
                break
        return response, got.get("current_state"), got.get("depth")
    finally:
        client.close()


def frame_key(image: Any) -> str | None:
    """Which frameset an Image carries (``snapshot_seq``, ``snapshot_stamp``, ``frame_number`` or its stamp), None for the idle
    0 x 0 frame."""

    data = getattr(image, "data", None)
    if data is None or not getattr(data, "size", 0):
        return None
    header = getattr(image, "header", None)
    meta = getattr(header, "meta", None) or {}
    # a viewer window's frameset (snapshot_*), else a streaming part's own frame number, else its stamp
    return meta.get("snapshot_seq") or meta.get("snapshot_stamp") or meta.get("frame_number") or repr(getattr(header, "stamp", None))


def _frame_stamp(image: Any) -> float:
    header = getattr(image, "header", None)
    return float((getattr(header, "meta", None) or {}).get("snapshot_stamp") or getattr(header, "stamp", 0.0) or time.time())


def emit_frames(directory: Path, contract: str, color: Any, depth: Any, *, seq: int, path: str) -> list[dict]:
    """Draw ``color`` (+ ``depth``) into the frame directory; their frame records (printed by the caller)."""

    colour_stream = CAMERA_STREAMS.get(contract, CAMERA_STREAMS["camera/rgbd"])[0]["name"]
    records = []
    for stream, image in ((colour_stream, color), ("depth", depth)):
        data = getattr(image, "data", None)
        if data is None or not data.size:
            continue
        if str(getattr(image, "format", "")).lower() in ("jpeg", "jpg", "mjpeg"):  # a CompressedImage the camera encoded
            records.append(write_encoded(directory, stream, bytes(data), stamp=_frame_stamp(image), seq=seq, path=path))
            continue
        rgb = depth_picture(data) if stream == "depth" else color_picture(image)
        if rgb is not None:
            records.append(write_frame(directory, stream, rgb, stamp=_frame_stamp(image), seq=seq, path=path))
    return records


def has_switch(config: Any) -> bool:
    """Whether a part switches its streams on a set_config: its current_config's ``apply`` tiers (header.meta, like_keras A80)
    name ``color_enabled`` as live or restart. WHY not the field alone: every robot_msgs 0.37 CameraConfig has the field, and a
    part without a switch (driver_obsbot) refuses it, so the page would wait for frames that never come (seen live 2026-12-11)."""

    if config is None or not hasattr(config, "color_enabled"):
        return False
    try:
        tiers = json.loads((getattr(getattr(config, "header", None), "meta", None) or {}).get("apply") or "{}")
    except (TypeError, ValueError):
        return False
    return tiers.get("color_enabled") in ("live", "restart")


def _switched(config: Any, on: bool, depth: bool) -> Any:
    """A set_config of ``config``'s type naming ONLY the streams (``color_enabled`` / ``depth_enabled``): every other field None,
    "leave as is" (robot_components robot.py). WHY not the read-back config with two fields changed: its other fields are the
    fixed tier, and naming them refuses the whole set (atomic), seen live 2026-12-11."""

    return type(config)(color_enabled=on, depth_enabled=on and depth)


def view(address: str, *, who: str, emit, status, renew_s: float = RENEW_S, until=lambda: False, on_switch=None) -> None:
    """Stream a camera part's frames while the page looks: subscribe ONCE to its ports and hand every NEW frameset to
    ``emit`` (colour as ``emit(color, None)``, depth as ``emit(None, depth)``, the newest only: one that arrived while the last
    was drawn is skipped, never queued). ``status(level, code, message)`` says a refusal. Returns when ``until()`` (tests) or
    raises when the deployment goes away.

    How the part is kept streaming, by what it offers:
    - **a stream switch** (its ``current_config`` has ``color_enabled``, robot_msgs 0.37 CameraConfig; driver_realsense PEP 0005):
      ``set_config`` with the streams on, sent again whenever ``current_config`` says they are off; ``on_switch(depth)`` is told
      once, so the caller can switch them off when this watch ends (``unview``);
    - else **the viewer window**: ``identify`` every ``renew_s`` (driver_obsbot part.py: each ask keeps its stream open)."""

    from robot_msgs.interaction import CommandRequest  # noqa: PLC0415
    from robot_msgs.std import Header  # noqa: PLC0415

    ports, client = _client(address, who, 2.0)
    try:
        outs = {}
        try:
            # WHY the camera's own JPEG when the part offers it (robot_components CameraComponent.compressed, robot_msgs
            # CompressedImage): current_state is the same frame decoded, ~6 MB a 1080p frame (docs/peps/0025)
            outs[client.port("compressed", "out")] = "current_state"
        except ports.Answer:
            pass
        for name in ("response", "current_state", "depth", "current_config"):
            if name == "current_state" and "current_state" in outs.values():
                continue
            try:
                outs[client.port(name, "out")] = name
            except ports.Answer:
                if name in ("response", "current_state"):  # WHY optional: a colour camera's component (camera/rgb) has no depth port
                    raise
        has_depth = "depth" in outs.values()
        request = client.port("request", "in")
        try:
            set_config = client.port("set_config", "in")
        except ports.Answer:
            set_config = None
        client.subscribe(sorted(outs))
        prefix = f"robotdx-watch-{os.getpid()}-"
        last, config, told, seen = {"current_state": None, "depth": None}, None, False, 0.0
        # WHY wait up to CONFIG_WAIT_S for current_config first: it says whether the part has a stream switch; asking identify of
        # a part that streams is refused, and a viewer window is the fallback only
        opened, asked = time.monotonic(), 0.0
        while not until():
            switch = set_config is not None and has_switch(config)
            decided = config is not None or time.monotonic() - opened >= CONFIG_WAIT_S
            if switch:
                # WHY once, and again only when no frame came for STALL_S: a stream switch is the restart tier (like_keras A80), so
                # a set_config every second restarted the camera's pipeline every second and no frame came; and current_config
                # is not republished after the switch (seen live 2026-12-11), so the frames, not the config, say it streams
                if asked == 0.0 or (time.monotonic() - max(asked, seen) >= STALL_S):
                    asked = time.monotonic()
                    client.write(set_config, _switched(config, True, has_depth))
                if not told and on_switch is not None:
                    told = True
                    on_switch(has_depth)
            elif decided and time.monotonic() - asked >= renew_s:
                asked = time.monotonic()
                client.write(request, CommandRequest(header=Header(stamp=time.time()), request_id=f"{prefix}{time.monotonic_ns()}",
                                                     text=SNAPSHOT_VERB, verb=SNAPSHOT_VERB, source=who))
            client.pump(0.01, early=True)
            newest = {}
            while client.news:
                _, name, value = client.news.popleft()
                which = outs.get(name)
                if which == "response" and str(getattr(value, "request_id", "")).startswith(prefix) and value.status != "done":
                    # WHY unknown for a part that offers no snapshot: it is not broken, it simply has no picture to give on ask
                    offered = "offers no utility" not in str(value.text)
                    status("warn" if offered else "unknown", "SnapshotRefused" if offered else "NoSnapshot", f"{SNAPSHOT_VERB}: {value.text}")
                elif which == "current_config":
                    config = value
                elif which in last:
                    newest[which] = value  # WHY the newest only: one that arrived while the last was drawn is skipped
            # WHY each port on its own (not paired by frameset): colour and depth ride separate ports and arrive in separate pumps
            for which, value in newest.items():
                key = frame_key(value)
                if key is not None and key != last[which]:
                    last[which], seen = key, time.monotonic()
                    emit(value, None) if which == "current_state" else emit(None, value)
    finally:
        client.close()


def unview(address: str, watch_pid: int, *, who: str) -> int:
    """The sentinel of a watch that switched a part's streams on: wait until the watch process ``watch_pid`` is gone (the host
    kills a watch's whole group, SIGKILL, when its page stops beating), then switch the streams off again.
    WHY a separate process in its own session (2026-12-11): a plug-in deployment is idle unless a viewer asks (robot_drivers
    PEP 0006), and a killed watch can clean up nothing itself."""

    while Path(f"/proc/{watch_pid}").exists():
        time.sleep(0.2)
    ports, client = _client(address, who, 2.0)
    try:
        config_port = client.port("current_config", "out")
        client.subscribe([config_port])
        config, deadline = None, time.monotonic() + 5.0
        while config is None and time.monotonic() < deadline:
            client.pump(0.05, early=True)
            while client.news:
                _, name, value = client.news.popleft()
                if name == config_port:
                    config = value
        if not has_switch(config):
            return 0
        # WHY whatever current_config says: it is not republished after a switch, so "off" there may be stale
        client.write(client.port("set_config", "in"), _switched(config, False, False))
        client.pump(0.5)  # the write goes out before the socket closes
        return 0
    finally:
        client.close()


STATE_HZ_MAX = 30.0  # a state watch prints at most this many readings a second (the newest; the page paints each one)


def wanted() -> bool:
    """Whether someone wants this watch's output now: the host touches the file ``IO_DIAGNOSTICS_WANTED`` names while a page
    beats or a client reads it. WHY (the Foxglove model, docs/peps/0025): the host keeps a watch warm while its deployment runs,
    so the newest value is always at hand, but it draws and prints nothing nobody looks at (like_keras A82, "write only what
    someone watches"). No file named (an older host, a test): always."""

    wanted_file = os.environ.get("IO_DIAGNOSTICS_WANTED")
    if not wanted_file:
        return True
    try:
        return time.time() - os.stat(wanted_file).st_mtime <= WANTED_S
    except OSError:
        return False


def epoch_stamp(value: Any) -> float:
    """A message's header stamp as UNIX epoch seconds, host clock. WHY: a driver may stamp with the monotonic clock (driver_moteus'
    ServoState: seconds since boot), and the page's capture-to-paint latency subtracts it from its own epoch clock; both run on
    this computer, so a stamp below 1e9 is moved over by the clocks' difference now."""

    stamp = float(getattr(getattr(value, "header", None), "stamp", 0.0) or 0.0)
    if stamp <= 0.0:
        return time.time()
    return stamp + (time.time() - time.monotonic()) if stamp < 1e9 else stamp


def state_watch(table: dict, path: str) -> int:
    """While a page beats: the part's ``current_state`` as a reading line per new value (at most STATE_HZ_MAX a second), read
    from its like_keras deployment's port, never a command. WHY (Zach, 2026-12-11: "show the state and achieve Foxglove level
    latency"; the acceptance test's CAN line): the 15 s diagnose was the only reader of a board's state, so its page showed a
    value up to 15 s old; a Foxglove panel shows each message as it arrives."""

    source = table["plugin"]
    device = json.loads(os.environ.get("IO_DIAGNOSTICS_DEVICE") or "{}")
    period_s = float(table.get("watch_period_s", WATCH_PERIOD_S))
    common = {"schema": SCHEMA, "record": "status", "path": path, "name": f"{source}: watch", "source": source}
    gap = 1.0 / STATE_HZ_MAX

    def status(level: str, code: str, message: str) -> None:
        print(json.dumps({**common, "level": level, "code": code, "stamp": time.time(), "message": message}), flush=True)

    from robot_drivers.component import COMPONENT_CLASS  # noqa: PLC0415

    contract_of_impl = {impl: key for key, impl in COMPONENT_CLASS.items()}
    while True:
        try:
            address = owner_address(table, device)
            ports, client = _client(address, f"robotdx watch pid {os.getpid()}", 2.0)
            try:
                row = next((row for row in owner_rows(client.sheet, contract_of_impl) if row["path"] == path), None)
                port = (row or {}).get("ports", {}).get("state")
                if port is None:
                    status("unknown", "NoStatePort", f"the deployment at {address} exposes no current_state for {path or 'the device'}")
                    time.sleep(period_s)
                    continue
                client.subscribe([port])
                printed, flowing = 0.0, False
                while True:
                    client.pump(0.05, early=True)
                    newest = None
                    while client.news:
                        _, name, value = client.news.popleft()
                        if name == port:
                            newest = value
                    if newest is None or time.monotonic() - printed < gap or not wanted():
                        continue
                    printed = time.monotonic()
                    if not flowing:
                        flowing = True
                        status("ok", "Streaming", "state arrives from the device's like_keras deployment")
                    print(json.dumps({"schema": SCHEMA, "record": "reading", "path": path, "source": source,
                                      "page": row["contract"] or table.get("contract", ""), "value": plain(newest),
                                      "stamp": epoch_stamp(newest), "expected_period_s": gap}), flush=True)
            finally:
                client.close()
        except NoOwner as error:
            status("unknown", "NoOwner", str(error))
        except Exception as error:  # noqa: BLE001  WHY: a dropped connection is a status line; the next period reconnects
            status("warn", "StateWatchFailed", f"{type(error).__name__}: {error}")
        time.sleep(period_s)


def watch(table: dict, path: str) -> int:
    """While a page beats: stream the device part's frames (``view``) into ``IO_DIAGNOSTICS_FRAME_DIR``, print their records;
    a part that is no camera streams its state instead (``state_watch``)."""

    if not watch_streams(table):
        return state_watch(table, path)

    source = table["plugin"]
    directory = Path(os.environ.get("IO_DIAGNOSTICS_FRAME_DIR") or ".")
    directory.mkdir(parents=True, exist_ok=True)
    device = json.loads(os.environ.get("IO_DIAGNOSTICS_DEVICE") or "{}")
    period_s, contract = float(table.get("watch_period_s", WATCH_PERIOD_S)), table.get("contract", "")
    common = {"schema": SCHEMA, "record": "status", "path": path, "name": f"{source}: watch", "source": source}
    seq = 0
    import threading  # noqa: PLC0415

    printing = threading.Lock()

    def status(level: str, code: str, message: str) -> None:
        with printing:
            print(json.dumps({**common, "level": level, "code": code, "stamp": time.time(), "message": message}), flush=True)

    # WHY one drawing thread per stream, each holding only the newest frame (2026-12-11, the real D405 at 30 fps): drawing colour
    # then depth in the reading thread took ~18 ms a frameset, so the reader fell behind and frames aged; JPEG encoding releases
    # the GIL, so the two streams draw side by side, and a frame that arrives while its stream is drawing replaces the waiting one
    slots: dict[str, list] = {"color": [None], "depth": [None]}
    ready = {name: threading.Event() for name in slots}

    def draw(name: str) -> None:
        nonlocal seq
        while True:
            ready[name].wait()
            ready[name].clear()
            value, slots[name][0] = slots[name][0], None
            if value is None:
                continue
            with printing:
                seq += 1
                number = seq
            records = emit_frames(directory, contract, value if name == "color" else None, value if name == "depth" else None,
                                  seq=number, path=path)
            with printing:
                for record in records:
                    print(json.dumps(record), flush=True)

    for name in slots:
        threading.Thread(target=draw, args=(name,), name=f"draw {name}", daemon=True).start()

    flowing = [False]  # a frame came since the last (re)connect

    def emit(color: Any, depth: Any) -> None:
        if not flowing[0]:
            # WHY an ok line on the first frame: a warn from a dropped connection otherwise stayed on the device's row after
            # the stream came back (seen live 2026-12-11)
            flowing[0] = True
            status("ok", "Streaming", "frames arrive from the device's like_keras deployment")
        if not wanted():
            return
        for name, value in (("color", color), ("depth", depth)):
            if value is not None:
                slots[name][0] = value
                ready[name].set()

    while True:
        socket_path = next((candidate for key in device_keys(device) if answers(candidate := sockets_dir() / f"{key}.sock")), None)
        if socket_path is None:
            status("unknown", "NoOwner", "no like_keras deployment answers for this device: no picture to show")
        else:
            address = f"unix:{socket_path}"

            flowing[0] = False
            try:
                # WHY no unview sentinel any more (the Foxglove model, docs/peps/0025): a camera deployment streams while it
                # runs; switching it off when this watch ends made the next look pay the camera's start again
                view(address, who=f"robotdx watch pid {os.getpid()}", emit=emit, status=status)
            except Exception as error:  # noqa: BLE001  WHY: a dropped connection is a status line; the next period reconnects
                status("warn", "SnapshotFailed", f"{type(error).__name__}: {error}")
        time.sleep(period_s)


def diagnose(table: dict) -> list[dict]:
    source, period_s = table["plugin"], float(table.get("period_s", 10.0))
    wait_s = float(table.get("wait_s", WAIT_S))
    lines: list[dict] = []
    for group, title in (table.get("groups") or {}).items():
        lines.append({"schema": SCHEMA, "record": "entity", "path": group, "name": title, "kind": "bus", "part_of": None,
                      "owner": source})  # no parent edge: the host hangs it on the device the plugin runs for
    if table.get("owner"):
        device = json.loads(os.environ.get("IO_DIAGNOSTICS_DEVICE") or "{}")
        lines += owner_lines(table, device, source=source, period_s=period_s, wait_s=wait_s)
    for part in table.get("parts", []):
        entity = part["entity"]
        title = part.get("title") or part.get("name") or entity
        parent = entity.rpartition("/")[0]
        try:
            if part.get("attach"):
                names = {**PORTS, **(part.get("ports") or {})}
                got, missing = subscribe(part["attach"], names, who=f"robotdx {source}", wait_s=wait_s)
                address, key = part["attach"], table["contract"]
            else:
                component, contract = build_component(part)
                got, missing, address = read_component(component, name=part.get("name") or entity, hz=float(part.get("hz", 100.0)),
                                                       wait_s=wait_s)
                key = contract.key
        except NoComponent as error:
            lines += error_lines(entity, title, "NoComponent", str(error), source=source, period_s=period_s, parent=parent)
            continue
        except Exception as error:  # noqa: BLE001  WHY: one part that cannot be reached is its own error row, never the run's crash
            lines += error_lines(entity, title, "ComponentUnreachable", f"{type(error).__name__}: {error}", source=source,
                                 period_s=period_s, parent=parent)
            continue
        lines += records_for(entity, title, key, got, missing, source=source, period_s=period_s, address=address,
                             hardware_id=part.get("hardware_id", ""), parent=parent)
    return lines


CALL_TIMEOUT_S = 10.0


def act(table: dict, action: str, path: str, *, dry_run: bool) -> int:
    """One utility on one row, over the owner's own port: ``lk call <addr> <part>__request '{verb: <u>, args: [1.0]}'`` (``args
    (1.0,)`` = the dry run, robot_components' utility convention). Prints one ``action-result`` line; exit 0 answered, 2 refused.

    WHY a write on the part's request port and nothing else (docs/peps/0012): RobotDx reaches a part only through its like_keras
    component; the owner runs the utility, RobotDx only asks."""

    common = {"schema": SCHEMA, "record": "action-result", "action": action, "path": path, "dry_run": dry_run, "source": table["plugin"]}

    def answer(code: int, **fields) -> int:
        print(json.dumps({**common, "stamp": time.time(), **fields}, default=str))
        return code

    device = json.loads(os.environ.get("IO_DIAGNOSTICS_DEVICE") or "{}")
    try:
        address = owner_address(table, device)
    except NoOwner as error:
        return answer(2, ok=False, code="NoOwner", message=str(error))
    from like_keras import ports  # noqa: PLC0415

    try:
        client = ports.PortClient(address, f"robotdx pid {os.getpid()}", timeout_s=2.0)
    except ports.Answer as error:
        return answer(2, ok=False, code="NoOwner", message=str(error.reply.get("refused") or error))
    try:
        row = next((row for row in owner_rows(client.sheet, {}) if row["path"] == path), None)
        if row is None or not row["request"]:
            return answer(2, ok=False, code="NoRequestPort",
                          message=f"the owner at {address} exposes no request port for {path or 'the device'}")
        text = json.dumps({"verb": action, "args": [1.0] if dry_run else []})
        try:
            found = ports.call(client, row["request"], text, reply_spec=None, timeout_s=CALL_TIMEOUT_S)
        except ports.Answer as error:
            reply = error.reply.get("reply") if isinstance(error.reply.get("reply"), Mapping) else None
            if reply is not None:
                result = decode_reply(reply)
                return answer(2, ok=False, message=result["message"], values=result["values"])
            return answer(2, ok=False, code="Refused", message=str(error.reply.get("refused") or error))
    finally:
        client.close()
    result = decode_reply(found["reply"])
    return answer(0 if result["ok"] else 2, ok=result["ok"], message=result["message"], values=result["values"],
                  dry_run=result["dry_run"] if found["reply"].get("status") == "done" else dry_run, ms=found.get("ms"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--component", required=True, help="the declaration's [component] table as JSON")
    parser.add_argument("verb", choices=("describe", "diagnose", "probe", "act", "watch", "unview"))
    parser.add_argument("--address", default="", help="unview: the deployment's attach address")
    parser.add_argument("--watch-pid", type=int, default=0, help="unview: the watch whose end switches the streams off")
    parser.add_argument("--device", default="")
    parser.add_argument("--action", default="")
    parser.add_argument("--path", default="", help="act / watch: the row (component) under the device; \"\" = the device")
    parser.add_argument("--dry-run", action="store_true")
    arguments, _ = parser.parse_known_args(argv)
    table = json.loads(arguments.component)
    if arguments.verb == "describe":
        print(json.dumps(describe(table)))
        return 0
    if arguments.verb == "watch":
        return watch(table, arguments.path)
    if arguments.verb == "unview":
        return unview(arguments.address, arguments.watch_pid, who=f"robotdx unview pid {os.getpid()}")
    if arguments.verb == "act":
        return act(table, arguments.action, arguments.path, dry_run=arguments.dry_run)
    for line in diagnose(table):
        print(json.dumps(line, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
