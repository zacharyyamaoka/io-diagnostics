"""The Developer view: the driver registry, the devices plugged in now and which driver claims each (and how strongly), and
every /dev node and like_keras attach socket with who may open it and who has it open. Read-only and passive.

Three tables, each one calm answer per row (``answer``) with a shape-and-word ``health`` only for a problem, and the rest
of the row one click away (data-ui's table opens a row):

- **drivers**  each driver repo's robot-driver.toml ``[[driver]]`` (io_facts.registry, read with tomllib: no driver imported)
- **devices**  each USB device (hubs folded away) with its /dev nodes and kernel netdevs (an fdcanusb's ``can0``), and every
               tty / video node / network interface on no USB device; the driver(s) whose ``[[driver.match]]`` claim it
- **ports**    each /dev node: owner, group, mode, whether you may open it (io_facts.dev_access) and which processes have it
               open (io_facts.open_files' /proc pass); and each attach socket under ``$XDG_RUNTIME_DIR/like_keras``

Problems (``▲ warn``): a vid:pid-only claim (a generic id: 0483:5740 is ST's Virtual COM Port, 1209:2323 candleLight, so
the claim can land on the wrong device), two drivers claiming one device, a claimed device with no owner (nobody has its
node open, no attach socket is named after it), a node opened by two processes (pyserial opens without a lock: the second
reader silently steals bytes), a node you may not open, an attach socket nobody answers on.

WHY an attach socket is matched to a device by its file name being the device's owner name (``usb:0483:5740:272813EF.sock``:
the key without the port when a serial names it, robot_drivers PEP 0006, which decided the rule 0013 left open), or, for an
older owner, the full key (``...@1-3.sock``). Owner state, pid and "started by" come from the name's lock and its
``lk-owner@`` unit (io_facts.owners), read-only. See docs/peps/0013-a-developer-view-of-the-driver-registry-and.md; the registry's
source is docs/peps/0015-robotdx-reads-the-driver-registry-from-robot-driver.md.
"""

from __future__ import annotations

import os
import socket
from pathlib import Path

from io_facts import dev_access, open_files, owners as owner_facts, registry

WARN = "▲ warn"  # dx/feed.js MARK.warn: a shape and a word, never only a colour; OK is empty
SOCKET_TIMEOUT_S = 0.3


# ----- inputs ---------------------------------------------------------------------------------------------------------
def holders_under(root: Path) -> dict:
    """``{"/dev/ttyACM0": [[pid, comm], ...]}`` from one pass over ``root``/proc (open_files.scan: readlink only)."""

    return open_files.scan(Path(root) / "proc")["dev"]


def sockets_dir() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / "like_keras"


def attach_sockets(folder: Path | None = None) -> list[dict]:
    """Each ``*.sock`` in ``folder`` and whether something accepts on it. Connecting reaches a process, never a device."""

    folder = Path(folder) if folder is not None else sockets_dir()
    try:
        paths = sorted(path for path in folder.iterdir() if path.suffix == ".sock")
    except OSError:
        return []
    found = []
    for path in paths:
        probe = socket.socket(socket.AF_UNIX)
        probe.settimeout(SOCKET_TIMEOUT_S)
        try:
            probe.connect(str(path))
            answers, note = True, "answers"
        except OSError as error:
            answers, note = False, f"nothing answers ({type(error).__name__})"
        finally:
            probe.close()
        found.append({"path": str(path), "name": path.name[: -len(".sock")], "answers": answers, "note": note})
    return found


# ----- devices --------------------------------------------------------------------------------------------------------
def _usb_key(attrs: dict, serial: str | None) -> str:
    return f"usb:{attrs['vid']}:{attrs['pid']}" + (f":{serial}" if serial else "") + f"@{attrs['port']}"


