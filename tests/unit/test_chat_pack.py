# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The context for another chat: no secrets, nothing the user hid, no file outside the project."""

from anka.conversation import chat_pack

FAKE = "not-a-real-key-0123456789"


def _project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "app.py").write_text("print('hi')\n", encoding="utf-8")
    return root


def test_request_answers_and_changed_files_are_packed(tmp_path):
    root = _project(tmp_path)
    pack = chat_pack.build(root, "fix the print", [("first", "done")], ["app.py"], [], {})
    assert "fix the print" in pack.text
    assert "> first" in pack.text and "done" in pack.text
    assert "## app.py" in pack.text and "print('hi')" in pack.text
    assert pack.files == ["app.py"] and pack.left_out == {}


def test_keys_from_the_environment_are_hidden_everywhere(tmp_path):
    root = _project(tmp_path)
    (root / "app.py").write_text(f"KEY = '{FAKE}'\n", encoding="utf-8")
    pack = chat_pack.build(
        root, f"use {FAKE}", [("q", f"answer {FAKE}")], ["app.py"], [], {"MY_API_KEY": FAKE}
    )
    assert FAKE not in pack.text
    assert pack.hidden >= 3


def test_hidden_and_secret_looking_files_are_left_out(tmp_path):
    root = _project(tmp_path)
    (root / "secret.py").write_text("x = 1\n", encoding="utf-8")
    (root / ".env").write_text("A=1\n", encoding="utf-8")
    (root / "image.bin").write_bytes(b"\x00\x01")
    pack = chat_pack.build(
        root, "r", [], ["secret.py", ".env", "image.bin", "missing.py"], ["secret.py"], {}
    )
    assert pack.files == []
    assert pack.left_out == {"private": 1, "sensitive": 1, "binary or missing": 2}
    assert "x = 1" not in pack.text and "A=1" not in pack.text


def test_a_path_outside_the_project_is_not_read(tmp_path):
    root = _project(tmp_path)
    (tmp_path / "outside.txt").write_text("not yours", encoding="utf-8")
    pack = chat_pack.build(root, "r", [], ["../outside.txt"], [], {})
    assert "not yours" not in pack.text
    assert pack.left_out == {"binary or missing": 1}


def test_the_size_of_the_files_is_limited(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setattr(chat_pack, "MAX_TOTAL_CHARS", 20)
    (root / "a.txt").write_text("a" * 15, encoding="utf-8")
    (root / "b.txt").write_text("b" * 15, encoding="utf-8")
    pack = chat_pack.build(root, "r", [], ["a.txt", "b.txt"], [], {})
    assert pack.files == ["a.txt"]
    assert pack.left_out == {"size": 1}
