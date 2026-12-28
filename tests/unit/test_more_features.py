# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Every command reaches a plain sentence, or has a reason it does not: the table of more_features."""

import asyncio
import sys
from pathlib import Path

import pytest

from anka.agent import vault
from anka.cli import actions, commands, language_offer
from anka.cli import more_features as mf
from anka.cli import shell as shell_module
from anka.cli.main import app as cli_app
from tests.scripted import ScriptedGateway
from tests.unit.test_say_it import asks, shell  # noqa: F401

SMALL = "qwen3:4b"


@pytest.fixture(autouse=True)
def no_language_offer(monkeypatch):
    """The offer to change the console's language is asked once, for a first Turkish sentence."""

    async def offer(_shell, _text):
        return None

    monkeypatch.setattr(language_offer, "offer", offer)


DATA = Path(__file__).resolve().parents[1] / "data" / "ordinary_requests.tsv"


def terminal_paths():
    """Every command of the terminal, by its words: `queue add`, `issue`."""
    found = []

    def walk(typer_app, prefix=""):
        for command in typer_app.registered_commands:
            found.append(prefix + (command.name or command.callback.__name__))
        for group in typer_app.registered_groups:
            walk(group.typer_instance, f"{prefix}{group.name} ")

    walk(cli_app)
    return found


def console_names():
    return sorted(set(commands.COMMANDS))


def reached_console():
    names = {action.command for action in actions.ACTIONS.values()}
    names |= {
        feature.command.split()[0] for feature in mf.FEATURES if feature.command.startswith("/")
    }
    return names


def test_every_terminal_command_is_a_row_an_action_or_has_a_reason():
    for path in terminal_paths():
        covered = (
            mf.terminal_row(path) is not None
            or mf.action_for(path, actions.ACTIONS) is not None
            or path in mf.EXCEPTIONS
        )
        assert covered, f"anka {path} is reached by no sentence and has no reason"


def test_every_console_command_is_a_row_an_action_or_has_a_reason():
    reached = reached_console()
    for name in console_names():
        assert name in reached or name in mf.EXCEPTIONS, f"{name} is reached by no sentence"


def test_an_exception_is_only_for_what_nothing_reaches():
    for path in mf.EXCEPTIONS:
        if path.startswith("/"):
            assert path not in reached_console(), path
        else:
            assert mf.terminal_row(path) is None, path
            assert mf.action_for(path, actions.ACTIONS) is None, path
    for path in mf.EXCEPTIONS:
        assert (
            path.startswith("/") or path in terminal_paths() or path.split()[0] in terminal_paths()
        )
    assert len(mf.EXCEPTIONS) <= 35


def test_every_row_is_one_kind_and_its_command_exists():
    names = set(commands.COMMANDS)
    paths = set(terminal_paths())
    keys = [feature.key for feature in mf.FEATURES]
    assert len(keys) == len(set(keys))
    assert len(mf.FEATURES) >= 30
    for feature in mf.FEATURES:
        assert feature.kind in mf.KINDS, feature.key
        if feature.command.startswith("/"):
            assert feature.command.split()[0] in names, feature.key
        else:
            assert feature.command.split()[0] == "anka", feature.key
            words = feature.command.split()[1:]
            head = [word for word in words if not word.startswith(("{", "-"))]
            assert " ".join(head).split(" ")[0] in {p.split()[0] for p in paths}, feature.key
        placeholders = {part[1:-1] for part in feature.command.split() if part.startswith("{")}
        assert placeholders <= set(feature.values), feature.key


@pytest.mark.parametrize("feature", mf.FEATURES, ids=lambda feature: feature.key)
def test_each_row_is_reached_by_its_sentences_in_both_languages(feature):
    english, turkish = feature.sentences
    for sentence in (english, turkish):
        found = mf.pick(sentence)
        assert found is not None and found[0].key == feature.key, sentence


def test_no_ordinary_request_starts_a_row():
    for line in DATA.read_text(encoding="utf-8").splitlines():
        text, _, expected = line.partition("\t")
        assert expected == "none"
        assert mf.pick(text) is None, text


def test_a_value_beginning_with_a_dash_is_refused():
    feature = mf.BY_KEY["queue_answer"]
    assert "dash" in mf.refusal(feature, {"number": "3", "text": "-y"})
    assert mf.refusal(feature, {"number": "3", "text": "yes"}) == ""


