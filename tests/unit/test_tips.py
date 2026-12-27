# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tips: one quiet line for a command not typed yet, off until turned on (anka.cli.tips)."""

import json
from io import StringIO
from types import SimpleNamespace

import pytest
from rich.console import Console

from anka.cli import language, tips
from anka.cli.commands import resolve_command
from anka.cli.config.manager import ConfigManager
from tests.unit.test_console import console_shell  # noqa: F401


class Report(SimpleNamespace):
    pass


def stand_in(enabled=True, private=None):
    """A stand-in for the shell: only what suggest() reads, and no more than that."""
    console = Console(file=StringIO(), width=120, color_system=None)
    return SimpleNamespace(
        console=console,
        cfg=SimpleNamespace(tips=enabled),
        agent=SimpleNamespace(private=private),
    )


def printed(shell):
    return shell.console.file.getvalue()


@pytest.fixture
def state_dir(tmp_path, monkeypatch):
    # conftest points ANKA_CONFIG_DIR at a temporary folder; tips keep their file there too.
    monkeypatch.setattr(tips, "config_root", lambda: tmp_path / "data")
    monkeypatch.setattr(tips, "_today", lambda: "2026-01-01")
    return tmp_path / "data"


def test_the_plain_sentences_turn_tips_on_and_off_and_nothing_else_does():
    assert tips.sentence("tips on") is True
    assert tips.sentence("Turn tips on.") is True
    assert tips.sentence("  SHOW   TIPS ") is True
    assert tips.sentence("ipuçlarını aç") is True
    assert tips.sentence("İPUÇLARINI KAPAT") is False
    assert tips.sentence("tips off") is False
    assert tips.sentence("ipuçları kapat") is False
    # Near misses are requests as before, not a setting.
    for near in ("tips", "show me tips for find", "tips on the login page", "/tips on", ""):
        assert tips.sentence(near) is None, near


def test_every_tip_names_a_command_that_exists_and_has_a_turkish_line():
    for command, text in tips.CATALOG:
        assert resolve_command(command) is not None, command
        assert text.startswith(command), text
        assert text in language.TURKISH, text


def test_a_tip_is_picked_for_a_command_not_typed_and_stops_after_three_shows():
    assert tips.pick({})[0] == tips.CATALOG[0][0]
    typed = {"used": [tips.CATALOG[0][0]]}
    assert tips.pick(typed)[0] == tips.CATALOG[1][0]
    shown = {"shown": {tips.CATALOG[0][0]: tips.MAX_SHOWN}}
    assert tips.pick(shown)[0] == tips.CATALOG[1][0]
    everything = {"used": [command for command, _ in tips.CATALOG]}
    assert tips.pick(everything) is None
    # A broken state is read as an empty one, never as a crash.
    assert tips.pick({"used": "x", "shown": ["x"]})[0] == tips.CATALOG[0][0]


def test_off_by_default_nothing_is_shown(state_dir):
    shell = stand_in(enabled=False)
    tips.suggest(shell, Report(status="done"))
    assert printed(shell) == ""


def test_one_line_a_day_and_only_after_a_finished_request(state_dir):
    shell = stand_in()
    tips.suggest(shell, Report(status="refused"))
    tips.suggest(shell, Report(status="failed"))
    assert printed(shell) == ""
    tips.suggest(shell, Report(status="done"))
    first = printed(shell)
    assert first.count("Tip:") == 1 and tips.CATALOG[0][1] in first
    tips.suggest(shell, Report(status="done"))
    assert printed(shell) == first  # the same day: nothing more
    state = json.loads((state_dir / "tips.json").read_text(encoding="utf-8"))
    assert state["day"] == "2026-01-01" and state["shown"][tips.CATALOG[0][0]] == 1


def test_no_tip_in_a_private_conversation(state_dir):
    shell = stand_in(private=object())
    tips.suggest(shell, Report(status="done"))
    assert printed(shell) == ""
    assert not (state_dir / "tips.json").exists()


def test_a_tip_is_not_shown_when_its_mark_cannot_be_written(state_dir, monkeypatch):
    def refuse(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(tips.os, "replace", refuse)
    shell = stand_in()
    tips.suggest(shell, Report(status="done"))
    # Without the mark it would come after every request, so it is not shown at all.
    assert printed(shell) == ""


def test_a_cut_off_write_never_leaves_a_half_file(state_dir, monkeypatch):
    state_dir.mkdir(parents=True)
    path = state_dir / "tips.json"
    path.write_text(json.dumps({"used": ["/find"]}), encoding="utf-8")

    def cut(src, dst):
        raise OSError("power cut")

    monkeypatch.setattr(tips.os, "replace", cut)
    tips.note_used("/map")
    assert json.loads(path.read_text(encoding="utf-8")) == {"used": ["/find"]}


def test_a_used_command_is_remembered_once(state_dir):
    tips.note_used("/find")
    tips.note_used("/find")
    tips.note_used("/map")
    state = json.loads((state_dir / "tips.json").read_text(encoding="utf-8"))
    assert state["used"] == ["/find", "/map"]


def test_the_real_console_turns_tips_on_and_off_with_a_plain_sentence(console_shell):  # noqa: F811
    path = console_shell.config_mgr.global_config_path
    assert ConfigManager().load_config().tips is False
    console_shell.run("tips on")
    assert console_shell.cfg.tips is True
    assert "tips: true" in path.read_text(encoding="utf-8")
    out = console_shell.run("tips off")
    assert "Tips are off" in out
    assert console_shell.cfg.tips is False
    assert "tips: false" in path.read_text(encoding="utf-8")


def test_the_real_console_remembers_a_command_typed(console_shell, state_dir):  # noqa: F811
    console_shell.run("/programs")
    state = json.loads((state_dir / "tips.json").read_text(encoding="utf-8"))
    assert "/programs" in state["used"]
