# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/map: a map of the project for people, kept with its commit, and says when it is out of date."""

import subprocess
from pathlib import Path

import pytest

from anka.agent import project_map
from anka.agent.project_map import MAX_MAP_LINES
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    (root / "main.py").write_text("def main():\n    pass\n", encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run([*GIT, "add", "."], cwd=root, check=True)
    subprocess.run([*GIT, "commit", "-qm", "first"], cwd=root, check=True)
    return root


def test_the_map_lists_folders_and_what_they_define(repo):
    lines, hidden = project_map.draw(repo)
    text = "\n".join(lines)
    assert hidden == 0
    assert "(top level)  (1)" in text and "pkg/  (1)" in text
    assert "def total" in text and "def main" in text


def test_private_files_are_not_in_the_map(repo, monkeypatch, tmp_path):
    (tmp_path / "home" / "anka.yaml").write_text(
        "private_files:\n  - secret.py\n", encoding="utf-8"
    )
    (repo / "secret.py").write_text("def password():\n    return 'x'\n", encoding="utf-8")
    text = "\n".join(project_map.draw(repo)[0])
    assert "secret" not in text and "password" not in text


def test_the_map_is_kept_with_its_commit_and_not_written_into_the_project(repo):
    before = sorted(path.name for path in repo.iterdir())
    lines, _hidden = project_map.draw(repo)
    project_map.save(repo, lines, project_map.head_commit(repo))
    saved = project_map.load(repo)
    assert saved is not None and saved["commit"] == project_map.head_commit(repo)
    assert saved["lines"] == lines
    assert sorted(path.name for path in repo.iterdir()) == before


def test_a_map_is_out_of_date_once_the_project_has_moved_on(repo):
    commit = project_map.head_commit(repo)
    assert project_map.commits_since(repo, commit) == 0
    (repo / "main.py").write_text("def main():\n    return 1\n", encoding="utf-8")
    subprocess.run([*GIT, "commit", "-qam", "second"], cwd=repo, check=True)
    assert project_map.commits_since(repo, commit) == 1


def test_an_unknown_saved_commit_is_out_of_date(repo):
    assert project_map.commits_since(repo, "deadbeef") is None
    assert project_map.commits_since(repo, "") is None


def test_a_damaged_saved_map_is_no_map(repo):
    lines, _hidden = project_map.draw(repo)
    project_map.save(repo, lines, "abc")
    store = project_map._store(repo)
    store.write_text("not json", encoding="utf-8")
    assert project_map.load(repo) is None


def test_a_project_without_a_commit_has_no_commit_and_still_maps(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    root = tmp_path / "bare"
    root.mkdir()
    (root / "a.py").write_text("def f():\n    pass\n", encoding="utf-8")
    assert project_map.head_commit(root) == ""
    assert "def f" in "\n".join(project_map.draw(root)[0])


def test_a_big_project_is_cut_and_counts_the_rest(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "home"))
    root = tmp_path / "big"
    for index in range(MAX_MAP_LINES + 20):
        (root / f"d{index:03d}").mkdir(parents=True)
        (root / f"d{index:03d}" / "m.py").write_text("x = 1\n", encoding="utf-8")
    lines, hidden = project_map.draw(root)
    assert len(lines) <= MAX_MAP_LINES + 1 and hidden > 0


def test_the_console_draws_the_map_and_shows_the_saved_one(console_shell, monkeypatch):  # noqa: F811
    project = Path.cwd()
    subprocess.run(["git", "init", "-q"], check=True)
    (project / "app.py").write_text("def start():\n    pass\n", encoding="utf-8")
    subprocess.run([*GIT, "add", "."], check=True)
    subprocess.run([*GIT, "commit", "-qm", "init"], check=True)
    assert "No saved map yet" in console_shell.run("/map saved")
    drawn = console_shell.run("/map")
    assert "def start" in drawn and "Map of the project at commit" in drawn
    assert "Up to date." in console_shell.run("/map saved")
    (project / "app.py").write_text("def start():\n    return 1\n", encoding="utf-8")
    subprocess.run([*GIT, "commit", "-qam", "next"], check=True)
    assert "Out of date" in console_shell.run("/map saved")


def test_a_plain_sentence_starts_the_map(console_shell):  # noqa: F811
    from anka.cli import actions

    assert actions.ACTIONS["map"].command == "/map"
    assert actions.problem("map", "saved") == ""
    assert actions.problem("map", "everything") != ""


def test_a_saved_map_without_lines_is_no_map(repo):
    lines, _hidden = project_map.draw(repo)
    project_map.save(repo, lines, "abc")
    project_map._store(repo).write_text('{"commit": "abc"}', encoding="utf-8")
    assert project_map.load(repo) is None


def test_the_rows_count_files_and_items_by_folder():
    from anka.agent import project_map

    lines = [
        "(top level)  (2)",
        "cart.py",
        "  1: def total",
        "src/  (3)",
        "  1: class Cart",
        "  2: def add",
        "  [4 more]",
    ]
    rows = project_map.entries(lines)
    assert rows == [
        {"name": "(top level)", "top": True, "files": 2, "items": 2},
        {"name": "src", "top": False, "files": 3, "items": 2},
    ]
