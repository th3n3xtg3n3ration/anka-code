# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Files named by private_files are never read, searched, listed, attached or printed by git."""

import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from anka.agent.tools import GIT_CONTENT
from anka.cli.config.manager import ConfigError, ConfigManager
from anka.conversation.tools import WorkspaceTools, secret_files
from anka.execution.isolation import commands_isolated, run_isolated
from anka.private_files import is_private, pathspecs, patterns_for
from anka.review_pr import _diff


@pytest.fixture
def home(tmp_path, monkeypatch):
    config = tmp_path / "home"
    config.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(config))
    return config


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    (root / "secrets").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "src/app.py").write_text("needle in code\n", encoding="utf-8")
    (root / "src/customer.csv").write_text("needle customer\n", encoding="utf-8")
    (root / "secrets/token.txt").write_text("needle folder\n", encoding="utf-8")
    (root / "notes.local").write_text("needle notes\n", encoding="utf-8")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run([*git, "add", "."], cwd=root, check=True)
    subprocess.run([*git, "commit", "-qm", "first"], cwd=root, check=True)
    (root / "notes.local").write_text("needle changed\n", encoding="utf-8")
    return root


def allow_project(monkeypatch):
    from anka.agent import trust

    monkeypatch.setattr(trust, "allowed", lambda root: True)


def test_globs_match_names_folders_and_paths():
    assert is_private("src/customer.csv", ["*.csv"])
    assert is_private("deep/er/notes.local", ["notes.local"])
    assert is_private("secrets/token.txt", ["secrets"])
    assert is_private("secrets/a/b.txt", ["secrets/*"])
    assert is_private("SECRETS/token.txt", ["secrets"])
    assert not is_private("src/app.py", ["*.csv", "secrets"])
    assert not is_private("src/customer.csv", ["../*", "/"])  # Escapes and empties never match.
    assert not is_private("src/app.py", None)


def test_git_pathspecs_leave_matching_files_out():
    assert ":(exclude,icase,glob)**/*.csv" in pathspecs(["*.csv"])
    assert ":(exclude,icase,glob)secrets/*/**" in pathspecs(["secrets/*"])


def test_the_users_list_applies_and_a_project_only_adds(project, home, monkeypatch):
    (home / "anka.yaml").write_text("private_files:\n  - '*.csv'\n", encoding="utf-8")
    (project / ".anka.yaml").write_text("private_files:\n  - notes.local\n", encoding="utf-8")
    allow_project(monkeypatch)
    assert ConfigManager(project).load_config().private_files == ["*.csv", "notes.local"]
    # A project with an empty list cannot take the user's entries away.
    (project / ".anka.yaml").write_text("private_files: []\n", encoding="utf-8")
    assert ConfigManager(project).load_config().private_files == ["*.csv"]


def test_an_untrusted_project_adds_nothing(project, home, monkeypatch):
    (project / ".anka.yaml").write_text("private_files:\n  - notes.local\n", encoding="utf-8")
    monkeypatch.setattr("anka.agent.trust.allowed", lambda root: False)
    assert ConfigManager(project).load_config().private_files == []


def test_a_project_list_that_is_not_a_list_is_refused(project, home, monkeypatch):
    (project / ".anka.yaml").write_text("private_files: notes.local\n", encoding="utf-8")
    allow_project(monkeypatch)
    with pytest.raises(ConfigError):
        ConfigManager(project).load_config()


async def test_reading_listing_and_searching_skip_private_files(project, home, monkeypatch):
    (home / "anka.yaml").write_text("private_files:\n  - '*.csv'\n  - secrets\n", encoding="utf-8")
    allow_project(monkeypatch)
    (project / ".anka.yaml").write_text("private_files:\n  - notes.local\n", encoding="utf-8")
    tools = WorkspaceTools(project)
    for path in ("src/customer.csv", "secrets/token.txt", "notes.local"):
        answer = await tools.run("read_file", {"path": path})
        assert answer.startswith("Error:") and "needle" not in answer, path
    listed = await tools.run("list_files", {})
    assert "customer" not in listed and "token" not in listed and "notes.local" not in listed
    assert "src/app.py" in listed
    found = await tools.run("search", {"text": "needle"})
    assert "app.py" in found
    assert "customer" not in found and "folder" not in found and "notes" not in found