def _device_rows(devices: list[dict]) -> list[dict]:
    """One row per USB device (not hubs, not root hubs) with its class nodes folded in, and one per class node on none."""

    by_id = {item["id"]: item for item in devices}
    rows: dict[str, dict] = {}
    for item in devices:
        attrs = item["attrs"]
        if item["bus"] != "usb" or not attrs.get("port") or attrs.get("is_hub"):
            continue
        rows[item["id"]] = {
            "id": item["id"], "name": item["product"] or item["label"], "kind": attrs.get("kind") or "device",
            "vendor": item["vendor"] or "", "product": item["product"] or "", "usb_id": attrs.get("usb_id", ""),
            "serial": item["serial"] or "", "port": attrs["port"], "plugged_at": attrs.get("plugged_at") or "",
            "nodes": [], "by_id": [], "netdevs": [], "keys": [_usb_key(attrs, item["serial"])], "child_keys": {},
            "hardware_id": attrs.get("hardware_id") or "",
        }
    for item in devices:
        if item["bus"] not in ("tty", "v4l", "net") or item["attrs"].get("kind") == "group":
            continue
        attrs = item["attrs"]
        row = rows.get(item["parent"] or "")
        if row is None:  # on no USB device: an on-board COM port, a PCI capture card's node, a NIC
            owner = by_id.get(item["parent"] or "") or {}
            row = rows.setdefault(item["id"], {
                "id": item["id"], "name": attrs.get("ifname") or attrs.get("dev") or item["label"],
                "kind": "network" if item["bus"] == "net" else attrs.get("kind") or item["bus"],
                "vendor": owner.get("vendor") or "", "product": item["product"] or owner.get("product") or "",
                "usb_id": "", "serial": "", "port": (item["parent"] or "").split(":", 1)[-1] if item["parent"] else "",
                "plugged_at": "", "nodes": [], "by_id": [], "netdevs": [], "keys": [], "child_keys": {}, "standalone": True,
                "hardware_id": attrs.get("hardware_id") or "",
            })
        if item["bus"] == "net":
            name = attrs.get("ifname") or item["label"]
            row["netdevs"].append(name)
            row["netdev_text"] = row.get("netdev_text", []) + [f"{name} ({attrs.get('kind')}, {attrs.get('operstate') or '?'})"]
            row["child_keys"][name] = [f"net:{name}"]
        elif attrs.get("dev"):
            row["nodes"].append(attrs["dev"])
            row["by_id"] += attrs.get("by_id") or []
            row.setdefault("node_links", {})[attrs["dev"]] = [*(attrs.get("by_id") or []), *(attrs.get("other_links") or [])]
            if item["bus"] == "tty":
                row["child_keys"][attrs["dev"]] = [f"tty:{path}" for path in [attrs["dev"], *(attrs.get("by_id") or []), *(attrs.get("other_links") or [])]]
    for row in rows.values():
        # WHY a node's own claim is its row's only when the row IS that node (an on-board COM port, a PCI NIC): an fdcanusb's can0 claimed
        # by driver_computer's NetworkInterface() does not make the computer driver the fdcanusb's (its USB id decides that)
        if row.get("standalone"):
            row["keys"] += [key for keys in row["child_keys"].values() for key in keys]
    return list(rows.values())


def _matches_of(driver: dict) -> list[dict]:
    """A driver row's ``[[driver.match]]`` entries (``{key, manufacturer, product}``); bare ``patterns`` when a row has none."""

    if driver.get("matches") is not None:
        return list(driver["matches"])
    return [{"key": pattern, "manufacturer": None, "product": None} for pattern in driver.get("patterns") or []]


def _claim(row: dict, driver: dict, keys: list[str] | None = None) -> dict | None:
    """How ``driver`` claims the device ``row`` (or one of its nodes' ``keys``): ``{"pattern", "match", "weak"}``, or None.

    The same words and strength as robot_drivers' ``devices.claim`` (``robot-drivers match``); the release gate
    (tools/release_gate.py) checks the two agree on every recorded device."""

    best = None
    for item in _matches_of(driver):
        pattern = item["key"]
        hit = next((key for key in (row["keys"] if keys is None else keys) if registry.key_matches(pattern, key)), None)
        if hit is None:
            continue
        transport = pattern.split(":", 1)[0]
        if transport != "usb":
            claim = {"pattern": pattern, "match": {"tty": "serial port path", "net": "interface name"}.get(transport, transport), "weak": False}
        else:
            pinned = registry.pattern_fields(pattern)
            wanted = {"vendor": item.get("manufacturer"), "product": item.get("product")}
            if any(text and str(text).lower() not in (row.get(field) or "").lower() for field, text in wanted.items()):
                continue  # WHY: the driver said which string it wants; a generic vid:pid with another string is not its
            if wanted["product"] or wanted["vendor"]:
                claim = {"pattern": pattern, "match": "vid:pid + product string" if wanted["product"] else "vid:pid + manufacturer string",
                         "weak": False}
            elif "serial" in pinned or "port" in pinned:
                claim = {"pattern": pattern, "match": "vid:pid + " + " + ".join(field for field in pinned if field in ("serial", "port")), "weak": False}
            else:
                claim = {"pattern": pattern, "match": "vid:pid only" if "pid" in pinned else "vendor id only", "weak": True}
        if best is None or (best["weak"] and not claim["weak"]):
            best = claim
    return best


