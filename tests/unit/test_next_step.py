# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The next step after an answer: plain facts only, one label on the turn's line, Tab takes it."""

from types import SimpleNamespace

from anka.cli import next_step
from anka.cli.config.manager import AnkaCLIConfig
from anka.cli.shell import AnkaInteractiveShell
from anka.protocols.messages import AnkaMessage, MessageRole


def test_changed_files_without_tests_offer_the_tests():
    label, request = next_step.pick(True, False, "Done.", auto_commit=True)
    assert label == "run the tests" and "tests" in request


def test_tests_done_and_no_auto_commit_offers_a_commit_message():
    label, request = next_step.pick(True, True, "Done.", auto_commit=False)
    assert label == "write the commit message" and "commit message" in request


def test_nothing_changed_offers_nothing():
    assert next_step.pick(False, False, "Done.", auto_commit=False) is None


def test_an_answer_that_asks_the_user_offers_nothing():
    assert next_step.pick(True, False, "Which file do you mean?", auto_commit=False) is None


def test_everything_done_offers_nothing():
    assert next_step.pick(True, True, "Done.", auto_commit=True) is None


def test_the_setting_is_on_by_default():
    assert AnkaCLIConfig().suggest_next is True


class Box:
    def __init__(self):
        self.text = None

    def put_in_box(self, text):
        self.text = text


def stub(enabled=True, private=None, auto_commit=False, answer="Done."):
    """The real step methods on a stand-in with the settings and the last answer they read."""
    messages = [AnkaMessage(MessageRole.ASSISTANT, answer)] if answer is not None else []
    return SimpleNamespace(
        cfg=SimpleNamespace(suggest_next=enabled, git=SimpleNamespace(auto_commit=auto_commit)),
        agent=SimpleNamespace(private=private, messages=messages),
        screen=Box(),
        _next_step=None,
        _work=None,
        _offered=None,
        _to_send=None,
        _attach_output=lambda: False,
        _commits_here=lambda: auto_commit,
    )


def test_the_turn_line_names_the_step_and_tab_puts_its_request_in_the_box():
    shell = stub()
    pick = AnkaInteractiveShell._pick_step(shell, True, False)
    assert pick[0] == "run the tests"
    assert AnkaInteractiveShell._take_offer(shell) is True
    assert "tests" in shell.screen.text
    assert AnkaInteractiveShell._take_offer(shell) is False


def test_the_setting_off_offers_nothing():
    shell = stub(enabled=False)
    assert AnkaInteractiveShell._pick_step(shell, True, False) is None
    assert shell._next_step is None


def test_a_private_conversation_offers_nothing():
    shell = stub(private=object())
    assert AnkaInteractiveShell._pick_step(shell, True, False) is None
    assert shell._next_step is None


def test_a_question_as_the_last_answer_offers_nothing():
    shell = stub(answer="Shall I go on?")
    assert AnkaInteractiveShell._pick_step(shell, True, False) is None


def test_a_new_turn_without_a_step_clears_the_old_one():
    shell = stub()
    shell._next_step = "old"
    assert AnkaInteractiveShell._pick_step(shell, False, False) is None
    assert shell._next_step is None


def test_the_turn_line_shows_the_step_after_the_changed_files(monkeypatch):
    from io import StringIO

    from rich.console import Console

    from anka.cli.ui.agent_view import AgentView

    out = StringIO()
    view = AgentView(Console(file=out, width=200, color_system=None), SimpleNamespace())
    view.turn_files = {"made.txt": (1, 0, False)}
    view.pick_step = lambda changed, tested: (
        ("run the tests", "Run the tests.") if changed else None
    )
    view._summary()
    line = out.getvalue()
    assert "made.txt +1 -0 · Tab: run the tests · " in line  # The step sits on the turn's line.
    view.pick_step = None
    out.truncate(0)
    out.seek(0)
    view._summary()
    assert "Tab:" not in out.getvalue()
