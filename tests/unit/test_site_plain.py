# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The site check by plain sentences, in English and Turkish, and the near misses that are requests."""

import pytest

from anka.cli import actions
from anka.cli.commands import COMMANDS
from anka.cli.plain_words import pick

EXAMPLES = [
    ("test the site", ("site_check", "")),
    ("Test my site.", ("site_check", "")),
    ("press the buttons", ("site_check", "")),
    ("click the buttons on the site", ("site_check", "")),
    ("siteyi dene", ("site_check", "")),
    ("düğmelere bas dene", ("site_check", "")),
    ("start the site", ("site_start", "")),
    ("siteyi başlat", ("site_start", "")),
]
NOT_SENTENCES = [
    "test the code",  # A request to run the tests.
    "the site is slow, why?",
    "press the delete button in the app",  # Not the whole sentence, so it is a request.
    "siteyi tasarla",  # Design the site: a request.
]


@pytest.mark.parametrize("text, expected", EXAMPLES)
def test_a_plain_sentence_starts_the_site_check(text, expected):
    assert pick(text) == expected


@pytest.mark.parametrize("text", NOT_SENTENCES)
def test_a_request_about_code_is_not_taken_for_the_site_check(text):
    found = pick(text)
    assert found is None or found[0] not in {"site_check", "site_start"}


def test_the_sentences_name_actions_the_console_knows():
    for name in ("site_check", "site_start"):
        assert name in actions.ACTIONS
        assert actions.ACTIONS[name].command == "/check-site"
    assert any(command == "/check-site" for command in COMMANDS)
