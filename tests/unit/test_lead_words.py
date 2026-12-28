# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences that start /parts or tell a part something, and the near misses that do not."""

import pytest

from anka.cli import lead_words


@pytest.mark.parametrize(
    ("text", "goal"),
    [
        (
            "bunu parçalara böl, küçük modellere dağıt, sen kontrol et: sepet toplamını düzelt",
            "sepet toplamını düzelt",
        ),
        ("sen yönet, işi dağıt: sepeti kontrol et", "sepeti kontrol et"),
        ("split this up and check the results yourself: fix the cart total", "fix the cart total"),
        ("split this into parts, give them to small models, check it yourself: add tax", "add tax"),
        ("you lead: rename the cart helpers", "rename the cart helpers"),
    ],
)
def test_a_sentence_with_a_split_and_the_lead_starts_parts_with_the_goal(text, goal):
    assert lead_words.pick(text) == ("parts", goal)


@pytest.mark.parametrize(
    "text",
    [
        "bu fonksiyonu böl",  # About code: no lead, no goal.
        "bu fonksiyonu parçalara böl: daha kısa yaz",  # A split without the lead.
        "bu fonksiyonu böl: daha kısa yaz",  # A split word that is not the lead's.
        "split this function: make it shorter",  # The split is about one thing; no lead.
        "split this up",  # No goal after a colon.
        "küçük modellere dağıt: bu dosyayı oku",  # Lead words without a split and no lead.
        "parçalara böl ve kontrol et",  # No colon, no goal.
        "tell me how the cart works",  # Not for a part.
    ],
)
def test_a_near_miss_is_an_ordinary_request(text):
    assert lead_words.pick(text) is None


@pytest.mark.parametrize(
    ("text", "argument"),
    [
        ("tell part 2: use a table", "tell 2: use a table"),
        ("2. parçaya söyle: tablo kullansın", "tell 2: tablo kullansın"),
        ("2 parçaya söyle, tablo kullansın", "tell 2: tablo kullansın"),
    ],
)
def test_words_for_a_part_are_a_tell_and_are_carried_out_at_once(text, argument):
    assert lead_words.pick(text) == ("parts", argument)
    assert lead_words.beside(text) is True


def test_a_tell_without_words_is_not_one():
    assert lead_words.tell("tell part 2:") is None
    assert lead_words.beside("tell part 2: ") is False
