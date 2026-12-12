"""The merge rule for one device row's utilities: a pure function over every source that offers one.

Sources, by precedence (a name is offered once, by the first source that has it):
    plugin > ownerless > owner family (live > cached > standard) > host

- ``plugin``: the entity's own registered actions (a driver plugin).
- ``ownerless``: the registry's ``[[driver.utility]]`` with ``needs_owner = false`` for this row's contract, run from the driver's
  own env without an owner (``exclusive``: only while NO owner holds the device: vendor tool, flash).
- owner family: what the device's owner offers. ``live`` is its DESCRIBE list now, ``cached`` the last one seen
  (io_diagnostics/utility_cache.py), ``standard`` the contract's from the catalog. When a live (else cached) list is known it is the
  list: standard names missing from it are dropped (moteus real drops ``identify``, part.py:879); its blank fields fall back to the
  less specific lists'.
- ``host``: the host's own utilities (``reset_port``, ``reset``, ``start_owner``).

Each item is today's ``actions_json`` item (host.py) plus ``source``, ``owner_state`` (``up|down|none``) and ``starts_owner``.
``state`` stays in today's vocabulary (``ready``, ``blocked``, ``nothing_to_do``, ``waiting``), so the page's RUNNABLE set is unchanged.

WHY an owner-down utility stays ``ready`` (Zach, 2026-12-11, goal (c)): pressing it with no owner runs the launcher, then the utility;
the page greys it and adds "Start owner". Only a confirmed run starts an owner, never a dry run (build contract v1 §5).
WHY owner ``reset`` hides host ``reset`` on a contract row (§5): the owner's is the device's own; the host ladder stays on
``reset_port``. Undo: move ``"host"`` ahead of the owner family in PRECEDENCE.

Stdlib only; pure.
"""

from __future__ import annotations

from collections.abc import Iterable

PRECEDENCE = ("plugin", "ownerless", "owner", "host")
OWNER_FAMILY = ("live", "cached", "standard")
START_OWNER = "start_owner"
HOST_OWNER = "io_diagnostics"
NO_LAUNCHER_REASON = "blocked: no owner answers and no launcher yet (robot_drivers PEP 0006)"
EXCLUSIVE_REASON = "blocked: needs the device free: stop its running deployment first (lk stop {name})"  # WHY: lk owns lifecycle (A79); no "owner" in what a person reads (PEP 0019 amendment)
OWNER_RUNNING_REASON = "the owner is running"
UTILITY_FIELDS = ("name", "title", "summary", "side_effect", "description", "danger", "scope", "kind", "confirm",
                  "needs_owner", "exclusive", "contract", "module", "owner")


def _as_dict(item) -> dict:
    if isinstance(item, dict):
        return dict(item)
    return {field: getattr(item, field) for field in (*UTILITY_FIELDS, "preconditions") if hasattr(item, field)}


def _blank(value) -> bool:
    return value is None or value == "" or value == [] or value == ()


def _overlay(*items: dict | None) -> dict:
    """Fields of later (more specific) items win; a blank field never hides a known one."""

    out: dict = {}
    for item in items:
        for key, value in (item or {}).items():
            if not _blank(value) or key not in out:
                out[key] = value
    return out


def _preconditions(preconditions) -> list[dict]:
    """Evaluated precondition dicts as they are; an Action's ``((check, text), ...)`` as dicts nobody evaluated yet (checked when it
    runs). WHY kept, not dropped (verifier finding, 2026-12-11): a precondition the page never shows is one the person never reads."""

    out = []
    for entry in preconditions or ():
        if isinstance(entry, dict):
            out.append(dict(entry))
        elif isinstance(entry, (tuple, list)) and len(entry) == 2:
            out.append({"check": str(entry[0]), "text": str(entry[1]), "state": "unknown", "detail": "checked when it runs",
                        "resolves": "at_run"})
    return out


def ownerless_for(driver: dict, contract_key: str | None) -> list[dict]:
    """The registry row ``driver``'s owner-free utilities (``needs_owner = false``) offered on a row of contract ``contract_key``.

    A utility naming a contract is offered on that contract's rows. One naming NONE applies to every contract the driver's matches
    claim and the ``children`` behind them, never to another driver's device or an unrelated contract. WHY explicit (verifier
    finding, 2026-12-11): ``merge`` alone would offer a contract-less utility on any row it is handed."""

    if not contract_key:
        return []
    claimed = set()
    for match in driver.get("matches") or ():
        claimed.update(key for key in [match.get("contract"), *(match.get("children") or [])] if isinstance(key, str) and key)
    out = []
    for item in driver.get("utilities") or ():
        if not isinstance(item, dict) or item.get("needs_owner", True) is not False:
            continue
        wanted = item.get("contract")
        if wanted == contract_key or (wanted is None and contract_key in claimed):
            out.append(dict(item))
    return out