# ----- the view -------------------------------------------------------------------------------------------------------
def build(devices: list[dict], reg: dict, *, root: Path | None, holders: dict | None, sockets: list[dict],
          user: dev_access.User | None = None, sockets_root: Path | None = None, units: dict | None = None) -> dict:
    """The three tables from the OS skeleton (io_facts.skeleton), a registry read, /proc's holders and the attach sockets.
    ``sockets_root`` (default: the attach socket folder) holds the owner names' locks; ``units`` the ``lk-owner@`` units
    (io_facts.owners.units(); default: none read, so a test or a fake machine never asks this box's systemd)."""

    drivers = [dict(item) for item in reg.get("drivers", [])]
    rows = _device_rows(devices)
    if user is None and root is not None:
        user = dev_access.user_facts(root)
    held = {node: [f"{pid} {comm}" for pid, comm in sorted(found)] for node, found in (holders or {}).items()}  # WHY sorted: /proc lists in no order
    for row in rows:
        # WHY (robot_drivers PEP 0006): an owner serves the device's key WITHOUT the port when a serial names it, so the same
        # adapter on another port keeps its address; the port stays a fact on the row
        row["owner_name"] = owner_facts.owner_name(row["keys"][0]) if row["keys"] else ""
    by_key = {key: row for row in rows for key in [*row["keys"], row["hardware_id"], row["owner_name"]] if key}
    live = root is not None and Path(root) == Path("/")
    # WHY live only by default: a fake machine (tests, a recorded rack) must not show this box's real owners
    lock_folder = Path(sockets_root) if sockets_root is not None else (sockets_dir() if live else None)
    if units is None and live:
        units = owner_facts.units()
    socket_owner = {item["name"]: item for item in sockets}

    for row in rows:
        claims = {driver["name"]: claim for driver in drivers if (claim := _claim(row, driver))}
        row["drivers"] = sorted(claims)
        first = claims[row["drivers"][0]] if claims else None
        row["match"] = first["match"] if first else ""
        row["node_claims"] = [] if row.get("standalone") else [
            f"{node}: {', '.join(names)}" for node, keys in row["child_keys"].items()
            if (names := sorted(driver["name"] for driver in drivers if _claim(row, driver, keys)))]
        node_holders = [holder for node in row["nodes"] for holder in held.get(node, [])]
        owners = list(dict.fromkeys(node_holders))
        names = list(dict.fromkeys(key for key in [row["owner_name"], *row["keys"], row["hardware_id"]] if key))
        live_sockets = [item for key in names if (item := socket_owner.get(key)) and item["answers"]]
        owners += [f"like_keras {item['name']}.sock" for item in live_sockets]
        row.update(owner_facts.owner_of(lock_folder, row["owner_name"], (units or {}).get(row["owner_name"]))
                   if row["owner_name"] and lock_folder is not None
                   else {"owner_state": "no owner" if row["owner_name"] else "", "owner_pid": None, "started_by": "",
                         "owner_why": ""})
        if row["owner_state"] == "no owner" and live_sockets:
            row["owner_state"] = "owned"  # an older owner that answers without the name's lock (a symlinked socket)
        row["owner"] = ", ".join(owners)
        why = []
        for name, claim in sorted(claims.items()):
            if claim["weak"]:
                why.append(f"{name}: {claim['match']} ({row['usb_id']}): other devices use this id too, and the driver checks no "
                           "manufacturer or product string")
        if len(claims) > 1:
            why.append(f"claimed by {len(claims)} drivers: {', '.join(row['drivers'])}")
        for node in row["nodes"]:
            if len(held.get(node, [])) > 1:
                why.append(f"{node} opened by {len(held[node])} processes: {', '.join(held[node])}")
        if claims and row["owner_state"] == "owner failed":
            why.append(f"owner failed: {row['owner_why']}")
        if claims and not owners and row["nodes"]:  # WHY nodes only: a NIC is read through sysfs; nobody needs to hold it
            why.append(f"claimed by {', '.join(row['drivers'])}, no owner: no process has its node open and no like_keras attach "
                       "socket is named after it")
        row["why"] = why
        row["health"] = WARN if why else ""
        row["problem"] = why[0] if why else ""
        row["answer"] = (f"{', '.join(row['drivers'])} · {row['match']}" + (f" · {row['owner']}" if row["owner"] else "")) if claims \
            else "unclaimed"  # WHY one word: most devices on a PC (keyboards, webcams) are nobody's, and that is calm

    names = [driver["name"] for driver in drivers]
    for driver in drivers:
        driver["claims_now"] = [row["name"] for row in rows if driver["name"] in row["drivers"]]
        problems = []
        if driver.get("error"):
            problems.append(driver["error"])
        if names.count(driver["name"]) > 1:
            problems.append(f"{names.count(driver['name'])} projects register the name {driver['name']!r}")
        driver["why"] = problems
        driver["health"] = WARN if problems else ""
        driver["problem"] = problems[0] if problems else ""
        if driver.get("deployed_sha"):
            driver["deployed"] = driver["deployed_sha"][:9] + (" · update available" if driver.get("update_available") else "")
        driver["strings"] = [f"{item['key']}: " + " / ".join(str(text) for text in (item.get("manufacturer"), item.get("product")) if text)
                             for item in _matches_of(driver) if item.get("manufacturer") or item.get("product")]
        kinds: dict[str, int] = {}
        for pattern in driver.get("patterns") or []:
            word = {"usb": "USB id", "can": "CAN bus", "eth": "IP device", "tty": "serial port", "net": "network interface",
                    "host": "computer", "pci": "PCI device", "cpu": "processor", "memory": "memory pool", "hwmon": "sensor chip",
                    "block": "drive"}.get(pattern.split(":", 1)[0], pattern.split(":", 1)[0])
            kinds[word] = kinds.get(word, 0) + 1
        plural = {"CAN bus": "CAN buses"}
        claims = ", ".join(f"{count} {plural.get(word, word + 's') if count > 1 else word}" for word, count in kinds.items()) or "nothing"
        now = len(driver["claims_now"])
        if problems:
            driver["answer"] = problems[0]
        elif not driver.get("patterns"):
            driver["answer"] = "registered, claims no device"  # WHY calm: a driver reached another way (a host plugin, a declared IP) is fine
        else:
            driver["answer"] = f"claims {claims} · {now} device{'s' if now != 1 else ''} plugged in now"

    ports = []
    for row in rows:
        for node in row["nodes"]:
            ports.append(_port_row(node, row, root, user, held.get(node, []), "video" if node.startswith("/dev/video") else "serial"))
    for item in sockets:
        device = by_key.get(item["name"])
        ports.append({
            "node": item["path"], "kind": "attach socket", "device": device["name"] if device else "", "device_id": device["id"] if device else "",
            "owner": "", "group": "", "mode": "", "you": "", "via": "", "holders": [], "by_id": [],
            "health": "" if item["answers"] else WARN,
            "answer": ("answers" + (f" · owns {device['name']}" if device else " · named after no device plugged in now")) if item["answers"]
            else f"{item['note']}: a stale socket, its deployment is gone",
            "problem": "" if item["answers"] else "nothing answers on it",
        })
    for port in ports:
        port["why"] = [port["problem"]] if port["problem"] else []

    problems = sum(1 for table in (drivers, rows, ports) for item in table if item["health"])
    unclaimed = sum(1 for row in rows if not row["drivers"])
    source = reg.get("source") or {}
    summary = (f"{len(drivers)} drivers · {len(rows)} devices, {unclaimed} unclaimed · {len(ports)} ports"
               + (f" · {problems} need a look" if problems else "")
               + (f" · {source['note']}" if source.get("kind") == "dev" else ""))
    return {"registry_state": reg.get("state", "read"), "source": source, "drivers": drivers, "devices": rows, "ports": ports,
            "user": {"name": user.name, "uid": user.uid, "groups": sorted(user.group(gid) for gid in user.gids),
                     "pending": sorted(user.group(gid) for gid in user.member_gids - user.gids)} if user else None,
            "summary": summary}


