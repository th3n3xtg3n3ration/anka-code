# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Everyday sentences: they reach their console command with no model; a work request stays one."""

import asyncio

import pytest

from anka.cli import actions, commands, everyday_words
from anka.cli.plain_words import beside, pick, pick_parts

# Each action with the everyday sentences that mean it: Turkish with its letters, Turkish typed
# without them, and English, as people type them.
POSITIVES = [
    (
        ("commit", ""),
        [
            "Bu değişikliği kaydet",
            "degisiklikleri kaydet",
            "değişiklikleri commit et",
            "bunu commit et",
            "save this change",
            "save my changes",
            "commit this",
            "commit these changes",
        ],
    ),
    (
        ("pr", ""),
        [
            "pull request aç",
            "pull request ac",
            "bir pull request aç",
            "open a pull request",
            "create a PR",
            "can you open a pull request",
        ],
    ),
    (
        ("phone", ""),
        [
            "Bunu telefonumdan nasıl görebilirim?",
            "bunu telefonumdan nasil gorebilirim",
            "telefonumdan nasıl görebilirim",
            "how do I see this on my phone",
            "how can I see this on my phone?",
            "show this on my phone",
        ],
    ),
    (
        ("usage", ""),
        [
            "Ne kadar harcadım?",
            "ne kadar harcadim",
            "bu ne kadara mal oldu",
            "how much did this cost",
            "how much did this cost?",
            "how much have I spent",
        ],
    ),
    (
        ("stop_all", ""),
        [
            "Her şeyi durdur",
            "her seyi durdur",
            "hepsini durdur",
            "bütün işleri durdur",
            "stop everything",
            "stop it all",
            "stop all work",
        ],
    ),
    (
        ("model", ""),
        [
            "Modeli değiştir",
            "modeli degistir",
            "model değiştir",
            "change the model",
            "switch model",
            "use another model",
        ],
    ),
    (
        ("language", "tr"),
        [
            "Dili Türkçe yap",
            "dili turkce yap",
            "Türkçeye geç",
            "switch to Turkish",
            "set the language to Turkish",
        ],
    ),
    (
        ("language", "en"),
        [
            "Dili İngilizce yap",
            "dili ingilizce yap",
            "switch to English",
            "set the language to English",
            "use English",
            "change the language to English",
        ],
    ),
    (
        ("undo", ""),
        [
            "geri al",
            "Son yaptığını geri al",
            "son yaptigini geri al",
            "take it back",
            "take that back",
            "undo that",
            "undo the last change",
            "Az önceki değişikliği geri al",
            "az önce yaptığını geri al",
            "demin yaptığını geri al",
            "undo your last change",
            "put it back how it was",
            "put it back the way it was",
        ],
    ),
    (
        ("diff", ""),
        [
            "Ne değiştirdin?",
            "ne degistirdin",
            "neler değişti",
            "what did you change",
            "what changed",
            "show me the changes",
        ],
    ),
    (
        ("test", ""),
        [
            "testleri çalıştır",
            "testleri calistir",
            "testleri çalıştırır mısın",
            "run the tests",
            "run tests",
            "can you run the tests",
        ],
    ),
    (
        ("away", ""),
        [
            "Ne kaçırdım?",
            "ne kacirdim",
            "ben yokken ne oldu",
            "what did I miss",
            "what did i miss?",
            "what happened while I was away",
            "catch me up",
        ],
    ),
    (
        ("status", ""),
        [
            "hangi modeli kullanıyorum",
            "which model am I using",
            "which model is this?",
        ],
    ),
]