def test_the_argument_list_keeps_each_value_as_one_argument():
    feature = mf.BY_KEY["queue_answer"]
    assert mf.argv(feature, {"number": "3", "text": "yes please"}) == [
        "queue",
        "answer",
        "3",
        "yes please",
    ]
    assert mf.argv(mf.BY_KEY["versions"], {"file": "a b.md"}) == []


def test_a_key_in_a_sentence_is_seen_and_never_a_row():
    assert mf.typed_key("use sk-abcdefghijklmnop1234 for the api")
    assert not mf.typed_key("the ask-me question")


def test_the_second_question_is_not_asked_for_code_or_files():
    assert mf.asks_second("is anka healthy on this machine")
    assert not mf.asks_second("fix the bug in cart.py")
    assert not mf.asks_second("write a function that sums a list")
    assert not mf.asks_second("")


def test_the_closest_rows_share_a_word_with_the_sentence():
    rows = [feature.key for feature in mf.closest("show the older versions of my page")]
    assert rows[0] == "versions"
    assert mf.closest("completely unrelated sentence about cooking") == []


def test_the_answer_is_one_name_or_none():
    rows = mf.closest("is anka healthy on this machine")
    assert mf.parse("doctor", rows).key == "doctor"
    assert mf.parse('{"answer": "doctor"}', rows).key == "doctor"
    assert mf.parse("none", rows) is None
    assert mf.parse("versions", rows) is None
    assert mf.parse("doctor and more", rows) is None


def test_the_second_question_keeps_the_first_questions_prompt_short():
    rows = mf.closest("is anka healthy on this machine")
    assert len(mf.question_for(rows)) < 900
    assert mf.schema_for(rows)["properties"]["answer"]["enum"][-1] == "none"


def test_a_sentence_for_a_row_starts_it_only_with_its_yes(shell):  # noqa: F811
    shell.model_override = SMALL
    shell.questions.clear()
    shell.run("work on issue 12")
    assert shell.questions and shell.questions[0][0].startswith("Work on issue 12")
    assert shell.ran == []


def record_terminal(monkeypatch):
    """The terminal commands the console would run, as their arguments; nothing is started."""
    runs = []

    async def fake(self, feature, values):
        runs.append(mf.argv(feature, values))

    monkeypatch.setattr(shell_module.AnkaInteractiveShell, "_feature_terminal", fake)
    return runs


def test_no_does_nothing_and_yes_runs_the_terminal_command_once(shell, monkeypatch):  # noqa: F811
    runs = record_terminal(monkeypatch)
    shell.answer = ""  # No is the default: the console returns the empty answer.
    shell.run("work on issue 12")
    assert runs == [] and len(shell.questions) == 1
    shell.answer = "yes"
    shell.run("work on issue 12")
    assert runs == [["issue", "12"]]


def test_a_looks_row_runs_without_a_question(shell, monkeypatch):  # noqa: F811
    runs = record_terminal(monkeypatch)
    shell.run("ekranı aç, ben izleyeyim")
    assert runs == [["screen"]] and shell.questions == []
    shell.run("show my permission rules")
    assert runs[-1] == ["permissions", "list"] and shell.questions == []


def test_a_change_asks_even_in_auto_mode(shell, monkeypatch):  # noqa: F811
    shell.state.mode = "auto"
    runs = record_terminal(monkeypatch)
    shell.answer = ""
    shell.run("remove look 3")
    assert shell.questions and runs == []


def test_a_missing_value_is_asked_as_a_question(shell, monkeypatch):  # noqa: F811
    asked = []

    async def visible(prompt):
        asked.append(prompt)
        return "github"

    runs = record_terminal(monkeypatch)
    monkeypatch.setattr(shell, "_visible_line", visible, raising=False)
    shell.answer = "yes"
    shell.run("mcp sunucusuna giriş yap")
    assert asked == ["Which tool server name?"]
    assert runs == [["mcp", "login", "github"]]


