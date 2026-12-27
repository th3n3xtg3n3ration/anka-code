# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences about voice: start and stop listening, read aloud on and off, stop reading."""

import pytest

from anka.cli.plain_words import pick


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("listen to me", ("voice_start", "")),
        ("I want to speak.", ("voice_start", "")),
        ("sesle yaz", ("voice_start", "")),
        ("beni dinle", ("voice_start", "")),
        ("stop listening", ("voice_stop", "")),
        ("dinlemeyi durdur", ("voice_stop", "")),
        ("read the answers aloud", ("voice_speak", "on")),
        ("cevapları sesli oku", ("voice_speak", "on")),
        ("don't read the answers aloud", ("voice_speak", "off")),
        ("stop reading", ("voice_hush", "")),
        ("okumayı kes", ("voice_hush", "")),
    ],
)
def test_plain_voice_sentences_run_their_command(sentence, expected):
    assert pick(sentence) == expected


@pytest.mark.parametrize(
    "sentence",
    [
        "write a program that listens to a port",
        "read the file aloud.txt",
        "read the answers aloud in the tests folder and fix them",
        "please explain how speech recognition works",
        "dinle bu kodu ve hataları bul",
    ],
)
def test_near_misses_stay_requests(sentence):
    assert pick(sentence) is None
