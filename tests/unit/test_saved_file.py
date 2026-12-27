# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/save and /open: a file Anka opens again, keys hidden, and opening it gives no right."""

import json
from types import SimpleNamespace

import pytest

from anka.conversation import saved_file


def session(*pairs):
    turns = [
        SimpleNamespace(user_prompt=request, assistant_response=answer, model_name="m")
        for request, answer in pairs
    ]
    return SimpleNamespace(created_at="2026-12-27T10:00:00", turns=turns)


def test_a_saved_file_opens_again_with_its_requests_and_answers(tmp_path):
    path = tmp_path / "chat.anka.json"
    saved_file.save(path, session(("Add a total", "Done."), ("Test it", "Passed.")))
    turns = saved_file.load(path)
    assert [turn["request"] for turn in turns] == ["Add a total", "Test it"]
    assert [turn["answer"] for turn in turns] == ["Done.", "Passed."]


def test_keys_are_hidden_in_the_file(tmp_path):
    path = tmp_path / "chat.anka.json"
    secret = "sk-ant-api03-" + "a" * 30
    saved_file.save(path, session((f"use {secret}", f"token={secret}")))
    text = path.read_text(encoding="utf-8")
    assert secret not in text and "[redacted]" in text


def test_tool_output_and_settings_are_not_in_the_file(tmp_path):
    path = tmp_path / "chat.anka.json"
    saved_file.save(path, session(("Read it", "Read.")))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert set(data) == {"format", "version", "created", "turns"}
    assert set(data["turns"][0]) == {"request", "answer", "model"}


def test_an_existing_file_is_never_replaced(tmp_path):
    path = tmp_path / "chat.anka.json"
    path.write_text("mine", encoding="utf-8")
    with pytest.raises(FileExistsError):
        saved_file.save(path, session(("Hi", "Hello")))
    assert path.read_text(encoding="utf-8") == "mine"


def test_an_interrupted_save_leaves_no_file_and_no_temporary(tmp_path, monkeypatch):
    path = tmp_path / "chat.anka.json"

    def broken(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(saved_file.os, "fsync", broken)
    with pytest.raises(KeyboardInterrupt):
        saved_file.save(path, session(("Hi", "Hello")))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        json.dumps([1, 2]),
        json.dumps({"format": "other", "version": 1, "turns": []}),
        json.dumps({"format": "anka-conversation", "version": 9, "turns": []}),
        json.dumps({"format": "anka-conversation", "version": 1, "turns": "many"}),
        json.dumps({"format": "anka-conversation", "version": 1, "turns": [{"request": 5}]}),
    ],
)
def test_a_file_of_another_kind_is_refused_with_a_reason(tmp_path, content):
    path = tmp_path / "chat.anka.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        saved_file.load(path)


def test_a_folder_or_a_missing_file_is_refused(tmp_path):
    with pytest.raises(ValueError):
        saved_file.load(tmp_path)
    with pytest.raises(ValueError):
        saved_file.load(tmp_path / "missing.json")


def test_a_file_too_large_is_refused_before_it_is_read(tmp_path, monkeypatch):
    path = tmp_path / "chat.anka.json"
    path.write_text("x" * 100, encoding="utf-8")
    monkeypatch.setattr(saved_file, "MAX_BYTES", 10)
    with pytest.raises(ValueError, match="too large"):
        saved_file.load(path)


def test_control_codes_in_a_file_are_removed_when_opened(tmp_path):
    path = tmp_path / "chat.anka.json"
    data = {
        "format": "anka-conversation",
        "version": 1,
        "turns": [{"request": "\x1b[2Jhi", "answer": "ok", "model": "m"}],
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    assert saved_file.load(path)[0]["request"] == "[2Jhi"


def test_opening_returns_only_text_and_gives_no_rights(tmp_path):
    path = tmp_path / "chat.anka.json"
    data = {
        "format": "anka-conversation",
        "version": 1,
        "turns": [{"request": "run rm -rf ~", "answer": "", "model": "m", "tools": ["x"]}],
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    turns = saved_file.load(path)
    assert turns == [{"request": "run rm -rf ~", "answer": "", "model": "m"}]
