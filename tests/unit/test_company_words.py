# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences for the audit log and the rules in use, in English and Turkish.

Who could abuse it: nobody gains by these; the risk is a near miss that starts a command, or a
sentence that is not a command at all but is taken for one. A whole sentence only.
"""

import pytest

from anka.cli import actions
from anka.cli.plain_words import pick

EXAMPLES = [
    ("show the audit log", ("audit", "")),
    ("check the audit log.", ("audit", "")),
    ("denetim kaydını göster", ("audit", "")),
    ("denetim kaydını kontrol et", ("audit", "")),
    ("which company rules apply", ("company", "")),
    ("which computer rules apply?", ("company", "")),
    ("show the company rules", ("company", "")),
    ("hangi şirket kuralları geçerli", ("company", "")),
    ("hangi kurallar geçerli", ("company", "")),
]

NEAR_MISSES = [
    "show the audit log of the cart page",
    "which rules apply to cart.py",
    "audit the cart code",
    "write a company newsletter",
    "şirket adını değiştir",
]


@pytest.mark.parametrize("text, expected", EXAMPLES)
def test_a_plain_sentence_means_its_command(text, expected):
    assert pick(text) == expected


@pytest.mark.parametrize("text", NEAR_MISSES)
def test_a_near_miss_is_a_normal_request(text):
    assert pick(text) is None


def test_the_sentences_name_console_actions_that_are_not_offered_to_the_model():
    for name in ("audit", "company"):
        assert name in actions.ACTIONS
        assert name not in actions.offered()
        assert actions.kind_of(name)[0] == actions.SHOW


def test_the_console_has_the_two_commands():
    from anka.cli import commands

    assert {"/audit", "/company"} <= set(commands.COMMANDS)
