# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences about the chat: the same commands as the slash forms, and near misses stay requests."""

import pytest

from anka.cli import actions, plain_words

CHAT_NAMES = [
    ("summarize_from",),
    ("summarize_about",),
    ("save_chat",),
    ("open_chat",),
    ("copy_picture",),
    ("tidy_request",),
    ("diff_tool",),
]


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("Summarize from here", ("summarize_from", "")),
        ("buradan özetle", ("summarize_from", "")),
        ("Summarize from the request about login", ("summarize_about", "login")),
        ("login hakkındaki istekten özetle", ("summarize_about", "login")),
        ("Save this conversation to a file", ("save_chat", "")),
        ("bu konuşmayı dosyaya kaydet", ("save_chat", "")),
        ("open the conversation file notes.anka.json", ("open_chat", "notes.anka.json")),
        ("notes.anka.json konuşma dosyasını aç", ("open_chat", "notes.anka.json")),
        ("Copy the answer as a picture", ("copy_picture", "")),
        ("yanıtı resim olarak kopyala", ("copy_picture", "")),
        ("Tidy up my request", ("tidy_request", "")),
        ("isteğimi toparla", ("tidy_request", "")),
        ("Show the changes in my diff tool", ("diff_tool", "")),
        ("değişiklikleri diff aracımda göster", ("diff_tool", "")),
    ],
)
def test_the_plain_sentences_name_their_command(sentence, expected):
    assert plain_words.pick(sentence) == expected


@pytest.mark.parametrize(
    "sentence",
    [
        "summarize this bug report for me",  # Not the chat: a request about the project.
        "save the file as config.json",
        "open the conversation file ../../secret",  # Not a file name of ours.
        "open the conversation file $x.json",  # Not a file name of ours either.
        "tidy up my code in utils.py",
        "copy the answer to the clipboard as text",
        "show the changes in the diff of cart.py",
        "summarize from the bug in cart.py",  # Not about the chat: a request.
    ],
)
def test_near_misses_stay_normal_requests(sentence):
    found = plain_words.pick(sentence)
    assert found is None or found[0] not in {name for name, *_ in CHAT_NAMES}


@pytest.mark.parametrize(
    "name",
    [
        "summarize_from",
        "summarize_about",
        "save_chat",
        "open_chat",
        "copy_picture",
        "tidy_request",
        "diff_tool",
    ],
)
def test_each_chat_action_is_in_the_table(name):
    assert name in actions.ACTIONS
    assert actions.ACTIONS[name].command.startswith("/")


def test_a_sentence_about_the_chat_is_seen_at_all():
    assert plain_words.pick("Summarize from here") == ("summarize_from", "")


def test_the_summary_from_words_is_passed_on_as_from_words():
    assert actions.passed_on("summarize_about", "login") == "from login"
    assert actions.passed_on("summarize_from", "") == "from"
