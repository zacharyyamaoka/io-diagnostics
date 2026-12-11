"""tools/export_description.py --hardware: a deployment's hardware folder pinned at one commit (lane fivebar-wire, 2026-12-10), and
the shipped moteus plugin naming that export, never a checkout or a .claude/worktrees/ path."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import export_description  # noqa: E402


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_a_hardware_folder_exports_at_one_commit_under_its_own_name(tmp_path, capsys):
    repo = tmp_path / "repo"
    folder = repo / "src/core/bam_robot_descriptions/hardware/arm"
    (folder / "j1").mkdir(parents=True)
    (folder / "hardware.py").write_text("HARDWARE = 1\n")
    (folder / "j1" / "hardware.py").write_text("HARDWARE = 2\n")
    (repo / "src/core/bam_robot_descriptions/hardware/other").mkdir()
    (repo / "src/core/bam_robot_descriptions/hardware/other/hardware.py").write_text("x = 0\n")
    git(repo.parent, "init", "-q", str(repo))
    git(repo, "add", ".")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "one")
    sha = git(repo, "rev-parse", "--short", "HEAD")
    (folder / "hardware.py").write_text("HARDWARE = 'later'\n")  # the working tree moves on; the export does not

    argv = ["--hardware", "arm", "--sha", sha, "--repo", str(repo), "--destination", str(tmp_path / "out")]
    assert export_description.main(argv) == 0
    printed = Path(capsys.readouterr().out.strip())
    assert printed == tmp_path / "out" / f"arm@{sha}" / "arm" and printed.name == "arm"
    assert (printed / "hardware.py").read_text() == "HARDWARE = 1\n" and (printed / "j1" / "hardware.py").is_file()
    assert not (tmp_path / "out" / f"arm@{sha}" / "other").exists()
    stamp = json.loads((printed.parent / "EXPORTED.json").read_text())
    assert stamp["sha"] == git(repo, "rev-parse", "HEAD") and stamp["refresh"].endswith(f"--hardware arm --sha {sha}")
    assert not (printed / "EXPORTED.json").exists()  # beside the folder, never inside it (its lock hashes the folder)
    assert export_description.main(argv) == 0  # idempotent: the same commit is kept


def test_the_shipped_moteus_declaration_no_longer_passes_hardware_folders():
    """Retired 2026-12-11 (PEP 0012; Zach: "from now on robotdx should only communicate to component via like keras component"): the
    shipped moteus declaration is a component declaration, and the driver_moteus.diagnostics flags this pinned (hardware folders, the per-joint parts map) went with
    its subprocess. The export tool stays (tests below); the flags come back as component part args or an attach target."""

    declared = tomllib.loads((ROOT / "plugins.d" / "moteus_servo.toml").read_text())
    assert declared["kind"] == "component"
    assert not {"--hardware-folder", "--description-parts", "--description-path", "--conveyor"} & set(declared["command"])


def test_both_exports_read_bam_dev_pkgs_where_the_package_history_lives():
    """bam_ws is the thin workspace repo since 2026-12-10: the description's pins resolve only in bam_dev_pkgs."""

    assert export_description.REPO == Path("/home/bam/bam_ws/src/dev/bam_dev_pkgs")
