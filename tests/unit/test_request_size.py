# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A warning before a request that is a large part of the window; it cuts and asks nothing."""

from anka.cli import request_size


def test_a_short_request_gets_no_warning():
    assert request_size.warning("Add a total to cart.py", 8_000) is None


def test_a_request_of_half_the_window_is_named_with_its_size():
    text = "x" * (3 * 4_000)  # 4000 tokens, half of 8000
    line = request_size.warning(text, 8_000)
    assert line is not None and "4001 tokens" in line and "8000" in line


def test_just_under_half_gets_no_warning():
    text = "x" * (3 * 3_990)  # 3991 tokens, under half of 8000
    assert request_size.warning(text, 8_000) is None


def test_an_unknown_window_gets_no_warning():
    assert request_size.warning("x" * 100_000, 0) is None


def test_the_estimate_is_three_characters_to_a_token():
    assert request_size.estimate_tokens("") == 1
    assert request_size.estimate_tokens("x" * 9) == 4


def test_the_warning_is_a_plain_line_and_asks_nothing():
    line = request_size.warning("x" * 100_000, 8_000)
    assert "?" not in line and "\n" not in line
