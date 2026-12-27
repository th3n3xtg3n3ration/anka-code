# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The next-edit suggestion: limits, private files, hosted models and answers cut to one line."""

import pytest

from anka.agent import next_edit
from anka.agent.next_edit import clean, completion_text, is_private, prompt_for, suggest


def request(**changes):
    data = {
        "file": "a.py",
        "before": "x = ",
        "after": "",
        "recent": [],
        "model": "ollama/gemma3:4b",
    }
    data.update(changes)
    return clean(data)


def test_private_names_and_folders_are_never_sent():
    for name in [
        ".env",
        ".env.local",
        "keys/server.pem",
        "id_rsa",
        "config/secrets.py",
        "my_token.txt",
        ".anka/x.json",
        ".git/config",
    ]:
        assert is_private(name), name
    assert not is_private("app/main.py")


def test_a_private_file_is_refused_without_a_model_call(monkeypatch):
    monkeypatch.setattr(next_edit, "complete_once", lambda *a, **k: pytest.fail("called"))
    assert suggest(request(file=".env")) == ("", "a private file")


def test_a_hosted_model_is_refused_without_a_call(monkeypatch):
    monkeypatch.setattr(next_edit, "complete_once", lambda *a, **k: pytest.fail("called"))
    assert suggest(request(model="openrouter/some-model")) == ("", "not a model on this computer")


def test_the_request_is_cut_to_size():
    big = "x" * 9_000
    sent = clean(
        {"file": "a.py", "before": big, "after": big, "recent": ["e"] * 9, "model": "ollama/m"}
    )
    assert len(sent["before"]) == 4_000 and len(sent["after"]) == 1_500 and len(sent["recent"]) == 5


def test_a_request_that_is_not_an_object_is_refused():
    with pytest.raises(ValueError):
        clean(["not", "an", "object"])
    with pytest.raises(ValueError):
        clean({"recent": "not a list"})


def test_the_answer_is_one_short_block_without_fence_or_prose():
    assert completion_text("```python\n    return a + b\n```\n") == "    return a + b"
    assert completion_text("total += item\n\nWe are given a file") == "total += item"
    assert completion_text("   \n") == ""
    assert len(completion_text("y" * 900)) == 200


def test_a_suggestion_comes_from_the_local_model_only(monkeypatch):
    calls = []

    def fake(model, prompt, timeout, max_tokens=48):
        calls.append((model, timeout))
        return "    return a + b\n"

    monkeypatch.setattr(next_edit, "complete_once", fake)
    assert suggest(request()) == ("    return a + b", "")
    assert calls == [("ollama/gemma3:4b", 2.0)]


def test_no_answer_in_time_offers_nothing(monkeypatch):
    monkeypatch.setattr(next_edit, "complete_once", lambda *a, **k: "")
    assert suggest(request()) == ("", "no answer in time")


def test_the_prompt_marks_the_cursor_and_keeps_the_edits():
    text = prompt_for(request(before="def f():\n    return ", after="\n", recent=["renamed x"]))
    assert "<CURSOR>" in text and "- renamed x" in text