def test_a_terminal_command_is_shown_line_by_line_and_a_failure_is_said(shell, monkeypatch):  # noqa: F811
    code = "import sys; print('first [line]'); print('second'); sys.exit(int(sys.argv[1]))"
    monkeypatch.setattr(shell_module, "anka_command", lambda *_: [sys.executable, "-c", code, "3"])
    lines = []
    monkeypatch.setattr(shell.console, "print", lambda line="", **_: lines.append(str(line)))
    asyncio.run(shell._feature_terminal(mf.BY_KEY["spec_list"], {}))
    assert lines[:2] == ["first [line]", "second"] and "error" in lines[2]


def test_stopping_ends_the_terminal_command(shell, monkeypatch, tmp_path):  # noqa: F811
    code = "import time; print('on', flush=True); time.sleep(60)"
    monkeypatch.setattr(shell_module, "anka_command", lambda *_: [sys.executable, "-c", code])
    children = []
    start = asyncio.create_subprocess_exec

    async def kept(*command, **options):
        children.append(await start(*command, **options))
        return children[-1]

    monkeypatch.setattr(shell_module.asyncio, "create_subprocess_exec", kept)

    async def go():
        work = asyncio.ensure_future(shell._feature_terminal(mf.BY_KEY["spec_list"], {}))
        while not children:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work

    asyncio.run(go())
    assert children[0].returncode is not None


def test_a_dash_value_from_the_sentence_runs_nothing(shell, monkeypatch):  # noqa: F811
    runs = record_terminal(monkeypatch)
    shell.answer = "yes"
    shell.run("3 numaralı kuyruk işine -x diye cevap ver")
    assert runs == [] and shell.questions == []


def test_a_key_is_typed_in_the_hidden_prompt_and_never_sent(shell, monkeypatch):  # noqa: F811
    saved = []
    monkeypatch.setattr(vault, "save", lambda name, value: saved.append((name, value)))

    async def hidden(prompt):
        return "the-hidden-value"

    async def visible(prompt):
        return "OPENROUTER"

    monkeypatch.setattr(shell, "_hidden_line", hidden, raising=False)
    monkeypatch.setattr(shell, "_visible_line", visible, raising=False)
    shell.run("bir anahtar kaydet")
    assert saved == [("OPENROUTER", "the-hidden-value")]


def test_a_key_in_a_sentence_reaches_the_model_only_after_a_yes(shell):  # noqa: F811
    shell.answer = ""
    shell.model_override = SMALL
    shell.agent.gateway = ScriptedGateway("should not be asked")
    shell.run("save this key sk-abcdefghijklmnop1234 for me")
    assert shell.agent.gateway.requests == [] and shell.ran == []
    assert "secret key" in shell.questions[0][0]
    assert "sk-abcdefghijklmnop1234" in shell.screen.buffer.text  # What was typed is not lost.


def test_a_chat_or_queued_sentence_starts_no_row(shell, monkeypatch):  # noqa: F811
    shell.agent.gateway = ScriptedGateway("Sure.")  # The normal turn of the chat, not a command.
    shell.answer = "yes"
    text = "show my permission rules"
    shell._automatic.add(text)
    runs = record_terminal(monkeypatch)
    shell.run(text)
    assert runs == [] and shell.questions == []


def test_the_second_question_picks_a_row_for_a_sentence_the_first_does_not_know(shell, monkeypatch):  # noqa: F811
    shell.model_override = SMALL
    shell.agent.gateway = ScriptedGateway("none", "doctor")
    ran = []

    async def doctor(argument):
        ran.append(argument)

    monkeypatch.setitem(shell.handlers, "/doctor", doctor)
    shell.run("is anka healthy on this machine")
    assert ran == [""]


def test_the_second_question_is_not_asked_for_code(shell):  # noqa: F811
    shell.model_override = SMALL
    shell.agent.gateway = ScriptedGateway("none", "doctor")
    shell.run("fix the bug in cart.py")
    assert not any("Which command of Anka" in r.system_prompt for r in shell.agent.gateway.requests)


def test_a_key_is_kept_out_of_the_history_file(tmp_path):
    from anka.cli.typed_key import KeylessHistory

    history = KeylessHistory(str(tmp_path / "history"))
    history.append_string("fix the cart")
    history.append_string("use AIza" + "b" * 35)
    text = (tmp_path / "history").read_text(encoding="utf-8")
    assert "fix the cart" in text and "AIza" not in text


def test_words_that_say_nothing_ask_no_second_question():
    assert mf.closest("what is this about") == []
    assert mf.closest("show me again with that") == []
