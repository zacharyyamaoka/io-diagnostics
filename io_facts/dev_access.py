"""Who may open a /dev node: its owner, group and mode against the user's groups, plus the kernel's own answer. Passive.

``os.stat`` and ``os.access`` read the inode; neither opens the device. ``os.access`` is what makes the answer true on a
real machine: udev's ``uaccess`` tag gives the logged-in user an ACL on cameras (``crw-rw----+ root video``), which the
mode bits alone would call "no". The mode bits still say WHY (owner / group / others) and what would fix a "no".

Two group sets, because they differ after ``usermod -aG dialout bam``: the groups this process runs with (``os.getgroups``,
fixed at login) and the groups ``/etc/group`` lists the user in. In the second and not the first: "log out and back in".

A fake root (io_facts.skeleton.fake_root) cannot carry a root:dialout owner or another user, so it carries them as
``run/io-facts-fake/{stat,user}.json``; they are read only under a root other than ``/``.
"""

from __future__ import annotations

import json
import os
import stat as stat_module
from dataclasses import dataclass, field
from pathlib import Path

FAKE = Path("run/io-facts-fake")


@dataclass(frozen=True)
class User:
    uid: int
    name: str
    gid: int
    gids: frozenset  # the groups this process runs with
    member_gids: frozenset  # the groups /etc/group (and the primary group) lists the user in
    group_names: dict = field(default_factory=dict, compare=False)

    def group(self, gid: int) -> str:
        return self.group_names.get(gid, str(gid))


@dataclass(frozen=True)
class Verdict:
    can_read: bool
    can_write: bool
    via: str  # "root" | "owner" | "group <name>" | "others" | "ACL"
    fix: str | None = None

    @property
    def can_open(self) -> bool:
        return self.can_read and self.can_write

    @property
    def you(self) -> str:
        return "read + write" if self.can_open else "read only" if self.can_read else "write only" if self.can_write else "no"


@dataclass(frozen=True)
class NodeFacts:
    path: str
    exists: bool
    owner: str = ""
    group: str = ""
    mode: str = ""
    verdict: Verdict | None = None


def _table(root: Path, name: str) -> list[list[str]]:
    try:
        return [line.split(":") for line in (Path(root) / "etc" / name).read_text().splitlines() if line and not line.startswith("#")]
    except OSError:
        return []


def _fake(root: Path, name: str) -> dict | None:
    if Path(root) == Path("/"):
        return None
    try:
        return json.loads((Path(root) / FAKE / f"{name}.json").read_text())
    except (OSError, ValueError):
        return None


def user_facts(root: Path = Path("/")) -> User:
    """This process's user under ``root``: its name, its groups now, and the groups /etc/group lists it in."""

    fake = _fake(root, "user")
    uid = fake["uid"] if fake else os.getuid()
    gid = fake.get("gid", uid) if fake else os.getgid()
    gids = frozenset(fake["gids"]) if fake else frozenset({os.getgid(), *os.getgroups()})
    users = {int(row[2]): row[0] for row in _table(root, "passwd") if len(row) > 3 and row[2].isdigit()}
    groups = _table(root, "group")
    names = {int(row[2]): row[0] for row in groups if len(row) > 2 and row[2].isdigit()}
    name = users.get(uid, str(uid))
    members = {int(row[2]) for row in groups if len(row) > 3 and row[2].isdigit() and name in row[3].split(",")}
    return User(uid=uid, name=name, gid=gid, gids=gids, member_gids=frozenset({gid, *members}), group_names=names)


def access(mode: int, uid: int, gid: int, user: User) -> Verdict:
    """What the mode bits allow ``user`` (read and write: a device is opened read-write), and the fix for a "no"."""

    if user.uid == 0:
        return Verdict(True, True, "root")
    if uid == user.uid:
        bits, via = (mode >> 6) & 7, "owner"
    elif gid in user.gids:
        bits, via = (mode >> 3) & 7, f"group {user.group(gid)}"
    else:
        bits, via = mode & 7, "others"
    can_read, can_write = bool(bits & 4), bool(bits & 2)
    fix = None
    if not (can_read and can_write):
        group_bits = (mode >> 3) & 7
        if via.startswith("group") or group_bits & 6 != 6:
            fix = "read only for everyone you are" if can_read else "nobody but its owner may open it"
            if via.startswith("group"):
                fix = "read only for its group" if can_read else "its group may not open it"
        elif gid in user.member_gids:
            fix = f"you were added to {user.group(gid)} since you logged in: log out and back in"
        else:
            fix = f"add {user.name} to {user.group(gid)}: sudo usermod -aG {user.group(gid)} {user.name}, then log in again"
    return Verdict(can_read, can_write, via, fix)


def node_facts(root: Path, dev: str, user: User, *, kernel_access=os.access) -> NodeFacts:
    """Owner, group, mode and who may open ``dev`` (a ``/dev/...`` path) under ``root``. Never opens it."""

    root = Path(root)
    fake = (_fake(root, "stat") or {}).get(dev)
    if fake:
        mode, uid, gid = int(str(fake["mode"]), 0), int(fake["uid"]), int(fake["gid"])
    else:
        try:
            found = os.stat(root / dev.lstrip("/"))
        except OSError:
            return NodeFacts(dev, False)
        mode, uid, gid = found.st_mode, found.st_uid, found.st_gid
    users = {int(row[2]): row[0] for row in _table(root, "passwd") if len(row) > 3 and row[2].isdigit()}
    verdict = access(mode, uid, gid, user)
    if root == Path("/") and not verdict.can_open and kernel_access(dev, os.R_OK | os.W_OK):
        # WHY the kernel's answer wins: an ACL (udev uaccess) lets the seat's user in where the mode bits say no
        verdict = Verdict(True, True, "ACL (udev uaccess)")
    return NodeFacts(dev, True, users.get(uid, str(uid)), user.group(gid), stat_module.filemode(mode), verdict)
