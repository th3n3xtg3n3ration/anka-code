# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""@file#20-45 attaches those lines with their numbers; @folder/ attaches the names only."""

import pytest
from prompt_toolkit.completion import CompleteEvent
from prompt_toolkit.document import Document

from anka.agent.excerpts import MAX_LINES, find_excerpts
from anka.cli.ui.composer import AnkaCompleter


@pytest.fixture
def project(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("one\ntwo\nthree\nfour\n", encoding="utf-8")
    (tmp_path / "src" / "more.py").write_text("x", encoding="utf-8")
    (tmp_path / ".env").write_text("TOKEN=1", encoding="utf-8")
    return tmp_path


def test_a_range_attaches_only_those_lines_with_their_numbers(project):
    block, names, problems = find_excerpts("look at @src/app.py#2-3 please", project)
    assert "2  two\n3  three" in block
    assert "one" not in block and "four" not in block
    assert names == ["src/app.py:2-3"] and problems == []


def test_colon_spelling_works_too(project):
    block, names, _ = find_excerpts("@src/app.py:4-4", project)
    assert "4  four" in block and names == ["src/app.py:4-4"]


def test_a_wrong_range_says_so(project):
    _block, names, problems = find_excerpts("@src/app.py#9-12 @src/app.py#4-2", project)
    assert names == []
    assert any("9-12" in problem and "4 lines" in problem for problem in problems)
    assert any("backwards" in problem for problem in problems)


def test_a_range_running_past_the_end_is_cut_and_said(project):
    block, names, problems = find_excerpts("@src/app.py#3-40", project)
    assert "4  four" in block and names == ["src/app.py:3-4"]
    assert any("rest of the range" in problem for problem in problems)


def test_very_long_ranges_are_cut(tmp_path):
    (tmp_path / "long.txt").write_text("\n".join(["row"] * (MAX_LINES + 50)), encoding="utf-8")
    block, _names, problems = find_excerpts(f"@long.txt#1-{MAX_LINES + 50}", tmp_path)
    assert block.count("row") == MAX_LINES
    assert any(str(MAX_LINES) in problem for problem in problems)


def test_secrets_in_the_lines_are_masked(tmp_path):
    (tmp_path / "config.txt").write_text("password = hunter2hunter2\n", encoding="utf-8")
    block, _names, _ = find_excerpts("@config.txt#1-1", tmp_path)
    assert "hunter2hunter2" not in block and "[redacted]" in block


def test_a_secret_file_is_never_attached(project):
    block, names, problems = find_excerpts("@.env#1-1", project)
    assert "TOKEN" not in block and names == []
    assert problems


def test_a_folder_gives_its_names_not_its_contents(project):
    block, names, _ = find_excerpts("what is in @src/", project)
    assert names == ["src/"]
    assert "app.py" in block and "more.py" in block
    assert "one" not in block


def test_at_finds_folders_as_well_as_files(project):
    completer = AnkaCompleter(file_paths=["src/app.py", "src/more.py", "README.md"])
    texts = [
        item.text
        for item in completer.get_completions(
            Document(text="see @sr", cursor_position=7), CompleteEvent(completion_requested=True)
        )
    ]
    assert texts[0] == "src/"


def test_a_file_outside_the_project_is_never_attached(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("private words", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    block, names, problems = find_excerpts("@../outside.txt#1-1", project)
    assert "private words" not in block and names == []
    assert any("outside the project" in problem for problem in problems)


def test_git_and_anka_folders_are_not_attached(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("[remote]", encoding="utf-8")
    block, names, _ = find_excerpts("@.git/config#1-1", tmp_path)
    assert "[remote]" not in block and names == []