async def test_git_diff_leaves_private_files_out(project, home, monkeypatch):
    (home / "anka.yaml").write_text("private_files:\n  - notes.local\n", encoding="utf-8")
    tools = WorkspaceTools(project)
    diff = await tools.run("git_diff", {})
    assert "notes" not in diff and "needle changed" not in diff
    refused = await tools.run("git_diff", {"path": "notes.local"})
    assert "not a readable project file" in refused


def test_the_sandbox_hides_private_files_and_folders(project, home):
    (home / "anka.yaml").write_text("private_files:\n  - '*.csv'\n  - secrets\n", encoding="utf-8")
    hidden = {path.relative_to(project).as_posix() for path in secret_files(project)}
    folder = "secrets/token.txt" if os.name == "nt" else "secrets"  # Windows hides files.
    assert {"src/customer.csv", folder} <= hidden
    assert "src/app.py" not in hidden


def test_git_commands_that_print_content_are_recognised():
    for command in (
        "git show HEAD:notes.local",
        "git -C sub cat-file -p HEAD:x",
        "git log -p",
        "git diff --stat",
        "git grep needle",
    ):
        assert GIT_CONTENT.search(command), command
    for command in (
        *("git status", "git log --oneline", "ls -la", "echo show"),
        *("git commit -m 'show the diff'", "git add src/show", "git checkout stash-page"),
    ):
        assert not GIT_CONTENT.search(command), command


@pytest.mark.parametrize(
    "broken",
    ["private_files: notes.local\n", "budget: many\nprivate_files: [notes.local]\n", "a: [\n"],
)
@pytest.mark.parametrize("where", ["user", "project"])
def test_a_mistake_in_the_settings_shows_nothing(project, home, monkeypatch, broken, where):
    allow_project(monkeypatch)
    good, bad = home / "anka.yaml", project / ".anka.yaml"
    if where == "user":
        good, bad = bad, good
    good.write_text("private_files:\n  - '*.csv'\n", encoding="utf-8")
    bad.write_text(broken, encoding="utf-8")
    globs = patterns_for(project)
    assert is_private("notes.local", globs) and is_private("src/customer.csv", globs)


async def test_no_command_reaches_a_private_file(project, home):
    if not commands_isolated():
        pytest.skip("no sandbox here")
    (home / "anka.yaml").write_text("private_files:\n  - '*.csv'\n  - secrets\n", encoding="utf-8")
    (project / "link.txt").symlink_to(project / "secrets" / "token.txt")
    script = (
        "cat src/customer.csv secrets/token.txt link.txt; cp src/customer.csv a.txt; "
        "mv src/customer.csv b.txt; mv secrets c; mv src d; cat a.txt b.txt c/* d/*.csv; "
        "echo new > secrets/later.txt; cat secrets/later.txt; cat src/app.py d/app.py"
    )
    with tempfile.TemporaryDirectory() as scratch:
        result = run_isolated(
            *(["/bin/sh", "-c", script], project, Path(scratch), 30),
            writable=[project],
            hidden=secret_files(project),
        )
    assert "needle in code" in result.output
    assert "needle customer" not in result.output and "needle folder" not in result.output


async def test_a_link_to_a_private_file_is_private(project, home):
    (home / "anka.yaml").write_text("private_files:\n  - secrets\n", encoding="utf-8")
    (project / "link.txt").symlink_to(project / "secrets" / "token.txt")
    answer = await WorkspaceTools(project).run("read_file", {"path": "link.txt"})
    assert "needle" not in answer


def test_more_than_the_sandbox_can_hide_stops_commands(project, home, monkeypatch):
    (home / "anka.yaml").write_text("private_files:\n  - '*.csv'\n", encoding="utf-8")
    monkeypatch.setattr("anka.conversation.tools.MAX_SECRET_FILES", 0)
    with pytest.raises(RuntimeError, match="more private files"):
        secret_files(project)


def test_a_review_leaves_private_files_out(project, home):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    (project / "src/app.py").write_text("changed code\n", encoding="utf-8")
    subprocess.run([*git, "commit", "-qam", "second"], cwd=project, check=True)
    assert "needle changed" in _diff(project, "HEAD~1", "HEAD")
    (home / "anka.yaml").write_text("private_files:\n  - notes.local\n", encoding="utf-8")
    diff = _diff(project, "HEAD~1", "HEAD")
    assert "changed code" in diff and "needle changed" not in diff