# Everyday coding work, and the nearby sentences: none is a command, each goes to the model.
NEGATIVES = [
    # Saving and committing, with more to do than the command.
    "save this change to the file config.py",
    "commit message formatını düzelt",
    "commit the change and push it to main",
    "commit my changes after the tests pass",
    "save the changes to the cart total function",
    "bu değişikliği config.py dosyasına kaydet",
    "değişiklikleri kaydet ve push et",
    "değişiklikleri commit et ve ana dala gönder",
    "bu değişikliği geri al ve testleri çalıştır",
    "rename the commit function",
    "fix the commit message generator",
    "save this file as config.py",
    # Pull requests as a subject of the work.
    "open a pull request template file for editing",
    "pull request review comments show the wrong line",
    "pull request için açıklama yaz",
    # Phones, pages and costs as parts of the program.
    "make a page that shows how much it costs",
    "make a page for my phone with big buttons",
    "add a cost column to the invoice table",
    "how much does the shipping cost in the code",
    "how much did the test suite take",
    "what does it cost to run the tests",
    "fix the phone number validation",
    "bunu telefonumdan kaydet",
    "telefonumda görünen sayfayı düzelt",
    "telefonumdan giriş yapmayı düzelt",
    "ne kadar harcadım diye bir sayfa yap",
    "sepet toplamı ne kadar tutuyor kodda",
    "bu fiyatın toplamı ne kadar olmalı",
    # Stop words inside a real sentence.
    "stop everything from the file except the header",
    "stop all timers in the cart page code",
    "stop all tests from running in CI",
    "her şeyi sil ve yeniden başlat",
    "bu fonksiyonda her şeyi durdur",
    "hepsini durdurup yeniden yaz",
    # Language, as a subject of the code.
    "fix the language switch",
    "change the language of the error message",
    "switch to English variable names in the parser",
    "switch to the new API version",
    "change the language file to add Turkish",
    "add Turkish translations to the language file",
    "translate the README to Turkish",
    "use English in the error messages",
    "dili ingilizce değiştirmenin hatasını düzelt",
    "Türkçe çeviri dosyasını düzelt",
    "dili Türkçe yapan kodu incele",
    # Undo as a feature.
    "undo the last commit",
    "undo the change in the cart page",
    "add an undo button to the editor",
    "take back the discount in config.py",
    "undo stack for the editor is broken",
    "geri al düğmesini ekle",
    "geri alma özelliği ekle",
    "son commit'i geri al",
    "undo the last migration",
    "undo your last commit",
    "put it back in the config file",
    "az önceki migration'ı geri al",
    # What changed, in a file or a release.
    "what changed in cart.py",
    "what did you change in the cart code",
    "ne değiştirdin cart.py içinde",
    "neyi değiştirdiğini kodda bul",
    # Tests as work.
    "run the tests and fix the failures",
    "write tests for the cart discount",
    "run the tests in the sandbox with pytest -k cart",
    "the tests are slow, make them faster",
    "run the migration tests against staging",
    "run the linter and the tests",
    "test the login form with an empty password",
    "testleri çalıştır ve hataları düzelt",
    "testleri yaz",
    "testleri hızlandır",
    # Missed things and model names in the code.
    "what did I miss in the tests",
    "what happened to the database migration",
    "catch me up on the cart bug",
    "change the model name in config.py",
    "switch model to the tokenizer in the file",
    "change the model field in the form",
    "which model is best for Python code",
    "use another model for the classifier and retrain it",
    "modeli config dosyasında değiştir",
    "modeli kodda değiştir",
    "ben yokken kodu bozan ne oldu",
]

# Two wishes in one sentence, each known by itself: both run. A half that is a work request: none.
TWO_WISHES = [
    ("How much did this cost? Then stop everything.", [("usage", ""), ("stop_all", "")]),
    ("Ne kadar harcadım? Sonra her şeyi durdur.", [("usage", ""), ("stop_all", "")]),
    ("commit this. then what did you change", [("commit", ""), ("diff", "")]),
]
WISH_NOT_KNOWN = [
    "How much did this cost? Then fix the cart total.",
    "fix the cart. Then stop everything.",
    "save this change to the file config.py and then stop everything",
    "Ne kadar harcadım? Sonra config.py'yi düzelt.",
]


@pytest.mark.parametrize(("expected", "sentences"), POSITIVES)
def test_an_everyday_sentence_names_its_command(expected, sentences):
    for sentence in sentences:
        assert pick(sentence) == expected, sentence


@pytest.mark.parametrize("sentence", NEGATIVES)
def test_a_work_request_stays_a_request(sentence):
    assert pick(sentence) is None
    assert pick_parts(sentence) is None


def test_there_are_enough_negative_examples():
    assert len(NEGATIVES) >= 60


