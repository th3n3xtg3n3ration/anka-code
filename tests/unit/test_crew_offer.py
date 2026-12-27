# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/crew with fewer than two helpers: one question, no command sent to the user, and the helpers
it makes live until the console closes."""

import asyncio
import contextlib

import pytest

from anka.agent import crew as rules
from anka.cli import crew_console, crew_run, language
from anka.cli import helper as cli
from anka.cli import recipe as recipe_cli
from anka.cli.language import t, texts
from anka.cli.ui.style import printable


class Console:
    def __init__(self):
        self.lines = []

    def print(self, *items, **_kw):
        self.lines.extend(str(getattr(item, "plain", item)) for item in items)


class Screen:
    def __init__(self, answers):
        self.answers = list(answers)
        self.titles = []

    async def choose_async(self, title, options, default=""):
        self.titles.append(title)
        return self.answers.pop(0)


class Shell:
    def __init__(self, root, answers):
        self.root_path = root
        self.console = Console()
        self.screen = Screen(answers)
        self.gateway = None
        self.confirmed = []

    def _model_name(self):
        return "model"

    async def _confirmed(self, shown):
        self.confirmed.append(shown)
        return True

    def _beside(self, text):
        return contextlib.nullcontext()


@pytest.fixture
def world(tmp_path, monkeypatch):
    members, written, ran = [], [], []

    async def fake_write(ask, what):
        written.append(what)
        return f"helper-{len(written)}", "text"

    def fake_save(name, text):
        path = tmp_path / f"{name}.md"
        path.write_text(text, encoding="utf-8")
        members.append(name)
        return path

    async def fake_run(*args, **_kw):
        ran.append(list(args[1]))
        return args[6]

    monkeypatch.setattr(cli, "listing", lambda root: [(name, "", 0, "") for name in members])
    monkeypatch.setattr(cli, "write_helper", fake_write)
    monkeypatch.setattr(cli, "save_new", fake_save)
    monkeypatch.setattr(crew_console, "make_ask", lambda gateway, model: None)
    monkeypatch.setattr(recipe_cli, "budget_of", lambda root: 1.0)
    monkeypatch.setattr(
        crew_console, "limits_of", lambda root, budget: rules.Limits(1, 1, 60.0, 1.0)
    )
    monkeypatch.setattr(crew_console, "_report", lambda shell, sink: None)
    monkeypatch.setattr(crew_run, "run", fake_run)
    monkeypatch.setattr(crew_run, "save", lambda path, sink: None)
    monkeypatch.setattr(crew_run, "transcript_path", lambda root: tmp_path / "t.json")
    yield {"members": members, "written": written, "ran": ran, "tmp": tmp_path}
    crew_console.drop_made()
    language.use("en")


def start(shell, aim="find the bugs in the payment code"):
    asyncio.run(crew_console._start(shell, aim))


def all_text(shell):
    return "\n".join(shell.screen.titles + shell.console.lines)


def test_no_helper_asks_once_and_sends_no_command(world, tmp_path):
    shell = Shell(tmp_path, ["no"])
    start(shell)
    assert shell.screen.titles == [printable(t(crew_console.NO_CREW))]
    assert "/helper" not in all_text(shell) and "/crew" not in all_text(shell)
    assert world["ran"] == [] and world["written"] == []
    assert "Nothing was done." in shell.console.lines


def test_yes_makes_two_helpers_and_the_work_starts(world, tmp_path):
    shell = Shell(tmp_path, ["yes"])
    start(shell)
    assert world["written"] == [crew_console.WRITER_WHAT, crew_console.READER_WHAT]
    assert world["ran"] == [["writer", "reader"]]
    assert shell.confirmed == []  # the yes to making them is the yes to the work
    files = [path for _name, path in crew_console._MADE]
    assert all(path.exists() for path in files)
    crew_console.drop_made()
    assert not any(path.exists() for path in files)


def test_show_explains_and_asks_again(world, tmp_path):
    shell = Shell(tmp_path, ["show", "yes"])
    start(shell)
    assert len(shell.screen.titles) == 2
    assert printable(t(crew_console.PLAN_TWO)) in shell.console.lines
    assert world["ran"] == [["writer", "reader"]]


def test_one_helper_gets_the_missing_one_offered(world, tmp_path):
    world["members"].append("reviewer")
    shell = Shell(tmp_path, ["yes"])
    start(shell)
    assert shell.screen.titles == [printable(t(crew_console.ONE_MORE, name="reviewer"))]
    assert world["written"] == [crew_console.READER_WHAT]
    assert world["ran"] == [["reviewer", "reader"]]


def test_turkish_question_has_no_english_sentence(world, tmp_path):
    language.use("tr")
    shell = Shell(tmp_path, ["no"])
    start(shell)
    assert shell.screen.titles == [printable(texts("tr")[crew_console.NO_CREW])]
    assert "No crew" not in all_text(shell)
    assert "Nothing was done." not in shell.console.lines
