# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Every text the crew, its look and the chained tasks show a person is translated: run in Turkish,
the refusals come out in Turkish and no English template is left."""

import pytest

from anka.agent import crew as rules
from anka.cli import crew_console, language, look
from anka.cli.language import t, texts
from anka.kernel import store

CREW_TEXTS = [
    rules.SELF_QUESTION,
    rules.NO_SUCH_MEMBER,
    rules.EMPTY_QUESTION,
    rules.REPEATED,
    rules.TOO_MANY,
    "A crew has one to {limit} different members",
    crew_console.USAGE,
    crew_console.NO_CREW,
    crew_console.ONE_MORE,
    crew_console.PLAN_TWO,
    crew_console.PLAN_ONE,
    crew_console.MADE,
    "Show them",
    "Nothing was done.",
    crew_console.ASK,
    crew_console.WORK,
    crew_console.NOTHING,
    *crew_console.REASONS.values(),
    crew_console.ASKED,
    crew_console.ANSWERED,
    crew_console.REFUSED,
    crew_console.DONE,
    crew_console.FAILED,
    crew_console.RESULTS,
    crew_console.NO_RESULT,
    "The crew's transcript could not be saved.",
    "A crew run may spend up to {value} dollars, and you pay.",
]
CHAIN_TEXTS = [
    "Task description must not be empty",
    "Budget must be greater than zero",
    "Write a date as 2026-12-31: {text}",
    "No task {id} in this project",
    "Task {id} did not succeed, so nothing can wait for it",
    "Cancelled: the task it waited for did not succeed",
    "There is no open proposal {number} in this project",
]


@pytest.fixture
def turkish():
    language.use("tr")
    yield
    language.use("en")


@pytest.mark.parametrize("english", CREW_TEXTS + CHAIN_TEXTS)
def test_every_text_has_a_turkish_translation(english):
    assert english in texts("tr"), f"no Turkish for: {english}"
    assert texts("tr")[english] != english


def test_refusals_of_a_real_board_show_turkish(turkish):
    limits = rules.Limits(rounds=2, questions=1, seconds=60.0, budget=1.0)
    board = rules.Board(["yazar", "okuyucu"], limits)
    cases = [
        ("yazar", "yazar", "soru"),
        ("yazar", "yok", "soru"),
        ("yazar", "okuyucu", "   "),
    ]
    for sender, to, question in cases:
        with pytest.raises(rules.TeamError) as caught:
            board.ask(sender, to, question, 1)
        shown = t(caught.value.template, **caught.value.values)
        english = caught.value.template.format(**caught.value.values)
        assert shown != english, f"still English: {shown}"
        assert shown == texts("tr")[caught.value.template].format(**caught.value.values)
    board.ask("yazar", "okuyucu", "birinci", 1)
    with pytest.raises(rules.TeamError) as caught:
        board.ask("yazar", "okuyucu", "birinci", 1)
    assert t(caught.value.template) == texts("tr")[rules.REPEATED]
    with pytest.raises(rules.TeamError) as caught:
        board.ask("yazar", "okuyucu", "ikinci", 1)
    assert t(caught.value.template, **caught.value.values) == texts("tr")[rules.TOO_MANY].format(
        limit=1
    )


def test_look_and_chain_errors_show_turkish(turkish, tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    with pytest.raises(ValueError) as caught:
        look.set_state(tmp_path / "proposals.json", 99, "start", tmp_path)
    assert str(caught.value) == texts("tr")[
        "There is no open proposal {number} in this project"
    ].format(number=99)
    tasks = store.TaskStore(tmp_path / "tasks.db")
    for description, budget, message in (
        ("   ", 1.0, "Task description must not be empty"),
        ("hesap testi", 0.0, "Budget must be greater than zero"),
    ):
        with pytest.raises(ValueError) as caught:
            tasks.submit(tmp_path, description, budget_usd=budget)
        assert str(caught.value) == texts("tr")[message]
