"""RobotDx's ONE way to a part: subscribe to its like_keras component's ports (``current_state``, ``current_config``,
``diagnostics``) and hand what arrives to the host as diagnostics-record/0 lines, drawn with the contract's page.

    python component_subscriber.py --component '<json>' describe
    python component_subscriber.py --component '<json>' diagnose --device <id>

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
import sys
import time
import typing
from collections.abc import Mapping
from typing import Any

SCHEMA = "diagnostics-record/0"
PAGE_SCHEMA = "contract-page/0"
PORTS = {"state": "current_state", "settings": "current_config", "diagnostics": "diagnostics"}
"""What RobotDx reads, by page source: the standard robot ports every robot_components part publishes."""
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
        system.expose(*(getattr(component.o, port) for port in PORTS.values()))
    deployment = lk.Deployment(system)
    deployment.place(system.part, hz=hz)
    return deployment


def read_component(component: Any, *, name: str = "part", hz: float = 100.0, wait_s: float = WAIT_S) -> tuple[dict, dict, str]:
    """Run ``component`` in its own like_keras deployment and read it as RobotDx does: through its exposed ports only.
    Returns ``(values by page source, why a source is missing, the attach address it was read at)``."""

    deployment = served(component, name, hz)
    deployment.start()
    try:
        address = deployment.describe()["attach"]["socket"]
        got, missing = subscribe(address, dict(PORTS), who=f"robotdx pid {os.getpid()}", wait_s=wait_s)
        return got, missing, address
    finally:
        deployment.stop()


# ---------------------------------------------------------------------------------------------------- records


def records_for(entity: str, title: str, contract_key: str, got: dict, missing: dict, *, source: str, period_s: float,
                address: str, hardware_id: str = "", parent: str = "") -> list[dict]:
    """The lines for one part: its entity, one status per standard port (the component's own diagnostics verdict, or why a
    port is silent), and its ``reading`` on the contract's page (state as ``value``, settings as ``sources.settings``)."""

    stamp = time.time()
    common = {"schema": SCHEMA, "path": entity, "source": source, "stamp": stamp, "expected_period_s": period_s}
    # WHY no "via": in the record contract via is the tree's parent edge, and part_of already is one; how the part is reached
    # rides on the component status's "via" value (2026-12-11: "has both via and part_of" on every subscriber row)
    lines: list[dict] = [{"schema": SCHEMA, "record": "entity", "path": entity, "name": title, "kind": "node",
                          "part_of": parent or None, "hardware_id": hardware_id or f"like_keras:{source}/{entity}", "owner": source}]
    record = got.get("diagnostics")
    if record is not None:
        level = record.level if record.level in LEVELS else "unknown"
        status = {**common, "record": "status", "name": f"{title}: component", "level": level, "message": record.message,
                  "values": [{"key": "via", "value": f"like_keras component ports at {address}"}]}
        if level != "ok":
            status["code"] = record.code or "ComponentDiagnostics"
        if record.mode:
            status["mode"] = record.mode
        if record.uptime_s is not None and math.isfinite(record.uptime_s):
            status["uptime_s"] = record.uptime_s
        lines.append(status)
    for port_source, why in sorted(missing.items()):
        lines.append({**common, "record": "status", "name": f"{title}: {PORTS.get(port_source, port_source)}", "level": "error",
                      "code": "NoPortValue", "message": why})
    if "state" in got:
        reading = {**common, "record": "reading", "page": contract_key, "value": plain(got["state"])}
        if "settings" in got:
            reading["sources"] = {"settings": plain(got["settings"])}
        lines.append(reading)
    return lines


def error_lines(entity: str, title: str, code: str, message: str, *, source: str, period_s: float, parent: str = "") -> list[dict]:
    return [{"schema": SCHEMA, "record": "entity", "path": entity, "name": title, "kind": "node", "part_of": parent or None,
             "owner": source, "hardware_id": f"like_keras:{source}/{entity}"},
            {"schema": SCHEMA, "record": "status", "path": entity, "name": f"{title}: component", "level": "error", "code": code,
             "message": message, "source": source, "stamp": time.time(), "expected_period_s": period_s}]


# ---------------------------------------------------------------------------------------------------- verbs


def describe(table: dict) -> dict:
    contract = contract_for(table["contract"])
    page = page_json(contract)
    return {"schema": SCHEMA, "name": table["plugin"], "matches": table.get("matches", ["host"]), "actions": [],
            "contract": contract.key, "pages": {contract.key: page} if page else {},
            "via": "like_keras component ports (current_state, current_config, diagnostics)"}


def diagnose(table: dict) -> list[dict]:
    source, period_s = table["plugin"], float(table.get("period_s", 10.0))
    wait_s = float(table.get("wait_s", WAIT_S))
    lines: list[dict] = []
    for group, title in (table.get("groups") or {}).items():
        lines.append({"schema": SCHEMA, "record": "entity", "path": group, "name": title, "kind": "bus", "part_of": None,
                      "owner": source})  # no parent edge: the host hangs it on the device the plugin runs for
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--component", required=True, help="the declaration's [component] table as JSON")
    parser.add_argument("verb", choices=("describe", "diagnose", "probe", "act"))
    parser.add_argument("--device", default="")
    arguments, _ = parser.parse_known_args(argv)
    table = json.loads(arguments.component)
    if arguments.verb == "describe":
        print(json.dumps(describe(table)))
        return 0
    if arguments.verb == "act":
        # WHY: an action is a write on the component's ports (set_state / set_config / request); none is declared yet
        print(json.dumps({"ok": False, "error": "no actions: RobotDx writes to a part only through its component's ports, and "
                                                "this declaration offers none yet"}))
        return 2
    for line in diagnose(table):
        print(json.dumps(line, allow_nan=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
