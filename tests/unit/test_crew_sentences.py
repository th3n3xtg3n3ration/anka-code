# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Two kinds of sentence with "team" or "crew" in them must not catch each other: a crew run
(helper words) and the company's shared setup (plain words)."""

import pytest

from anka.cli import helper_words, plain_words

DIGEST = "a" * 64


@pytest.mark.parametrize(
    ("text", "aim"),
    [
        ("work on it as a team: check the cart", "check the cart"),
        ("work on this as a crew: check the cart", "check the cart"),
        ("do that as a team: check the cart", "check the cart"),
        ("bunu ekip olarak yapın: sepet toplamını kontrol et", "sepet toplamını kontrol et"),
        ("crew kur: sepeti kontrol et", "sepeti kontrol et"),
    ],
)
def test_a_crew_sentence_starts_a_crew(text, aim):
    assert helper_words.pick(text, []) == ("crew", aim)
    assert plain_words.pick(text) is None or plain_words.pick(text)[0] not in {
        "team_use",
        "team_accept",
        "team_show",
    }


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("use the shared setup at /tmp/shared", ("team_use", "/tmp/shared")),
        ("paylaşılan kurulumu /tmp/shared klasöründen kullan", ("team_use", "/tmp/shared")),
        (f"accept the shared changes {DIGEST}", ("team_accept", DIGEST)),
        (f"paylaşılan değişiklikleri {DIGEST} özetiyle kabul et", ("team_accept", DIGEST)),
        ("show the shared changes", ("team_show", "")),
        ("paylaşılan değişiklikleri göster", ("team_show", "")),
    ],
)
def test_a_company_sentence_is_the_shared_setup(text, expected):
    assert helper_words.pick(text, []) is None  # Not a crew run.
    assert plain_words.pick(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "work on it as a team",  # No aim after the colon.
        "crew kur",  # No aim.
        "use the team's setup",  # Not the shared setup.
    ],
)
def test_a_near_miss_is_a_normal_request(text):
    assert helper_words.pick(text, []) is None
    found = plain_words.pick(text)
    assert found is None or found[0] not in {"team_use", "team_accept", "team_show"}
