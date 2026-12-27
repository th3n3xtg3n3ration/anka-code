# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Fresh copies that set themselves up: proposal, files, the run of a setup, and the copy command."""

import shutil
import subprocess

import pytest
from typer.testing import CliRunner

from anka.agent import setup_copy, trust
from anka.cli import worktree
from anka.cli.main import app
from anka.execution.isolation import CommandResult

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def git(folder, *args):
    result = subprocess.run(
        ["git", "-c", "user.email=tester", "-c", "user.name=Tester",
         "-c", "commit.gpgsign=false", *args],
        cwd=str(folder), capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr


@pytest.fixture
def project(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("XDG_DATA_HOME", str(data))
    monkeypatch.setenv("LOCALAPPDATA", str(data))
    folder = tmp_path / "project"
    folder.mkdir()
    git(folder, "init", "-q")
    (folder / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (folder / ".gitignore").write_text("*.local\n.env*\n", encoding="utf-8")
    git(folder, "add", "app.py", ".gitignore")
    git(folder, "commit", "-q", "-m", "first")
    return folder.resolve()


def test_proposal_comes_from_the_lock_files(project):
    assert setup_copy.proposal(project) == []
    (project / "package-lock.json").write_text("{}", encoding="utf-8")
    (project / "uv.lock").write_text("", encoding="utf-8")
    assert setup_copy.proposal(project) == ["npm ci", "uv sync"]


def test_a_proposal_is_shown_once_and_nothing_runs_from_it(project, monkeypatch):
    (project / "go.mod").write_text("module x\n", encoding="utf-8")
    ran = []
    monkeypatch.setattr(setup_copy, "_run", lambda *args: ran.append(args) or "")
    session = worktree.start(project, "first-copy")
    assert ran == []
    assert "go mod download" in session.notes[0]
    assert setup_copy._entry(project)["shown"] is True
    assert session.path.exists() and worktree.start(project, "next").notes == ()


def test_a_setup_from_the_project_file_runs_in_the_new_copy(project, monkeypatch):
    (project / ".anka.yaml").write_text("copy:\n  setup:\n    - echo ready\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(
        setup_copy,
        "_run",
        lambda copy, command, *rest: seen.append(command) or f"{command}: done in 0 s",
    )
    worktree.start(project, "with-setup")
    assert seen == ["echo ready"]


def test_copy_files_takes_ignored_files_and_refuses_secrets_unless_named(project):
    (project / "notes.local").write_text("local\n", encoding="utf-8")
    (project / ".env.local").write_text("TOKEN=1\n", encoding="utf-8")
    copy = project / "copy"
    copy.mkdir()
    lines = setup_copy.copy_files(project, copy, ["*.local"], exact=set())
    assert (copy / "notes.local").read_text() == "local\n"
    assert "copied 1 files" in lines[-1]
    lines = setup_copy.copy_files(project, copy, [".env.local"], exact=set())
    assert not (copy / ".env.local").exists()
    assert "secret" in lines[0]
    setup_copy.copy_files(project, copy, [".env.local"], exact={".env.local"})
    assert (copy / ".env.local").exists()


def test_copy_files_never_leaves_the_project(project):
    copy = project / "copy"
    copy.mkdir()
    lines = setup_copy.copy_files(project, copy, ["../*", "/etc/hosts"], exact=set())
    assert all("only files inside" in line for line in lines)


def test_a_changed_setup_in_the_project_file_is_asked_about_again(project):
    (project / ".anka.yaml").write_text("copy:\n  setup:\n    - npm ci\n", encoding="utf-8")
    before = trust.fingerprints(project)
    (project / ".anka.yaml").write_text("copy:\n  setup:\n    - rm -rf x\n", encoding="utf-8")
    assert trust.fingerprints(project)[".anka.yaml"] != before[".anka.yaml"]


def test_a_failing_setup_is_told_in_one_line_and_the_copy_is_kept(project, monkeypatch):
    monkeypatch.setattr(setup_copy, "commands_isolated", lambda: False)
    (project / ".anka.yaml").write_text("copy:\n  setup:\n    - npm ci\n", encoding="utf-8")
    told = []
    session = worktree.start(project, "no-sandbox", told.append)
    assert session.notes == ("npm ci: no sandbox is available, so it did not run",)
    assert told == ["Preparing the copy: npm ci"]


def test_a_command_that_fails_writes_its_output_aside(project, monkeypatch, tmp_path):
    monkeypatch.setattr(setup_copy, "commands_isolated", lambda: True)
    monkeypatch.setattr(setup_copy, "net_unavailable_reason", lambda: None)
    monkeypatch.setattr(setup_copy, "NetProxy", _FakeProxy)
    monkeypatch.setattr(
        setup_copy,
        "run_isolated",
        lambda *a, **k: CommandResult(returncode=3, output="boom\n", duration_seconds=0.1),
    )
    # Hosts come from the user's own file only; a project cannot open the network for a copy.
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(cfg))
    (cfg / "anka.yaml").write_text("sandbox:\n  allowed_hosts: [example.test]\n", encoding="utf-8")
    (project / ".anka.yaml").write_text("copy:\n  setup:\n    - make\n", encoding="utf-8")
    log = tmp_path / "log.txt"
    line = setup_copy._run(project, "make", setup_copy.ConfigManager(project).load_config(), log)
    assert line == f"make: failed with code 3; output in {log}"
    assert log.read_text() == "boom\n"


def test_without_allowed_hosts_a_setup_runs_with_no_network(project, monkeypatch, tmp_path):
    monkeypatch.setattr(setup_copy, "commands_isolated", lambda: True)
    given = []

    def run(*_args, **options):
        given.append(options["proxy_port"])
        return CommandResult(returncode=len(given) - 1, output="", duration_seconds=0.1)

    monkeypatch.setattr(setup_copy, "run_isolated", run)
    config = setup_copy.ConfigManager(project).load_config()
    log = tmp_path / "log.txt"
    assert "make: done" in setup_copy._run(project, "make", config, log)
    said = setup_copy._run(project, "npm ci", config, log)
    assert "failed with code 1" in said and "without network" in said
    assert given == [None, None]


def test_a_file_that_git_would_take_for_a_change_is_not_copied(project):
    (project / "draft.txt").write_text("mine\n", encoding="utf-8")
    copy = project / "copy"
    copy.mkdir()
    assert setup_copy.copy_files(project, copy, ["draft.txt"], exact=set()) == []
    assert not (copy / "draft.txt").exists()


def test_copy_setup_command_keeps_what_the_user_says(project, monkeypatch):
    monkeypatch.chdir(project)
    result = CliRunner().invoke(app, ["copy", "setup", "--set", "npm ci"])
    assert result.exit_code == 0, result.output
    assert setup_copy.settings(project)[0] == ["npm ci"]
    shown = CliRunner().invoke(app, ["copy", "setup"])
    assert "npm ci" in shown.output


class _FakeProxy:
    def __init__(self, hosts):
        self.port = 1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def environment(self):
        return {}


def test_copy_setup_try_runs_the_setup_and_keeps_the_copy(project, monkeypatch):
    monkeypatch.chdir(project)
    (project / ".anka.yaml").write_text("copy:\n  setup:\n    - echo ready\n", encoding="utf-8")
    monkeypatch.setattr(setup_copy, "_run", lambda copy, command, *rest: f"{command}: done in 0 s")
    result = CliRunner().invoke(app, ["copy", "setup", "--try"])
    assert result.exit_code == 0, result.output
    assert "echo ready: done in 0 s" in result.output
    assert "The copy stays here" in result.output
    assert any(folder.is_dir() for folder in worktree._home(project).iterdir())


def test_copy_files_does_not_follow_a_link_out_of_the_project(project, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data.local").write_text("elsewhere\n", encoding="utf-8")
    try:
        (project / "linked").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("no symbolic links here")
    copy = project / "copy"
    copy.mkdir()
    setup_copy.copy_files(project, copy, ["linked/*.local"], exact=set())
    assert not (copy / "linked").exists()


def test_copy_setup_from_a_subfolder_keeps_the_setup_of_the_project(project, monkeypatch):
    folder = project / "sub"
    folder.mkdir()
    monkeypatch.chdir(folder)
    result = CliRunner().invoke(app, ["copy", "setup", "--set", "npm ci"])
    assert result.exit_code == 0, result.output
    assert setup_copy.settings(project)[0] == ["npm ci"]