def _item(raw: dict, *, source: str, owner_state: str) -> dict:
    """``actions_json``'s item from a Utility-shaped (``summary``, ``side_effect``) or Action-shaped dict."""

    danger = raw.get("danger") or raw.get("side_effect") or "query"  # WHY identity: query / interrupts / changes / moves
    title = raw.get("title") or raw["name"]
    description = raw.get("description") or raw.get("summary") or ""
    preconditions = raw.get("preconditions") or []
    item = {"name": raw["name"], "title": title, "description": description, "danger": danger,
            "scope": raw.get("scope") or "device", "kind": raw.get("kind") or ("touches" if danger == "query" else "changes"),
            "confirm": raw.get("confirm") or f"{title}: {description}" if description else (raw.get("confirm") or title),
            "preconditions": _preconditions(preconditions),
            "state": raw.get("state") or "ready", "reason": raw.get("reason") or "", "executable": bool(raw.get("executable", False)),
            "owner": raw.get("owner") or (HOST_OWNER if source == "host" else ""),
            "second_confirm": raw.get("second_confirm") or "", "confirmations": list(raw.get("confirmations") or []),
            "last_run": raw.get("last_run"), "source": source, "owner_state": owner_state, "starts_owner": False}
    if raw.get("fix"):
        item["fix"] = raw["fix"]
    for key in ("exclusive", "contract", "module"):
        if key in raw:
            item[key] = raw[key]
    return item


def _owner_family(standard, live, cached) -> list[tuple[str, dict]]:
    by_list = {name: {item["name"]: item for item in map(_as_dict, items or ()) if isinstance(item.get("name"), str)}
               for name, items in (("live", live), ("cached", cached), ("standard", standard))}
    chosen = "live" if live is not None else "cached" if cached is not None else "standard"
    out = []
    for name in by_list[chosen]:
        source = next(list_name for list_name in OWNER_FAMILY if name in by_list[list_name])
        out.append((source, _overlay(by_list["standard"].get(name), by_list["cached"].get(name), by_list["live"].get(name))))
    return out


def _owner_down(item: dict, *, launcher_ok: bool, owner_hint: str) -> None:
    if launcher_ok:
        item.update(state="ready", reason="", starts_owner=True)
    else:
        item.update(state="blocked", reason=NO_LAUNCHER_REASON, starts_owner=False)
        if owner_hint:
            item["fix"] = owner_hint


def merge(*, contract_key: str | None, standard: Iterable | None, live: Iterable | None, cached: Iterable | None,
          ownerless: Iterable | None, plugin: Iterable | None, host: Iterable | None, owner_state: str, launcher_ok: bool,
          owner_hint: str = "", device_name: str = "") -> list[dict]:
    """One row's utilities, deduped by name in PRECEDENCE order, each with its state for ``owner_state`` (``up|down|none``)."""

    owner_up = owner_state == "up"
    seen: set[str] = set()
    out: list[dict] = []

    def add(source: str, raw: dict) -> dict | None:
        if not isinstance(raw.get("name"), str) or raw["name"] in seen:
            return None
        seen.add(raw["name"])
        item = _item(raw, source=source, owner_state=owner_state)
        out.append(item)
        return item

    for raw in map(_as_dict, plugin or ()):
        add("plugin", raw)  # normal evaluation: the plugin's own state

    for raw in map(_as_dict, ownerless or ()):
        if raw.get("needs_owner") is True or (raw.get("contract") and raw["contract"] != contract_key):
            continue  # WHY: only owner-free utilities that target this row's contract
        item = add("ownerless", raw)
        if item is None:
            continue
        if raw.get("exclusive") and owner_up:
            item.update(state="blocked", reason=EXCLUSIVE_REASON.format(name=device_name or "<device>"))
        else:
            item.update(state="ready", reason="")

    for source, raw in _owner_family(standard, live, cached):
        item = add(source, raw)
        if item is not None and not owner_up:
            _owner_down(item, launcher_ok=launcher_ok, owner_hint=owner_hint)

    for raw in map(_as_dict, host or ()):
        item = add("host", raw)
        if item is None or item["name"] != START_OWNER:
            continue
        if owner_up:
            item.update(state="nothing_to_do", reason=OWNER_RUNNING_REASON)
        elif launcher_ok:
            item.update(state="ready", reason="")
        else:
            item.update(state="blocked", reason=NO_LAUNCHER_REASON)
            if owner_hint:
                item["fix"] = owner_hint
    return out
