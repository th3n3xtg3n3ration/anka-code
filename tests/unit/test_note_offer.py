# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Offering a lasting wish of the user as a note for the project, after the turn."""

import asyncio

import pytest

from anka.agent import note_offer
from anka.agent.notes import Notes
from tests.scripted import ScriptedGateway, call
from tests.unit.test_console import console_shell  # noqa: F401

WISHES = [
    "Always use pytest for the tests.",
    "We use pytest here, not unittest.",
    "Not like that, we use the helper in utils.",
    "From now on, put the prices in cents.",
    "Bizde fiyatlar kuruş olarak tutulur.",
    "Bundan sonra testleri pytest ile çalıştır.",
    "Asla sepet toplamını float ile hesaplama.",
    "Bunu hatırla: testler pytest ile.",
    "Böyle yapma, bizde ayrı bir modül var.",
]
ORDINARY = [
    "Add a login page to the site.",
    "Fix the failing test in cart.py.",
    "Rename the variable x to total.",
    "Explain what this function does.",
    "Write a README for the project.",
    "Make the list sorted when it is shown.",
    "The cart total is wrong for empty carts; fix it.",
    "Run the tests and tell me the result.",
    "Please update the price label on the page.",
    "Sepet sayfasını düzelt.",
    "Bu fonksiyonu açıkla.",
    "Yeni bir test yaz ve çalıştır.",
    "Kullanıcı adı alanını ekle.",
    "Hatayı bul ve düzelt.",
    "README dosyasını güncelle.",
    "Lütfen dosyayı oku ve özetle.",
    "Ürün listesini fiyata göre sırala.",
    "Bu testin neden kırıldığını anlat.",
    "Login ekranına bir şifre sıfırlama bağlantısı koy.",
    "Veritabanı bağlantısını yeniden kur.",
    "Dosyayı sil, artık lazım değil.",
    "Add a button that always shows the total.",
    "Make the page never reload on submit.",
    "Show the number of items in the cart.",
    "Create a function that returns the tax.",
    "Please summarise the last change.",
    "Compare the two files and list the differences.",
    "Move the helper to a new module.",
    "Add logging to the parser.",
    "Konsoldaki uyarıyı kaldır.",
]


@pytest.mark.parametrize("sentence", WISHES)
def test_a_wish_is_found(sentence):
    assert note_offer.wish_in(sentence)


@pytest.mark.parametrize("sentence", ORDINARY)
def test_an_ordinary_request_offers_nothing(sentence):
    assert note_offer.wish_in(sentence) is None


def test_the_wish_is_the_sentence_that_holds_it():
    text = "Fix the cart. Bizde fiyatlar kuruş olarak tutulur. Thanks."
    assert note_offer.wish_in(text) == "Bizde fiyatlar kuruş olarak tutulur."


@pytest.mark.parametrize(
    ("reply", "note"),
    [
        ('{"note": "Tests run with pytest."}', "Tests run with pytest."),
        ('{"note": "A", "extra": "x"}', None),
        ("Tests run with pytest.", None),
        ('{"note": ""}', None),
        ('{"note": "%s"}' % ("x" * 300), None),
    ],
)
def test_only_the_form_is_taken(reply, note):
    assert note_offer.parse_reply(reply) == note


def test_a_bad_answer_keeps_the_sentence(monkeypatch):
    async def ask(system, text):
        return ("not a form", 0.0)

    assert asyncio.run(note_offer.distill("Always use pytest.", ask)) == "Always use pytest."


def test_a_failed_call_keeps_the_sentence():
    async def ask(system, text):
        raise RuntimeError("no model")

    assert asyncio.run(note_offer.distill("Always use pytest.", ask)) == "Always use pytest."


def test_a_changed_note_is_the_same_subject():
    assert note_offer.similar("Prices are kept in cents.", ["Prices are kept in lira."]) == (
        "Prices are kept in lira."
    )
    assert note_offer.similar("Tests run with pytest.", ["Build with make."]) is None
    assert note_offer.similar("Same note.", ["Same note."]) is None


@pytest.fixture
def home(tmp_path, monkeypatch):
    base = tmp_path / "home"
    base.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(base))
    return base


