# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A call a model writes as text with escaped quotes is still read; valid JSON is not changed."""

from anka.agent.engine import _text_calls_at

NAMES = ["edit_file", "read_file"]


def test_a_call_with_escaped_quotes_from_a_small_model_is_read():
    # The answer of hezarfen-llama3-2-16k on a small task, unchanged: the quotes around the value
    # are written as \" where JSON wants ".
    raw = '{"name":"edit_file","parameters":{"old_text":\\"def add(a, b):\\n    return a - b\\"}}'
    cut, calls = _text_calls_at(raw, NAMES, plain_json=True)
    assert cut == 0
    assert [(call["name"], call["arguments"]) for call in calls] == [
        ("edit_file", {"old_text": "def add(a, b):\n    return a - b"})
    ]


def test_valid_json_with_escaped_quotes_inside_a_value_is_unchanged():
    text = '{"name": "read_file", "arguments": {"path": "say \\"hi\\".txt"}}'
    _cut, calls = _text_calls_at(text, NAMES, plain_json=True)
    assert [call["arguments"] for call in calls] == [{"path": 'say "hi".txt'}]


def test_an_object_that_is_no_call_stays_no_call():
    _cut, calls = _text_calls_at('{"note": \\"maybe\\"}', NAMES, plain_json=True)
    assert calls == []