def test_every_everyday_sentence_has_a_known_action():
    for (name, _argument), _sentences in POSITIVES:
        assert name in actions.ACTIONS, name


def test_every_everyday_action_is_in_the_command_list():
    for name in {found[0] for found in everyday_words.EXACT.values()}:
        assert actions.ACTIONS[name].command in commands.COMMANDS or name == "stop_all"


def test_stop_everything_is_a_command_that_runs_while_work_goes_on():
    command = commands.resolve_command("/stop-all")
    assert command is not None and command.anytime


@pytest.mark.parametrize(("sentence", "expected"), TWO_WISHES)
def test_two_known_wishes_both_run(sentence, expected):
    assert pick_parts(sentence) == expected


@pytest.mark.parametrize("sentence", WISH_NOT_KNOWN)
def test_a_wish_that_is_not_known_keeps_the_whole_as_a_request(sentence):
    assert pick_parts(sentence) is None


def test_an_answer_is_given_while_the_work_goes_on():
    assert beside("Ne kadar harcadım?")
    assert beside("what changed")
    assert beside("stop everything")
    assert beside("How much did this cost? Then stop everything.")


@pytest.mark.parametrize(
    "sentence",
    ["run the tests", "commit this", "Modeli değiştir", "fix the cart. Then stop everything."],
)
def test_a_request_or_a_change_is_not_answered_at_once(sentence):
    assert not beside(sentence)


def test_the_polite_word_at_the_end_changes_nothing():
    assert pick("stop everything please") == ("stop_all", "")
    assert pick("Her şeyi durdur lütfen") == ("stop_all", "")


# The console itself: the fixture of the say-it tests, with the real stop command.
from types import SimpleNamespace  # noqa: E402

from anka.cli import shell as shell_module  # noqa: E402
from anka.gateway.ledger import Spending  # noqa: E402
from tests.unit.test_say_it import shell  # noqa: E402,F401


def test_stop_everything_with_nothing_running_says_so_and_names_what_it_cannot_stop(shell):  # noqa: F811
    out = shell.run("stop everything")
    assert "Nothing was running." in out
    assert "/place cloud stop NUMBER" not in out  # No such job: nothing to name.
    assert shell.ran == []


def test_two_wishes_both_run_in_order(shell):  # noqa: F811
    out = shell.run("How much did this cost? Then stop everything.")
    assert shell.ran == [("/usage", "")]
    assert "Nothing was running." in out


def test_a_wish_that_is_not_known_keeps_the_whole_for_the_model(shell, monkeypatch):  # noqa: F811
    # The whole sentence is a request: the known half does not run on its own.
    asked = []

    async def run_agent(request, typed=""):
        asked.append(request)

    monkeypatch.setattr(shell, "_run_agent", run_agent)
    shell.run("How much did this cost? Then fix the cart total.")
    assert asked == ["How much did this cost? Then fix the cart total."]
    assert shell.ran == []


def test_the_cost_line_of_a_model_on_this_computer_says_it_is_free(shell, monkeypatch):  # noqa: F811
    monkeypatch.setattr(shell, "_model_name", lambda: "ollama/hezarfen-qwen3-4b:latest")
    monkeypatch.setattr(
        shell_module.ledger,
        "overview",
        lambda day: SimpleNamespace(days={}, total=Spending(), project=Spending()),
    )
    shell.screen.state.cost_usd = 0.0
    import asyncio

    asyncio.run(shell._command_usage(""))
    out = shell.console.file.getvalue()
    session = next(line for line in out.splitlines() if "This sess" in line)
    assert "free: it runs on this computer" in session
    assert "$0.0000" not in session  # The month and the totals keep their figures.


def test_a_known_answer_is_handed_on_at_once_while_the_work_goes_on(shell, monkeypatch):  # noqa: F811
    # While the agent works, the cost is answered beside the work, not queued behind it.
    seen = []

    async def beside(text):
        seen.append(text)

    monkeypatch.setattr(shell, "_handle_beside", beside)

    async def go():
        shell._work = SimpleNamespace(done=lambda: False)
        shell._submitted("How much did this cost?")
        await asyncio.sleep(0)

    asyncio.run(go())
    assert seen == ["How much did this cost?"]
