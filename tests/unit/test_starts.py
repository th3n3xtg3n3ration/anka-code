# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Starts for an empty conversation: plain facts of the project only, at most three."""

from anka.cli import starts
from anka.cli.config.manager import AnkaCLIConfig


def test_an_empty_folder_offers_nothing(tmp_path):
    assert starts.find(tmp_path, changed=False) == []


def test_uncommitted_changes_are_the_first_start(tmp_path):
    (tmp_path / "tests").mkdir()
    found = starts.find(tmp_path, changed=True)
    assert found[0][0] == "Look at my uncommitted changes"


def test_a_test_runner_gives_the_tests_start(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    assert any("tests" in label for label, _ in starts.find(tmp_path, changed=False))


def test_a_readme_with_an_install_part_gives_no_install_start(tmp_path):
    (tmp_path / "README.md").write_text("# X\n\n## Installation\nrun it\n", encoding="utf-8")
    assert starts.find(tmp_path, changed=False) == []


def test_a_readme_without_one_gives_the_install_start(tmp_path):
    (tmp_path / "README.md").write_text("# X\n\n## Usage\nrun it\n", encoding="utf-8")
    found = starts.find(tmp_path, changed=False)
    assert found and "install" in found[0][0].lower()


def test_a_turkish_install_heading_counts(tmp_path):
    (tmp_path / "README.md").write_text("# X\n\n## Kurulum\nkur\n", encoding="utf-8")
    assert starts.find(tmp_path, changed=False) == []


def test_an_open_todo_is_named_with_its_place(tmp_path):
    (tmp_path / "app.py").write_text("x = 1\n# TODO: handle empty input\n", encoding="utf-8")
    found = starts.find(tmp_path, changed=False)
    assert found == [
        ("Do the TODO in app.py", "Do the open TODO in app.py line 2: handle empty input")
    ]


def test_a_todo_inside_a_skipped_folder_is_not_used(tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("// TODO: not ours\n", encoding="utf-8")
    assert starts.find(tmp_path, changed=False) == []


def test_never_more_than_three_starts(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "pytest.ini").write_text("", encoding="utf-8")
    (tmp_path / "README.md").write_text("# X\n", encoding="utf-8")
    (tmp_path / "a.py").write_text("# TODO: one\n", encoding="utf-8")
    assert len(starts.find(tmp_path, changed=True)) == 3


def test_a_todo_with_no_words_is_not_a_start(tmp_path):
    (tmp_path / "a.py").write_text("# TODO\n", encoding="utf-8")
    assert starts.find(tmp_path, changed=False) == []


def test_the_setting_is_on_by_default():
    assert AnkaCLIConfig().starts is True


def test_the_starts_show_only_in_an_empty_idle_box(tmp_path):
    from io import StringIO

    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    from rich.console import Console

    from anka.cli.ui.composer import ComposerState
    from anka.cli.ui.screen import Screen

    with create_pipe_input() as pipe:
        screen = Screen(
            ComposerState("w", "main", "m", 5.0),
            tmp_path,
            Console(file=StringIO(), width=80, color_system=None),
            arguments={},
            prompt_input=pipe,
            prompt_output=DummyOutput(),
        )
        screen.starts = [("Run the tests", "Run the tests.")]
        assert screen._starts_showing() is True
        screen.buffer.text = "a"  # Typing hides them.
        assert screen._starts_showing() is False
        screen.buffer.text = ""
        screen.busy = True
        assert screen._starts_showing() is False
        screen.busy = False
        text = "".join(part for _style, part in screen._starts_text())
        assert "1  Run the tests" in text


def test_loaded_starts_are_drawn_at_once(tmp_path):
    import asyncio
    from types import SimpleNamespace

    from anka.cli.shell import AnkaInteractiveShell

    drawn = []
    screen = SimpleNamespace(starts=[], app=SimpleNamespace(invalidate=lambda: drawn.append(1)))
    shell = SimpleNamespace(
        cfg=SimpleNamespace(starts=True),
        agent=SimpleNamespace(messages=[]),
        root_path=tmp_path,
        screen=screen,
        _git=lambda *args: "",
    )
    (tmp_path / "README.md").write_text("# X\n", encoding="utf-8")
    asyncio.run(AnkaInteractiveShell._load_starts(shell))
    assert screen.starts and drawn == [1]
