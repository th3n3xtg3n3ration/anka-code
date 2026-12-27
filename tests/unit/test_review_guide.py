# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The reading order of a review, and what the reader has seen."""

import importlib
import json
import os
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from anka import review_guide
from anka.review_guide import (
    LOCK_FILE,
    SEEN_FILE,
    changed_texts,
    guide_lines,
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


def test_a_relative_import_inside_a_package_is_followed():
    files = {"pkg/a.py": "from . import b\n", "pkg/b.py": ""}
    assert reading_order(files) == ["pkg/b.py", "pkg/a.py"]


def test_a_relative_import_from_a_parent_package_is_followed():
    files = {"pkg/sub/a.py": "from .. import core\n", "pkg/core.py": ""}
    assert reading_order(files) == ["pkg/core.py", "pkg/sub/a.py"]


def test_a_relative_import_above_the_top_is_ignored():
    files = {"a.py": "from ... import b\n", "b.py": ""}
    assert reading_order(files) == ["a.py", "b.py"]


def test_a_javascript_relative_import_is_read_first():
    files = {
        "src/app.js": "import { run } from './lib/run';\nrun();\n",
        "src/lib/run.ts": "export function run() {}\n",
    }
    assert reading_order(files) == ["src/lib/run.ts", "src/app.js"]


def test_a_javascript_index_file_and_require_count():
    files = {
        "app.jsx": "const x = require('./widgets');\n",
        "widgets/index.tsx": "export {};\n",
    }
    assert reading_order(files) == ["widgets/index.tsx", "app.jsx"]


def test_a_javascript_package_name_is_not_followed():
    files = {"a.js": "import React from 'react';\n", "react.js": ""}
    assert reading_order(files) == ["a.js", "react.js"]


def test_a_javascript_comment_can_only_move_a_file_never_drop_it():
    # The rule is a pattern, not a parser: a comment can add an edge, never remove a file.
    files = {"a.js": "// import x from './b'\n", "b.js": ""}
    assert sorted(reading_order(files)) == ["a.js", "b.js"]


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


def test_a_worktree_keeps_its_memory_in_its_own_git_folder(tmp_path):
    make_repository(tmp_path)
    worktree = tmp_path.parent / (tmp_path.name + "-wt")
    git(tmp_path, "worktree", "add", "-q", "--detach", str(worktree), "change")
    try:
        assert (worktree / ".git").is_file()  # A worktree's .git is a file, not a folder.
        mark_seen(worktree, {"core.py": "X = 1\n"})
        assert is_seen(load_seen(worktree), "core.py", "X = 1\n")
        assert not (worktree / ".git" / SEEN_FILE).exists()
    finally:
        git(tmp_path, "worktree", "remove", "--force", str(worktree))


def test_marking_takes_the_lock_and_keeps_both_marks(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")
    mark_seen(tmp_path, {"a.py": "x\n"})
    assert (tmp_path / ".git" / LOCK_FILE).is_file()
    mark_seen(tmp_path, {"b.py": "y\n"})
    assert set(load_seen(tmp_path)) == {"a.py", "b.py"}


def test_the_console_answer_lists_and_marks(tmp_path):
    make_repository(tmp_path)
    lines = guide_lines(tmp_path, [], base="main")
    assert lines[0] == "Reading order: 2 files"
    assert "core.py" in lines[1] and "top.py" in lines[2]
    assert guide_lines(tmp_path, ["mark", "core.py"], base="main") == ["Marked as seen: 1"]
    assert "Seen" in guide_lines(tmp_path, [], base="main")[1]


def test_a_console_sentence_starts_the_guide():
    from anka.cli import actions

    action = actions.ACTIONS["review_guide"]
    assert action.command == "/guide"
    assert "review_guide" in actions.description()


@pytest.mark.skipif(sys.platform == "win32", reason="the child uses the POSIX lock")
def test_two_processes_marking_at_once_keep_both_marks(tmp_path):
    # A real second process holds the lock; this process must wait for it, then both marks stay.
    import sys as _sys
    import threading

    from anka import review_guide

    git(tmp_path, "init", "-q", "-b", "main")
    lock = tmp_path / ".git" / LOCK_FILE
    holder = subprocess.Popen(
        [
            _sys.executable,
            "-c",
            "import sys, pathlib\n"
            "from anka.execution.filelock import exclusive\n"
            "with exclusive(pathlib.Path(sys.argv[1])):\n"
            "    print('held', flush=True)\n"
            "    sys.stdin.readline()\n",
            str(lock),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, "PYTHONPATH": os.getcwd()},
    )
    try:
        assert holder.stdout.readline().strip() == "held"
        done = threading.Event()

        def mark():
            review_guide.mark_seen(tmp_path, {"b.py": "two\n"})
            done.set()

        worker = threading.Thread(target=mark)
        worker.start()
        assert not done.wait(0.5)  # Blocked by the other process: the lock is real.
        holder.stdin.write("\n")
        holder.stdin.flush()
        worker.join(30)
        assert done.is_set()
    finally:
        holder.communicate(timeout=30)
    review_guide.mark_seen(tmp_path, {"a.py": "one\n"})
    assert set(load_seen(tmp_path)) == {"b.py", "a.py"}


def test_without_a_remote_the_local_main_is_the_base(tmp_path):
    make_repository(tmp_path)
    assert review_guide._default_base(tmp_path) == "main"
    assert [path for path, _ in review_guide.guide(tmp_path)] == ["core.py", "top.py"]