def _port_row(node: str, row: dict, root: Path | None, user, holders: list[str], kind: str) -> dict:
    facts = dev_access.node_facts(root, node, user) if root is not None and user is not None else None
    verdict = facts.verdict if facts and facts.exists else None
    problems = []
    if len(holders) > 1:
        problems.append(f"opened by {len(holders)} processes: {', '.join(holders)}")
    if verdict and not verdict.can_open:
        problems.append(f"you can't open it: {verdict.fix}")
    if problems:
        answer = problems[0]
    elif holders:
        answer = f"open in {holders[0]}"
    elif facts is not None and not facts.exists:
        answer = "no /dev node"
    else:
        answer = "free" + (f" · you can open it ({verdict.via})" if verdict else "")
    return {"node": node, "kind": kind, "device": row["name"], "device_id": row["id"],
            "owner": facts.owner if facts else "", "group": facts.group if facts else "", "mode": facts.mode if facts else "",
            "you": verdict.you if verdict else "", "via": verdict.via if verdict else "", "holders": holders,
            "by_id": (row.get("node_links") or {}).get(node, []),
            "health": WARN if problems else "", "answer": answer, "problem": problems[0] if problems else ""}


# ----- the datasets the page draws (data-ui {properties, rows}) --------------------------------------------------------
def _text(label: str, note: str | None = None) -> dict:
    return {"type": "text", "label": label, **({"note": note} if note else {})}


