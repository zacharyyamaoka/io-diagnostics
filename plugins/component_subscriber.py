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


def records_for(entity: str, title: str, contract_key: str, got: dict, missing: dict, *, source: str, period_s: float,
                address: str, hardware_id: str = "", parent: str = "", via: str | None = None, kind: str = "node") -> list[dict]:
    """The lines for one part: its entity, one status per standard port (the component's own diagnostics verdict, or why a
    port is silent), and its ``reading`` on the contract's page (state as ``value``, settings as ``sources.settings``)."""

    stamp = time.time()
    common = {"schema": SCHEMA, "path": entity, "source": source, "stamp": stamp, "expected_period_s": period_s}
    # WHY no "via": in the record contract via is the tree's parent edge, and part_of already is one; how the part is reached
    # rides on the component status's "via" value (2026-12-11: "has both via and part_of" on every subscriber row)
    lines: list[dict] = [{"schema": SCHEMA, "record": "entity", "path": entity, "name": title, "kind": kind, **_edge(parent, via),
                          "hardware_id": hardware_id or f"like_keras:{source}/{entity}", "owner": source}]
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
        lines.append({**common, "record": "status", "name": f"{title}: {({**PORTS, **EXTRA_PORTS}).get(port_source, port_source)}",
                      "level": "error",
                      "code": "NoPortValue", "message": why})
    if "state" in got:
        reading = {**common, "record": "reading", "page": contract_key, "value": joined_state(got)}
        if "settings" in got:
            reading["sources"] = {"settings": plain(got["settings"])}
        lines.append(reading)
    return lines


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


def owner_rows(sheet: Mapping, contract_of_impl: Mapping[str, str]) -> list[dict]:
    """Every component of the owner's deployment as a row: ``{path, via, contract, ports: {source: exposed name}}``, parents
    first. ``contract_of_impl`` maps a component class name to its contract key (robot_drivers.COMPONENT_CLASS, inverted)."""

    system, rows = sheet["system"], []
    for component, info in sheet.get("components", {}).items():
        path = row_path(component, system)
        impl = str(info.get("impl", "")).rpartition(":")[2]
        ports = {source: name for source, port in {**PORTS, **EXTRA_PORTS}.items() for name, ref in sheet.get("exposed", {}).items()
                 if ref == f"{component}.{port}"}
        rows.append({"path": path, "via": path.rpartition("/")[0] or None, "contract": contract_of_impl.get(impl, ""),
                     "ports": ports})
    return sorted(rows, key=lambda row: (row["path"].count("/"), row["path"]))


def label_of(state: Any, fallback: str) -> str:
    """The part's own name as its reading reports it (ServoState.name, a bus status's header.frame_id), else the row's path."""

    value = plain(state) if state is not None else {}
    if isinstance(value, dict):
        name = value.get("name")
        if isinstance(name, list) and name and isinstance(name[0], str) and name[0]:
            return name[0]
        frame = field_of(value, "header.frame_id")
        if isinstance(frame, str) and frame:
            return frame
    return fallback


class NoOwner(RuntimeError):
    """The device is claimed by its driver but no owner deployment answers on its socket: RobotDx starts none (it only attaches)."""


def read_owner(table: dict, device: Mapping, *, wait_s: float) -> tuple[list[dict], str]:
    """Attach to the device's owner, the like_keras deployment serving ``$XDG_RUNTIME_DIR/like_keras/<device key>.sock``, and read
    its rows. Returns ``(rows, the attach address)``; each row gains ``got`` / ``missing`` per page source. Raises NoOwner.

    WHY attach-only (Zach, 2026-12-11: "agreed that robot DX baseically should just attach"): starting the owner is udev + a
    per-device systemd user unit (the plug-in chat's lane, PEP 0013's socket rule); a viewer that launched owners would race them."""

    from robot_drivers.component import COMPONENT_CLASS  # noqa: PLC0415

    contract_of_impl = {impl: key for key, impl in COMPONENT_CLASS.items()}
    keys = device_keys(device)
    socket_path = next((path for key in keys if answers(path := sockets_dir() / f"{key}.sock")), None)
    if socket_path is None:
        hint = f" (by hand: {table['owner_hint'].format(serial=device.get('serial') or '', key=keys[0] if keys else '')})" \
            if table.get("owner_hint") else ""
        where = sockets_dir() / f"{keys[0]}.sock" if keys else "no socket (the device has no USB ids)"
        raise NoOwner(f"claimed by {table['plugin']}; no owner answers at {where}{hint}")
    address = f"unix:{socket_path}"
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
                          "message": f"attached to the device's owner: {len(rows)} component{'s' * (len(rows) != 1)} at {address}",
                          "values": [{"key": "via", "value": f"like_keras owner at {address}"}]}]
    for row in rows:
        title = label_of(row["got"].get("state"), row["path"] or source)
        found = records_for(row["path"], title, row["contract"] or "", row["got"], row["missing"], source=source,
                            period_s=period_s, address=address, via=row["via"] or "")
        if not row["path"]:
            # WHY no entity line for the device row: it is the OS's (name, hardware id); the owner adds its status and page only
            found = [line for line in found if line["record"] != "entity"]
        lines += found
    return lines


# ---------------------------------------------------------------------------------------------------- verbs


def describe(table: dict) -> dict:
    keys = list(dict.fromkeys([table["contract"], *table.get("contracts", [])]))
    pages = {key: page for key in keys if (page := page_json(contract_for(key)))}
    return {"schema": SCHEMA, "name": table["plugin"], "matches": table.get("matches", ["host"]), "actions": [],
            "contract": table["contract"], "pages": pages,
            "via": "like_keras component ports (current_state, current_config, diagnostics)"}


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
