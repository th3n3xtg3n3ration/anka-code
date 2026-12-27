# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The reading order of a review, and what the reader has seen."""

import importlib
import json
import subprocess

import pytest
from typer.testing import CliRunner

from anka import review_guide
from anka.review_guide import (
    SEEN_FILE,
    changed_texts,
    is_seen,
    load_seen,
    mark_seen,
    reading_order,
)

main = importlib.import_module("anka.cli.main")


def git(root, *arguments):
    done = subprocess.run(["git", *arguments], cwd=root, capture_output=True, check=True)
    return done.stdout.decode().strip()


def test_an_importer_comes_after_the_file_it_imports():
    files = {
        "pkg/app.py": "from pkg.core import run\n",
        "pkg/core.py": "def run():\n    return 1\n",
    }
    assert reading_order(files) == ["pkg/core.py", "pkg/app.py"]


def test_a_chain_is_read_from_the_bottom_up():
    files = {
        "top.py": "import middle\n",
        "middle.py": "import bottom\n",
        "bottom.py": "X = 1\n",
    }
    assert reading_order(files) == ["bottom.py", "middle.py", "top.py"]


def test_a_cycle_ends_with_every_file_once():
    files = {"a.py": "import b\n", "b.py": "import a\n"}
    order = reading_order(files)
    assert sorted(order) == ["a.py", "b.py"]


def test_a_package_init_is_found_by_the_package_name():
    files = {
        "pkg/__init__.py": "",
        "use.py": "from pkg import helpers\n",
        "pkg/helpers.py": "",
    }
    order = reading_order(files)
    assert order.index("pkg/helpers.py") < order.index("use.py")
    assert order.index("pkg/__init__.py") < order.index("use.py")


def test_other_files_come_after_python_in_path_order():
    files = {"z.md": "", "b.py": "", "a.py": "", "a.json": ""}
    assert reading_order(files) == ["a.py", "b.py", "a.json", "z.md"]


def test_a_broken_python_file_is_still_placed():
    files = {"bad.py": "def (:\n", "good.py": "import bad\n"}
    assert reading_order(files) == ["bad.py", "good.py"]


def test_a_hostile_import_cannot_reorder_a_file_it_does_not_name():
    # A string in a file is data: only a real import line creates an edge.
    files = {"a.py": 'NAME = "import b"\n', "b.py": ""}
    assert reading_order(files) == ["a.py", "b.py"]


def test_a_relative_import_is_not_followed():
    files = {"pkg/a.py": "from . import b\n", "pkg/b.py": ""}
    assert reading_order(files) == ["pkg/a.py", "pkg/b.py"]


def test_marked_files_are_seen_only_while_unchanged(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    mark_seen(tmp_path, {"a.py": "x = 1\n"})
    seen = load_seen(tmp_path)
    assert is_seen(seen, "a.py", "x = 1\n")
    assert not is_seen(seen, "a.py", "x = 2\n")
    assert not is_seen(seen, "b.py", "x = 1\n")


def test_the_seen_file_lives_in_git_and_not_in_the_project(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    mark_seen(tmp_path, {"a.py": "x\n"})
    assert (tmp_path / ".git" / SEEN_FILE).is_file()
    assert not (tmp_path / SEEN_FILE).exists()


def test_a_broken_seen_file_counts_as_nothing_seen(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / ".git" / SEEN_FILE).write_text("{not json", encoding="utf-8")
    assert load_seen(tmp_path) == {}
    (tmp_path / ".git" / SEEN_FILE).write_text("[1, 2]", encoding="utf-8")
    assert load_seen(tmp_path) == {}


def test_an_interrupted_write_keeps_the_old_seen_file(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q", "-b", "main")
    mark_seen(tmp_path, {"a.py": "one\n"})
    before = (tmp_path / ".git" / SEEN_FILE).read_text(encoding="utf-8")

    def interrupted(self, target):
        raise KeyboardInterrupt

    monkeypatch.setattr(type(tmp_path), "replace", interrupted)
    with pytest.raises(KeyboardInterrupt):
        mark_seen(tmp_path, {"b.py": "two\n"})
    monkeypatch.undo()
    assert (tmp_path / ".git" / SEEN_FILE).read_text(encoding="utf-8") == before
    assert load_seen(tmp_path) == json.loads(before)


def test_outside_a_git_repository_marking_does_nothing(tmp_path):
    # No git directory: nothing is written, and nothing fails the reader.
    mark_seen(tmp_path, {"a.py": "x"})
    assert not any(tmp_path.iterdir())
    assert load_seen(tmp_path) == {}


def make_repository(root):
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "reader@example.invalid")
    git(root, "config", "user.name", "Reader")
    (root / "base.txt").write_text("base\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "base")
    git(root, "checkout", "-q", "-b", "change")
    (root / "top.py").write_text("import core\n", encoding="utf-8")
    (root / "core.py").write_text("X = 1\n", encoding="utf-8")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "change")


def test_changed_texts_lists_only_what_the_change_touches(tmp_path):
    make_repository(tmp_path)
    texts = changed_texts(tmp_path, "main")
    assert texts == {"top.py": "import core\n", "core.py": "X = 1\n"}


def test_the_command_shows_the_order_and_what_was_seen(tmp_path, monkeypatch):
    make_repository(tmp_path)
    runner = CliRunner()
    first = runner.invoke(main.app, ["review-guide", "--base", "main", "--root", str(tmp_path)])
    assert first.exit_code == 0, first.output
    lines = [line for line in first.output.splitlines() if "New" in line]
    assert "core.py" in lines[0] and "top.py" in lines[1]

    marked = runner.invoke(
        main.app, ["review-guide", "--base", "main", "--root", str(tmp_path), "--mark", "core.py"]
    )
    assert marked.exit_code == 0, marked.output
    again = runner.invoke(main.app, ["review-guide", "--base", "main", "--root", str(tmp_path)])
    assert "Seen" in again.output and "core.py" in again.output


def test_the_command_refuses_a_directory_that_is_not_a_repository(tmp_path):
    result = CliRunner().invoke(
        main.app, ["review-guide", "--base", "main", "--root", str(tmp_path)]
    )
    assert result.exit_code == 1
    assert "Traceback" not in result.output
    assert "not a git repository" in result.output


def test_the_module_does_not_import_a_network_client():
    source = open(review_guide.__file__, encoding="utf-8").read()
    assert "urllib" not in source and "requests" not in source and "socket" not in source
