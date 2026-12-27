# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences about sources, notes, rules and skills: what they mean, and what is no sentence."""

import pytest

from anka.cli import actions
from anka.cli.plain_words import pick

EXAMPLES = [
    ("add this folder /Users/me/docs", ("sources_add", "/Users/me/docs")),
    ("Add this folder as a source: ~/notes", ("sources_add", "~/notes")),
    ("add this page as a source https://example.org/a", ("sources_add", "https://example.org/a")),
    ("bu klasörü kaynak olarak ekle /tmp/x", ("sources_add", "/tmp/x")),
    (
        "bu sayfayı kaynak olarak ekle https://example.org/a",
        ("sources_add", "https://example.org/a"),
    ),
    ("search my sources for cart total", ("sources_find", "cart total")),
    ("kaynaklarımda ara: fiyat", ("sources_find", "fiyat")),
    ("search my sources", ("sources_list", "")),
    ("what do you remember about me?", ("memory_about", "")),
    ("benim hakkımda ne biliyorsun", ("memory_about", "")),
    ("forget that", ("memory_forget", "")),
    ("forget that: the old price", ("memory_forget", "the old price")),
    ("bunu unut", ("memory_forget", "")),
    ("remember this for all my projects: short answers", ("remember_all", "short answers")),
    ("bunu tüm projelerimde hatırla: kısa yaz", ("remember_all", "kısa yaz")),
    ("load the rule style-guide", ("rule", "style-guide")),
    ("stil-rehberi kuralını yükle", ("rule", "stil-rehberi")),
    ("add this skill /tmp/skill", ("skill_add", "/tmp/skill")),
    ("bu beceriyi ekle ~/skills/x", ("skill_add", "~/skills/x")),
    ("write a project overview", ("overview", "")),
    ("proje genel bakışı yaz", ("overview", "")),
    ("use the guidance at https://example.org/g", ("guidance_add", "https://example.org/g")),
    (
        "şu adresteki yönergeyi kullan https://example.org/g",
        ("guidance_add", "https://example.org/g"),
    ),
]

# Near misses: a normal request, which the model answers as before.
NEAR_MISSES = [
    "add a folder for tests",
    "add this folder to the project",
    "add this folder as a source",  # no path: the model asks, the console does not guess
    "add this page",
    "what do you know about Python?",
    "forget the password",
    "remember this",
    "load the rule",
    "load the rule two words",
    "search the web for cart",
    "bu klasörü temizle",
    "add this skill",
    "kaynaklarımda",
    "tarih-kuralını yükle",  # a rule name with a hyphen is one word; this sentence has none
    "I remember the cart bug from last week",
]


@pytest.mark.parametrize("text, expected", EXAMPLES)
def test_a_plain_sentence_means_its_command(text, expected):
    assert pick(text) == expected


@pytest.mark.parametrize("text", NEAR_MISSES)
def test_a_near_miss_is_a_normal_request(text):
    assert pick(text) is None


def test_every_picked_action_is_a_console_action():
    for _text, (name, _argument) in EXAMPLES:
        assert name in actions.ACTIONS, name


def test_the_actions_that_change_something_ask_first():
    assert actions.kind_of("remember_all")[0] == actions.ASK
    # Forgetting asks which note itself, unless the words name one; removal stays reversible.
    assert actions.kind_of("memory_forget")[0] == actions.SHOW
    assert actions.kind_of("remember_all")[0] == actions.ASK


def test_the_new_actions_are_not_named_to_the_model():
    offered = actions.offered()
    for name in ("sources_add", "memory_forget", "remember_all", "rule", "guidance_add"):
        assert name not in offered


def test_a_sentence_never_gets_a_path_that_is_not_a_path():
    assert pick("add this skill to the team") is None
    assert pick("add this folder for the report: /tmp") is None
