"""Lane E: the last-seen live utility list, cached per driver + version so a row greyed after its owner stops still shows it."""

from __future__ import annotations

import json
import subprocess

from io_diagnostics import utility_cache

BY_CONTRACT = {"can_bus": [{"name": "check_comms", "title": "Check", "summary": "scan", "side_effect": "query"}],
               "servo": [{"name": "check_comms", "title": "Check", "summary": "one", "side_effect": "query"},
                         {"name": "reset", "title": "Reset", "summary": "restart", "side_effect": "interrupts"}]}


def test_cache_roundtrip_keyed_driver_version_contract(tmp_path):
    state = tmp_path / "state"
    path = utility_cache.save(state, "driver_moteus", "0.3.0+198c78b73639", "usb:1209:2323:272813EF", BY_CONTRACT)
    assert path == state / "utilities" / "driver_moteus" / "0.3.0+198c78b73639.json"
    data = json.loads(path.read_text())
    assert data["schema"] == "robotdx-utilities-cache/1"
    assert data["driver"] == "driver_moteus" and data["version"] == "0.3.0+198c78b73639"
    assert data["device"] == "usb:1209:2323:272813EF" and data["seen"].endswith("Z")
    assert data["by_contract"] == BY_CONTRACT
    assert not list(path.parent.glob("*.tmp*")), "written atomically (tmp + rename), no tmp left"

    loaded = utility_cache.load(state, "driver_moteus", "0.3.0+198c78b73639")
    assert loaded == data
    assert loaded["by_contract"]["servo"][1]["name"] == "reset"
    assert utility_cache.load(state, "driver_moteus", "0.3.1+aaaaaaaaaaaa") is None, "another version is another cache"
    assert utility_cache.load(state, "driver_obsbot", "0.3.0+198c78b73639") is None

    path.write_text("{broken", encoding="utf-8")
    assert utility_cache.load(state, "driver_moteus", "0.3.0+198c78b73639") is None


def _git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL).stdout.strip()


def test_driver_version_reads_git_statically(tmp_path, monkeypatch):
    project = tmp_path / "driver_moteus"
    project.mkdir()
    (project / "pyproject.toml").write_text('[project]\nname = "driver-moteus"\nversion = "0.3.0"\n', encoding="utf-8")
    assert utility_cache.driver_version(project) == "0.3.0", "no git: the version alone"

    _git(tmp_path, "init", "-q", "-b", "main", str(project))
    _git(project, "add", "pyproject.toml")
    _git(project, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "one")
    sha = _git(project, "rev-parse", "HEAD")

    # WHY statically: no git process may run (a page never waits on a subprocess)
    def no_process(*args, **kwargs):
        raise AssertionError("driver_version ran a process")
    monkeypatch.setattr(subprocess, "run", no_process)
    monkeypatch.setattr(subprocess, "Popen", no_process)
    assert utility_cache.driver_version(project) == f"0.3.0+{sha[:12]}"
    monkeypatch.undo()

    _git(project, "pack-refs", "--all")
    assert not (project / ".git" / "refs" / "heads" / "main").exists()
    assert utility_cache.driver_version(project) == f"0.3.0+{sha[:12]}", "packed-refs are read too"

    _git(project, "checkout", "-q", "--detach")
    assert utility_cache.driver_version(project) == f"0.3.0+{sha[:12]}", "a detached HEAD holds the sha itself"

    _git(project, "checkout", "-q", "main")
    worktree = tmp_path / "wt"
    _git(project, "worktree", "add", "-q", "-b", "side", str(worktree))
    _git(worktree, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "two")
    side = _git(worktree, "rev-parse", "HEAD")
    assert utility_cache.driver_version(worktree) == f"0.3.0+{side[:12]}", "a worktree's .git file is followed"

    (project / "pyproject.toml").write_text('[project]\nname = "x"\n', encoding="utf-8")
    assert utility_cache.driver_version(project).startswith("0+"), "no version: 0, never a crash"