def test_do_not_ask_again_is_kept_for_this_project_only(tmp_path, home):
    one, two = tmp_path / "one", tmp_path / "two"
    one.mkdir()
    two.mkdir()
    note_offer.keep_never(one)
    assert note_offer.never_here(one)
    assert not note_offer.never_here(two)
    assert list(one.iterdir()) == []  # Nothing is written into the project.


def test_a_pending_wish_waits_for_the_next_look(tmp_path, home):
    note_offer.keep_pending(tmp_path, "Always use pytest.")
    assert note_offer.pending(tmp_path) == "Always use pytest."
    note_offer.keep_pending(tmp_path, None)
    assert note_offer.pending(tmp_path) is None


def _answer_with(monkeypatch, shell, answers, note):
    """The model's form-bound answer, and the user's answers to the questions, in order."""
    asked = []

    async def ask(system, text):
        return ('{"note": "%s"}' % note, 0.0)

    monkeypatch.setattr("anka.cli.shell.make_ask", lambda gateway, model: ask)

    async def choose(question, options, default="", **_kwargs):
        if "note" not in question and "Remember" not in question:
            return "yes"  # The edit itself is approved; only the note questions are counted.
        asked.append(question)
        return answers.pop(0) if answers else ""

    monkeypatch.setattr(shell.screen, "choose_async", choose)
    return asked


def _turn(shell, text):
    shell.state.mode = "auto"
    shell.agent.gateway = ScriptedGateway(call("write_file", path="b.txt", content="x\n"), "Done.")
    shell.run(text)


def test_a_correction_is_offered_and_yes_keeps_it(home, console_shell, monkeypatch):  # noqa: F811
    asked = _answer_with(monkeypatch, console_shell, ["yes"], "Tests run with pytest.")
    _turn(console_shell, "Always use pytest for the tests.")
    assert len(asked) == 1 and "Remember this for this project?" in asked[0]
    assert Notes(console_shell.root_path).all() == ["Tests run with pytest."]


def test_the_same_note_is_not_offered_twice(home, console_shell, monkeypatch):  # noqa: F811
    _answer_with(monkeypatch, console_shell, ["yes"], "Tests run with pytest.")
    _turn(console_shell, "Always use pytest for the tests.")
    asked = _answer_with(monkeypatch, console_shell, [], "Tests run with pytest.")
    _turn(console_shell, "Always use pytest for the tests.")
    assert asked == []


def test_no_is_the_default_and_keeps_nothing(home, console_shell, monkeypatch):  # noqa: F811
    asked = _answer_with(monkeypatch, console_shell, [""], "Tests run with pytest.")
    _turn(console_shell, "Always use pytest for the tests.")
    assert len(asked) == 1
    assert Notes(console_shell.root_path).all() == []


def test_do_not_ask_again_stops_the_offers(home, console_shell, monkeypatch):  # noqa: F811
    asked = _answer_with(monkeypatch, console_shell, ["never"], "Tests run with pytest.")
    _turn(console_shell, "Always use pytest for the tests.")
    assert note_offer.never_here(console_shell.root_path)
    assert len(asked) == 1


def test_an_ordinary_turn_asks_nothing(home, console_shell, monkeypatch):  # noqa: F811
    asked = _answer_with(monkeypatch, console_shell, [], "x")
    _turn(console_shell, "Add a login page to the site.")
    assert asked == []


def test_unattended_work_keeps_the_wish_for_the_next_look(home, console_shell, monkeypatch):  # noqa: F811
    asked = _answer_with(monkeypatch, console_shell, ["yes"], "Tests run with pytest.")
    # A timer's request is marked as automatic before the console runs it.
    console_shell._automatic.add("Always use pytest for the tests.")
    _turn(console_shell, "Always use pytest for the tests.")
    assert asked == []
    assert note_offer.pending(console_shell.root_path) == "Always use pytest for the tests."
    _turn(console_shell, "Add a login page to the site.")
    assert len(asked) == 1
    assert note_offer.pending(console_shell.root_path) is None


@pytest.mark.parametrize(
    "sentence",
    [
        "In this project, rename calc to total.",
        "Bizde hata var, bak.",
        "Bu her zaman böyle mi çalışır?",
        "Do we always use pytest?",
        "Bizde testler nasıl çalışır?",
    ],
)
def test_a_question_or_an_ordinary_word_offers_nothing(sentence):
    assert note_offer.wish_in(sentence) is None
