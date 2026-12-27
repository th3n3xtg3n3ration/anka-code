# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences for jobs in the user's own cloud, and the near misses that must stay requests."""

import pytest

from anka.cli import plain_words


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("run this in my cloud: write a short note", ("cloud_run", "write a short note")),
        ("bunu bulutumda çalıştır: kısa bir not yaz", ("cloud_run", "kısa bir not yaz")),
        ("how are my cloud jobs?", ("cloud_jobs", "")),
        ("bulut işlerim ne durumda", ("cloud_jobs", "")),
        ("stop job 3", ("cloud_stop", "3")),
        ("3 numaralı işi durdur", ("cloud_stop", "3")),
        ("show the result of job 12", ("cloud_show", "12")),
        ("12 numaralı işin sonucunu göster", ("cloud_show", "12")),
        ("stop starting cloud jobs by yourself", ("cloud_ask", "")),
        ("bulut işlerini bana sormadan başlatma", ("cloud_ask", "")),
        ("use job 4 here", ("cloud_here", "4")),
        ("4 numaralı işi burada kullan", ("cloud_here", "4")),
    ],
)
def test_cloud_sentences_start_their_action(sentence, expected):
    assert plain_words.pick(sentence) == expected


@pytest.mark.parametrize(
    "sentence",
    [
        "stop job abc",  # not a number: a normal request
        "tell me what my cloud costs",
        "explain how jobs work in the cloud",
    ],
)
def test_near_misses_stay_requests(sentence):
    found = plain_words.pick(sentence)
    assert found is None or not found[0].startswith("cloud_")


def test_the_place_sentence_for_a_computer_is_unchanged():
    assert plain_words.pick("run this in the cloud: build it") == ("place_run", "build it")
