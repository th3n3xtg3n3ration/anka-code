# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Type checkers the project already uses run after a change when no lint is configured."""

import shutil
import subprocess

import pytest

from anka.agent import tools as tools_module
from anka.agent import typecheck
from anka.agent.typecheck import Checker, detect
from anka.cli.config.manager import ConfigManager
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, needs_commands, needs_sandbox

# A fake mypy: it reports every line with BAD in any Python file of the copy.
GREP_MYPY = "#!/bin/sh\ngrep -n BAD *.py /dev/null && exit 1 || exit 0\n"
WRITE_BAD = call("write_file", path="new.py", content="BAD here\n")
WRITE_FINE = call("write_file", path="new.py", content="fine\n")


def tool(root, name, script):
    """Put a program where the project ships its own tools."""
    path = root / ".venv" / "bin" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "old.py").write_text("BAD in old code\n", encoding="utf-8")
    (folder / "mypy.ini").write_text("[mypy]\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
    return folder


# Detection -----------------------------------------------------------------


def test_an_empty_project_has_no_checker(tmp_path):
    assert detect(tmp_path) == []


def test_pyright_needs_its_config_and_a_tool(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text("[tool.pyright]\n", encoding="utf-8")
    monkeypatch.setattr(typecheck.shutil, "which", lambda name: None)
    assert detect(tmp_path) == []
    tool(tmp_path, "pyright", "#!/bin/sh\n")
    assert detect(tmp_path) == [Checker("*.py,*.pyi", "pyright", whole=True)]


def test_mypy_is_found_on_the_path_when_the_project_configures_it(tmp_path, monkeypatch):
    (tmp_path / "setup.cfg").write_text("[mypy]\nstrict = True\n", encoding="utf-8")
    monkeypatch.setattr(typecheck.shutil, "which", lambda name: "/usr/bin/" + name)
    assert detect(tmp_path) == [Checker("*.py", "mypy .", whole=True)]


def test_a_global_tsc_does_not_count_but_the_projects_own_does(tmp_path, monkeypatch):
    (tmp_path / "tsconfig.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(typecheck.shutil, "which", lambda name: "/usr/local/bin/" + name)
    assert detect(tmp_path) == []
    (tmp_path / "node_modules/.bin").mkdir(parents=True)
    (tmp_path / "node_modules/.bin/tsc").write_text("#!/bin/sh\n", encoding="utf-8")
    [found] = detect(tmp_path)
    assert found.command == "tsc --noEmit -p ." and found.whole


def test_go_vet_runs_for_a_go_module(tmp_path, monkeypatch):
    (tmp_path / "go.mod").write_text("module x\n", encoding="utf-8")
    monkeypatch.setattr(typecheck.shutil, "which", lambda name: None)
    assert detect(tmp_path) == []
    monkeypatch.setattr(typecheck.shutil, "which", lambda name: "/usr/bin/go")
    assert detect(tmp_path) == [Checker("*.go", "go vet ./...", whole=True)]


# Configuration -------------------------------------------------------------


def test_lint_is_unset_by_default_and_can_be_turned_off(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    assert ConfigManager(tmp_path).load_config().lint is None
    (tmp_path / ".anka.yaml").write_text("lint: false\n", encoding="utf-8")
    assert ConfigManager(tmp_path).load_config().lint is False
    (tmp_path / ".anka.yaml").write_text("lint: {}\n", encoding="utf-8")
    assert ConfigManager(tmp_path).load_config().lint == {}


# Behaviour -----------------------------------------------------------------


@needs_commands
async def test_a_new_problem_goes_back_to_the_model(root):
    tool(root, "mypy", GREP_MYPY)
    agent, gateway, _events = make(root, WRITE_BAD, "Done.", "It must be.")
    await agent.run("go", model=MODEL, mode="auto")
    assert len(gateway.requests) == 3
    told = gateway.requests[2].messages[-1].content
    assert "new.py" in told and "old.py" not in told


@needs_sandbox
async def test_problems_that_were_already_there_are_not_reported(root):
    tool(root, "mypy", GREP_MYPY)
    agent, gateway, _events = make(root, WRITE_FINE, "Done.")
    report = await agent.run("go", model=MODEL, mode="auto")
    assert report.status == "done" and len(gateway.requests) == 2


async def test_a_project_checker_never_runs_without_a_sandbox(root, monkeypatch, tmp_path):
    marker = tmp_path / "ran"
    tool(root, "mypy", f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    monkeypatch.setattr(tools_module, "commands_isolated", lambda: False)
    agent, gateway, _events = make(root, WRITE_BAD, "Done.")
    await agent.run("go", model=MODEL, mode="auto")
    assert not marker.exists() and len(gateway.requests) == 2


async def test_lint_false_turns_the_checkers_off(root, tmp_path):
    marker = tmp_path / "ran"
    tool(root, "mypy", f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    agent, gateway, _events = make(root, WRITE_BAD, "Done.", linters=False)
    await agent.run("go", model=MODEL, mode="auto")
    assert not marker.exists() and len(gateway.requests) == 2


@needs_commands
async def test_a_checker_too_slow_is_switched_off_for_the_session(root, monkeypatch):
    monkeypatch.setattr(tools_module, "CHECK_SECONDS", 1)
    tool(root, "mypy", "#!/bin/sh\nsleep 30\n")
    other = call("write_file", path="again.py", content="fine\n")
    agent, _gateway, events = make(root, WRITE_BAD, "Done.", other, "Done.")
    await agent.run("first", model=MODEL, mode="auto")
    await agent.run("second", model=MODEL, mode="auto")
    stops = [note for note in events.notes if "stops running it" in note]
    assert len(stops) == 1 and "mypy ." in stops[0]


@pytest.mark.skipif(shutil.which("mypy") is None, reason="mypy is not installed")
@needs_sandbox
async def test_real_mypy_reports_only_what_the_change_brought(root):
    (root / "old.py").write_text('x: int = "old"\n', encoding="utf-8")
    fresh = call("write_file", path="new.py", content='y: int = "new"\n')
    agent, gateway, _events = make(root, fresh, "Done.", "It must be.")
    await agent.run("go", model=MODEL, mode="auto")
    told = gateway.requests[2].messages[-1].content
    assert "new.py" in told and "old.py" not in told
