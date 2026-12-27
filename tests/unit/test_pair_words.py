# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences that reach the outside-program pairing commands."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("let my watch app answer questions", ("pair_new", "watch")),
        ("pair a program called deck", ("pair_new", "deck")),
        ("deck programını eşleştir", ("pair_new", "deck")),
        ("which programs are paired?", ("pair_list", "")),
        ("remove the program deck", ("pair_remove", "deck")),
        ("stop the pairing", ("pair_stop", "")),
    ],
)
def test_plain_sentences_reach_the_pairing_commands(sentence, expected):
    from anka.cli.plain_words import pick

    assert pick(sentence) == expected
