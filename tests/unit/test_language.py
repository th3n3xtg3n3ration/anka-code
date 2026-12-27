# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console's languages."""

import ast
import re
from pathlib import Path

import pytest
from rich.cells import cell_len

import anka
from anka.cli import language
from anka.cli.commands import COMMAND_LIST
from anka.cli.ui.agent_view import BUSY_LABELS, EDITING
from anka.cli.ui.composer import HINTS, MODES
from anka.cli.ui.palette import MASCOTS, PALETTES
from anka.cli.ui.style import clip, pad
from anka.screen.texts import TEXTS as SCREEN_TEXTS

FIELD = re.compile(r"\{(\w+)")
FIELD_ONLY = re.compile(r"\{\w+\}")  # A text that is only a value, such as {reason}.


def shown_texts():
    """Every text the source passes to ``t`` or ``counted``."""
    package = Path(anka.__file__).parent
    paths = [
        *(package / "cli").rglob("*.py"),
        package / "pull_comments.py",
        package / "execution/places.py",
        package / "screen/app_files.py",
        package / "screen/guests.py",
        package / "screen/tunnel.py",
        package / "screen/phone.py",
        package / "execution/publish.py",
        package / "agent/play.py",
    ]
    for path in paths:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            # Say is a text of the page steps: for the model in English, for the person translated.
            if node.func.id not in {"t", "counted", "Say"}:
                continue
            for argument in node.args:
                for part in ast.walk(argument):
                    if isinstance(part, ast.IfExp):
                        yield from (
                            side.value
                            for side in (part.body, part.orelse)
                            if isinstance(side, ast.Constant)
                        )
                if isinstance(argument, ast.Constant) and not FIELD_ONLY.fullmatch(argument.value):
                    yield argument.value


def test_every_text_is_translated():
    texts = {text for text in shown_texts() if text}
    assert len(texts) > 80  # The search above still finds them.
    texts |= {item.description for item in COMMAND_LIST} | {item.group for item in COMMAND_LIST}
    texts |= {meaning for _key, meaning in HINTS} | set(MODES.values()) | set(MASCOTS.values())
    texts |= {palette.description for palette in PALETTES.values()}
    texts |= {*EDITING.values(), *BUSY_LABELS.values()}
    texts |= set(SCREEN_TEXTS.values())
    texts |= {f"{verb} {{subject}}" for verb in EDITING.values()}
    assert texts - set(language.TURKISH) == set()


@pytest.mark.parametrize("english", list(language.TURKISH))
def test_translations_keep_their_values(english):
    turkish = language.TURKISH[english]
    assert sorted(FIELD.findall(turkish)) == sorted(FIELD.findall(english))


def test_the_language_is_found_and_remembered(monkeypatch):
    monkeypatch.delenv("ANKA_LANG")
    monkeypatch.setattr(language.sys, "platform", "linux")
    for name in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(name, raising=False)
    for value, code in (("tr_TR.UTF-8", "tr"), ("de_AT.UTF-8", "de"), ("kok_IN", "en"), ("", "en")):
        monkeypatch.setenv("LANG", value)
        language.load()
        assert language.current() == code
    language.save("tr")
    language.load()
    assert language.t("exit code {code}", code=3) == "çıkış kodu 3"
    assert language.t("not a known text") == "not a known text"
    with pytest.raises(ValueError, match="en, tr"):
        language.use("xx")


OTHERS = [code for code in language.LANGUAGES if code not in ("en", "tr")]


@pytest.mark.parametrize("code", OTHERS)
def test_every_language_is_complete_and_keeps_the_values(code):
    texts = language.texts(code)
    assert set(language.TURKISH) - set(texts) == set()
    assert set(texts) - set(language.TURKISH) == set()  # Left over from a text that changed.
    for english, shown in texts.items():
        assert sorted(FIELD.findall(shown)) == sorted(FIELD.findall(english)), english
        assert shown.strip(), english
        for command in re.findall(r"(?<!\S)/[a-z]+|--[a-z][a-z-]+", english):
            assert command in shown, english


@pytest.mark.parametrize("code", OTHERS)
def test_every_text_can_be_filled_in(monkeypatch, code):
    monkeypatch.setattr(language._Current, "code", code)
    for english in language.texts(code):
        language.t(english, **{name: 1 for name in FIELD.findall(english)})


def test_a_damaged_file_leaves_english(monkeypatch, tmp_path):
    (tmp_path / "de.json").write_text("{", encoding="utf-8")
    monkeypatch.setattr(language, "FOLDER", tmp_path)
    monkeypatch.setattr(language._Current, "code", "de")
    language.texts.cache_clear()
    try:
        assert language.t("Ready") == "Ready"
    finally:
        language.texts.cache_clear()


def test_wide_letters_take_two_columns():
    assert pad("完了", 6) == "完了  "
    assert clip("変更を確認します", 7) == "変更を…"
    assert clip("Ready", 5) == "Ready" and clip("Ready now", 5) == "Read…"


def test_the_status_line_measures_columns(monkeypatch):
    from types import SimpleNamespace

    from anka.cli.ui.composer import ComposerState, TerminalComposer

    monkeypatch.setattr(language._Current, "code", "ja")
    box = SimpleNamespace(
        _exit_armed_until=0,
        vim=False,
        in_private=False,
        state=ComposerState("shop", "no git", "a-model", max_budget_usd=5.0),
        _columns=lambda: 100,
        _room=lambda: 80,
        status=lambda: SimpleNamespace(hint=""),
        status_fields=["model"],  # The status line is off without the user's choice.
    )
    box._line_parts = TerminalComposer._line_parts.__get__(box)
    parts = TerminalComposer._status_line(box)
    assert sum(cell_len(text) for _style, text in parts) == 82
    assert parts[1][1].endswith("a-model")


def test_a_long_diff_line_of_wide_letters_is_folded_whole():
    from io import StringIO

    from rich.console import Console

    from anka.cli.ui.diff import render_diff_lines

    out = StringIO()
    render_diff_lines(Console(file=out, width=40), ["@@ -1 +1 @@", "+" + "変更" * 20])
    lines = out.getvalue().splitlines()
    assert len(lines) == 3 and all(cell_len(line) <= 40 for line in lines)
    assert "".join(lines).count("変更") >= 38 // 2
