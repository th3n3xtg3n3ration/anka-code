# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain sentences about helpers become console actions without a model; near misses do not."""

import pytest

from anka.cli import helper_words, route

NAMES = ["reviewer", "okur"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("what are the helpers doing", ("agents", "")),
        ("yardımcılar ne yapıyor", ("agents", "")),
        ("stop helper 2", ("agents", "stop 2")),
        ("2. yardımcıyı durdur", ("agents", "stop 2")),
        ("stop the helpers", ("agents", "stop")),
        ("yardımcıları durdur", ("agents", "stop")),
        ("what does reviewer know about payments", ("helper", "reviewer find payments")),
        ("reviewer yardımcısı ödemeler hakkında ne biliyor?", ("helper", "reviewer find ödemeler")),
        ("what does reviewer know", ("helper", "reviewer page")),
        ("take this helper with me", ("helper", "reviewer export reviewer.anka-helper.json")),
        (
            "import this helper file reviewer.anka-helper.json",
            ("helper", "import reviewer.anka-helper.json"),
        ),
        ("import this helper file", ("helper", "import")),
    ],
)
def test_a_plain_sentence_is_its_console_action(text, expected):
    names = NAMES if expected[0] != "agents" else []
    if text.startswith("take"):
        names = ["reviewer"]
    assert helper_words.pick(text, names) == expected


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("what does the helper function do", NAMES),  # "helper" is not a name of one
        ("what does pricing know about payments", NAMES),  # no helper of that name
        ("stop helper 2 and fix the test", NAMES),  # more than a plain order
        ("stop the tests", NAMES),
        ("take this helper with me", []),  # no helper named and none to choose from
        ("yardımcı fonksiyonu ne yapıyor", NAMES),
        ("import the pandas library", NAMES),
        ("reviewer, what does the file do?", NAMES),
    ],
)
def test_a_near_miss_is_a_normal_request(text, names):
    assert helper_words.pick(text, names) is None


def test_a_route_of_a_plain_sentence_asks_no_model():
    class NoModel:
        async def execute_request(self, request):
            raise AssertionError("a plain sentence must not reach the model")

    import asyncio

    picked = asyncio.run(route.route(NoModel(), "any", "stop helper 2", helpers=lambda: NAMES))
    assert picked == ("agents", "stop 2")


def test_a_near_miss_still_reaches_the_model():
    class Says:
        async def execute_request(self, request):
            raise RuntimeError("the model was asked")

    import asyncio

    assert asyncio.run(route.route(Says(), "any", "stop the tests", helpers=lambda: NAMES)) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("stop helper 1", True),
        ("stop the helpers", True),
        ("what are the helpers doing", True),
        ("what does reviewer know about payments", False),  # the notes wait for the turn's end
        ("stop the tests", False),
    ],
)
def test_a_sentence_to_stop_or_see_helpers_is_carried_out_while_the_agent_works(text, expected):
    assert helper_words.beside(text) is expected
