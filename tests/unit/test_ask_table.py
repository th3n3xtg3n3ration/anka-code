# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Which sentences start a parked step: only yes, go-on, the step's own words and number, and fillers.
Near misses, which all carry a yes word, must not start it and go to the model instead."""

import pytest

from anka.agent import asks

YES = [
    "yes, go on", "ok go on", "evet, devam et", "2. adımı yap, evet", "yes do step 2",
    "go on", "tamam", "devam et", "evet", "olur", "yes please", "lütfen devam et",
    "peki evet", "yes, step 2", "2 evet", "git", "continue", "proceed",
    "yes, please continue", "tamam, 2. adımı yap", "lütfen, evet, devam et",
    "2. adım evet lütfen", "ok, go on please",
]  # fmt: skip

MISSES = [
    "ok, but change X", "evet ama önce X'i değiştir", "yes, after you fix the test",
    "ok what does step 2 do?", "tamam mı bu adım?", "yes but step 3 first", "no, go on",
    "hayır devam et", "go on and fix the bug", "yes and also add tests", "evet, testi de yaz",
    "ok show me the diff", "yes, why?", "is step 2 safe? ok", "ne yapıyor bu adım? tamam",
    "explain step 2 and go on", "tamam, ama önce test et", "devam et ve README'yi güncelle",
    "yes, step 2 fails?", "okay why", "ok, what next", "yes I think so", "hmm go on",
    "evet peki neden?", "yes, step 3", "yes, do it differently", "ok, change the name too",
    "go on, but skip the tests",
]  # fmt: skip


@pytest.fixture
def parked(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    root = tmp_path / "project"
    root.mkdir()
    return root


def test_the_table_has_enough_sentences_of_each_kind():
    assert len(YES) >= 15 and len(MISSES) >= 25


@pytest.mark.parametrize("sentence", YES)
def test_a_yes_sentence_starts_the_parked_step(parked, sentence):
    asks.park(parked, "stage:2")
    assert asks.answer(parked, sentence) == "stage:2"
    assert asks.waiting(parked) is None


@pytest.mark.parametrize("sentence", MISSES)
def test_a_near_miss_does_not_start_the_step_and_stays_parked(parked, sentence):
    asks.park(parked, "stage:2")
    assert asks.answer(parked, sentence) is None
    assert asks.waiting(parked) == "stage:2"


def test_the_steps_title_is_allowed_with_its_number(parked):
    asks.park(parked, "stage:2", "Second")
    assert asks.answer(parked, "yes, the second step, go on") == "stage:2"


def test_a_title_is_not_a_way_around_the_rule(parked):
    asks.park(parked, "stage:2", "Second")
    assert asks.answer(parked, "yes, second, but skip the tests") is None