HEALTH = _text("Health", "A shape and a word for a problem; empty when there is none.")
PROPERTIES = {
    "drivers": {"health": HEALTH, "name": _text("Driver"), "answer": _text("Answer"),
                "patterns": _text("Claims (patterns)", "Its robot-driver.toml [[driver.match]] keys, robot_msgs address keys"),
                "strings": _text("USB strings", "The manufacturer / product string each USB match also checks"),
                "claims_now": _text("Plugged in now"), "part_types": _text("Part types"), "project": _text("Repo"),
                "declaration": _text("Declaration", "The robot-driver.toml this row is read from"), "schema": _text("Schema"),
                "deployed": _text("Deployed", "The commit `robot-drivers deploy` pinned (what the launcher runs); "
                                              "'update available' when origin/main is ahead"),
                "problem": _text("Problem"), "why": _text("Everything that needs a look")},
    "devices": {"health": HEALTH, "name": _text("Device"), "answer": _text("Answer"), "drivers": _text("Driver"),
                "match": _text("How it matched", "vid:pid only is a weak match: a generic id can be another device"),
                "node_claims": _text("Its nodes' claims", "A driver that claims one of its interfaces or ports, not the device"),
                "owner": _text("Owner", "Processes with its node open, and a like_keras attach socket named after it"),
                "owner_state": _text("Owner state", "owned · no owner · owner failed (robot_drivers' launcher, PEP 0006)"),
                "owner_name": _text("Owner name", "Its like_keras name: the key without the port when a serial names it"),
                "owner_pid": _text("Owner pid", "The process holding the name's lock (/proc/locks)"),
                "started_by": _text("Started by", "lk-owner@ unit, a by-hand robot-drivers owner, or a rig deployment"),
                "owner_why": _text("Why no owner", "A failed owner unit's last journal line"),
                "usb_id": _text("vid:pid"), "vendor": _text("Manufacturer"), "product": _text("Product"), "serial": _text("Serial"),
                "port": _text("Physical port"), "nodes": _text("/dev nodes"), "netdevs": _text("Kernel netdevs"),
                "by_id": _text("by-id links"), "plugged_at": _text("Plugged in at"), "kind": _text("Kind"),
                "keys": _text("Device keys", "robot_msgs address keys the patterns are matched against"), "id": _text("Id"),
                "problem": _text("Problem"), "why": _text("Everything that needs a look")},
    "ports": {"health": HEALTH, "node": _text("Port"), "answer": _text("Answer"), "device": _text("Device"),
              "kind": _text("Kind"), "holders": _text("Open by", "pid and command of every process with it open (/proc, passive)"),
              "you": _text("You may"), "via": _text("Because"), "owner": _text("Owner"), "group": _text("Group"), "mode": _text("Mode"),
              "by_id": _text("Links"), "device_id": _text("Device id"), "problem": _text("Problem"), "why": _text("Everything that needs a look")},
}
TITLES = {"drivers": "Driver registry", "devices": "Devices now", "ports": "Permissions & ports"}
TITLE_PROPERTY = {"drivers": "name", "devices": "name", "ports": "node"}


def dataset(view: dict, table: str) -> dict:
    """One table as a data-ui dataset: lists become one line of text (", "), every row has exactly the declared properties."""

    properties = PROPERTIES[table]

    def cell(value):
        if isinstance(value, list):
            return "; ".join(map(str, value)) if any(";" in str(item) or "," in str(item) for item in value) else ", ".join(map(str, value))
        return "" if value is None else value

    rows = [{name: cell(item.get(name)) for name in properties} for item in view[table]]
    return {"id": f"developer-{table}", "title": TITLES[table], "titleProperty": TITLE_PROPERTY[table], "properties": properties,
            "rows": rows, "summary": view["summary"], "registry_state": view["registry_state"], "user": view["user"],
            "source": view.get("source") or {}}
