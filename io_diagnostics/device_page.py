"""A device's page drawn from its contract before any owner runs: the registry match that claims the device names a contract,
and the contract catalog (io_facts/contract_catalog.py) holds that contract's page.

Same shape as ``entity_state.contract_page`` (so web/detail/contract-page.js draws it unchanged) with no value yet, plus
``source: "registry"``, the owner's state, the contracts an owner finds behind the device (``children``: a scan) and the catalog
path. WHY (Zach, 2026-12-11, goal (a)): a plugged device shows its page from the contract alone; values appear when its owner runs.

Stdlib only; pure.
"""

from __future__ import annotations

SOURCE = "registry"


def match_contract(match: dict) -> str | None:
    """The match's ``contract``, else its driver's single part type (robot-driver/2's default), else None."""

    key = match.get("contract")
    if isinstance(key, str) and key:
        return key
    part_types = match.get("part_types") or []
    return part_types[0] if isinstance(part_types, list) and len(part_types) == 1 and isinstance(part_types[0], str) else None


def registry_page(match: dict, catalog: dict, *, owner_state: str) -> dict:
    """The page for the device ``match`` claims, from ``catalog`` (``contract_catalog.load``'s result)."""

    key = match_contract(match)
    entry = (catalog.get("contracts") or {}).get(key) if key else None
    page = entry.get("page") if isinstance(entry, dict) else None
    if key is None:
        problem = "the registry match declares no contract"
    elif catalog.get("state") != "read":
        problem = f"no contract catalog ({catalog.get('state')}: {catalog.get('error') or 'robot_drivers contracts.json not found'})"
    elif not isinstance(page, dict):
        problem = f"no page for contract {key!r}"
        page = None
    else:
        problem = ""
    children = [child for child in (match.get("children") or []) if isinstance(child, str)]
    return {"id": key, "page": page if isinstance(page, dict) else None, "problem": problem, "contract": key,
            "value": None, "sources": {}, "stamp": None, "received": None, "age_s": None, "stale": False,
            "source": SOURCE, "owner_state": owner_state, "children": children, "catalog": catalog.get("path")}
