"""The last live utility list each driver's owner reported, cached per driver + version, so a row greyed after its owner stops
still shows what that owner offered ("last seen").

``<state_dir>/utilities/<driver>/<version>.json``; ``state_dir`` is passed in (the host's ``default_state_dir()``), never imported.
``version`` = ``<pyproject [project].version>+<git sha12 of the driver repo>``, read statically from ``.git`` (HEAD, refs,
packed-refs). WHY statically: a page never waits on a subprocess, and the cache key must not need the driver's env.

Stdlib only.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import tomllib
from pathlib import Path

SCHEMA = "robotdx-utilities-cache/1"


def _safe(text: str) -> str:
    return str(text).replace(os.sep, "_").replace("\0", "_") or "_"


def cache_path(state_dir: Path, driver: str, version: str) -> Path:
    return Path(state_dir) / "utilities" / _safe(driver) / f"{_safe(version)}.json"


def _git_dir(project: Path) -> Path | None:
    dot = project / ".git"
    if dot.is_dir():
        return dot
    if dot.is_file():  # a worktree: "gitdir: <path>"
        try:
            text = dot.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        if text.startswith("gitdir:"):
            target = Path(text.split(":", 1)[1].strip())
            return target if target.is_absolute() else (project / target).resolve()
    return None


def _common_dir(git_dir: Path) -> Path:
    try:
        text = (git_dir / "commondir").read_text(encoding="utf-8").strip()
    except OSError:
        return git_dir
    target = Path(text)
    return target if target.is_absolute() else (git_dir / target).resolve()


def _read_ref(git_dir: Path, ref: str) -> str | None:
    for base in dict.fromkeys((git_dir, _common_dir(git_dir))):
        try:
            return (base / ref).read_text(encoding="utf-8").strip() or None
        except OSError:
            pass
        try:
            for line in (base / "packed-refs").read_text(encoding="utf-8").splitlines():
                if line and line[0] not in "#^":
                    sha, _, name = line.partition(" ")
                    if name.strip() == ref:
                        return sha
        except OSError:
            pass
    return None


def git_sha(project: Path) -> str | None:
    """The driver repo's HEAD commit, read from files only (no git process), or None."""

    git_dir = _git_dir(Path(project))
    if git_dir is None:
        return None
    try:
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if head.startswith("ref:"):
        sha = _read_ref(git_dir, head[4:].strip())
    else:
        sha = head
    return sha if sha and all(ch in "0123456789abcdef" for ch in sha.lower()) and len(sha) >= 12 else None


def driver_version(project: Path) -> str:
    """``"0.3.0+198c78b73639"``: pyproject's version (``0`` when it has none) plus the repo's sha12, or the version alone
    outside git."""

    project = Path(project)
    try:
        data = tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))
        version = str((data.get("project") or {}).get("version") or "0")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        version = "0"
    sha = git_sha(project)
    return f"{version}+{sha[:12]}" if sha else version


def save(state_dir: Path, driver: str, version: str, device: str, by_contract: dict, *, name: str = "",
         now: float | None = None) -> Path:
    """Write the live list (``{contract: [{name, title, summary, side_effect}]}``) atomically (tmp + rename); returns the path.
    ``seen_on`` = where it was seen: the device's key, its row's name (``name``) and when. WHY (PEP 0018 fix lane, 2026-12-11): the
    cache is per driver + version, so a never-owned adapter shows another one's list; its chip says "last seen on <name>"."""

    path = cache_path(state_dir, driver, version)
    path.parent.mkdir(parents=True, exist_ok=True)
    seen = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if now is None else now))
    data = {"schema": SCHEMA, "driver": driver, "version": version, "seen": seen, "device": device,
            "seen_on": {"device": device, "name": str(name or ""), "time": seen},
            "by_contract": {str(key): [dict(item) for item in items] for key, items in by_contract.items()}}
    handle, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=1)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def seen_on(data: dict) -> dict:
    """``{device, name, time}`` of a loaded file; an older file without ``seen_on`` gives its ``device`` / ``seen`` and a short
    name from the key (the serial: ``usb:1209:2323:DEADBEEF@1-3`` -> ``DEADBEEF``)."""

    found = data.get("seen_on") if isinstance(data.get("seen_on"), dict) else {}
    device = str(found.get("device") or data.get("device") or "")
    ids = device.split("@", 1)[0].split(":")
    serial = ids[3] if len(ids) > 3 and ids[0] == "usb" else ""
    name = str(found.get("name") or "") or serial or device
    if serial and serial not in name:
        name = f"{name} {serial}"  # WHY: two fdcanusbs are both rows named "fdcanusb"; the chip must say which (verifier 2026-12-11)
    return {"device": device, "name": name, "time": str(found.get("time") or data.get("seen") or "")}


def load(state_dir: Path, driver: str, version: str) -> dict | None:
    """The cached file for exactly this driver + version, or None (none yet, unreadable, or another schema)."""

    try:
        data = json.loads(cache_path(state_dir, driver, version).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != SCHEMA or not isinstance(data.get("by_contract"), dict):
        return None
    return data
