# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (pytest fixtures are named as the tests take them)
"""The sentences of an [ask] step in the console: "yes, go on" starts a parked step, a number names it,
and "ask me before step N" marks one. English and Turkish."""

import pytest

from anka.agent import asks
from tests.unit.test_console import console_shell  # noqa: F401  (the console fixture)


@pytest.fixture
def calls(console_shell, monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    log = []

    async def stages_resume(argument, resume=False):
        log.append(("stages", argument, resume))

    async def spec_run(name, which):
        log.append(("spec", name, which))

    monkeypatch.setattr(console_shell, "_command_stages", stages_resume)
    monkeypatch.setattr(console_shell, "_spec_run", spec_run)
    return log


@pytest.mark.parametrize(
    "sentence",
    ["yes, go on", "ok go on", "evet, devam et", "2. adımı yap, evet", "yes do step 2"],
)
async def test_a_parked_stage_starts_on_a_yes_sentence_naming_it(console_shell, calls, sentence):
    asks.park(console_shell.root_path, "stage:2")
    assert await console_shell._answer_asks(sentence) is True
    assert calls == [("stages", "", True)]
    assert asks.waiting(console_shell.root_path) is None


async def test_a_parked_spec_task_starts_on_a_yes_sentence(console_shell, calls):
    asks.park(console_shell.root_path, "task:adder:3.1")
    assert await console_shell._answer_asks("yes, go on") is True
    assert calls == [("spec", "adder", "3.1")]


async def test_a_yes_sentence_naming_another_step_starts_nothing(console_shell, calls):
    asks.park(console_shell.root_path, "stage:2")
    assert await console_shell._answer_asks("yes, but step 3 first") is False
    assert calls == [] and asks.waiting(console_shell.root_path) == "stage:2"


async def test_a_sentence_that_is_not_a_yes_starts_nothing(console_shell, calls):
    asks.park(console_shell.root_path, "stage:2")
    assert await console_shell._answer_asks("change the total function") is False
    assert await console_shell._answer_asks("hayır, bekle") is False
    assert calls == [] and asks.waiting(console_shell.root_path) == "stage:2"


async def test_without_a_parked_step_a_yes_is_an_ordinary_message(console_shell, calls):
    assert await console_shell._answer_asks("yes, go on") is False
    assert calls == []


@pytest.mark.parametrize("sentence", ["ask me before step 3", "3. adımdan önce bana sor"])
async def test_ask_me_before_marks_that_step(console_shell, sentence):
    assert await console_shell._answer_asks(sentence) is True
    assert asks.wants_yes(console_shell.root_path, "stage:3", "3", False)
    assert not asks.wants_yes(console_shell.root_path, "stage:2", "2", False)


async def test_a_refusal_with_a_yes_word_is_not_a_yes(console_shell, calls):
    asks.park(console_shell.root_path, "stage:2")
    assert await console_shell._answer_asks("no, don't go on") is False
    assert await console_shell._answer_asks("hayır, devam etme") is False
    assert calls == []
