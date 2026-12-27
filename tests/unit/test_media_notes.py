# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Audio and video that a request mentions are named as not sent; nothing is read or attached."""

from anka.agent.documents import media_notes


def test_a_video_mention_is_named_as_not_sent(tmp_path):
    (tmp_path / "demo.mp4").write_bytes(b"\x00" * 10)
    notes = media_notes("@demo.mp4 what happens here?", tmp_path)
    assert len(notes) == 1 and "demo.mp4" in notes[0] and "not sent" in notes[0]


def test_each_audio_file_is_named_once(tmp_path):
    (tmp_path / "talk.mp3").write_bytes(b"x")
    notes = media_notes("@talk.mp3 and again @talk.mp3", tmp_path)
    assert len(notes) == 1


def test_a_missing_file_is_not_named(tmp_path):
    assert media_notes("@gone.mp4 please", tmp_path) == []


def test_a_text_or_picture_mention_is_left_to_the_others(tmp_path):
    (tmp_path / "notes.txt").write_text("hi", encoding="utf-8")
    assert media_notes("@notes.txt", tmp_path) == []


def test_a_name_outside_the_project_shows_only_the_file_name(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    (outside / "x.mp4").write_bytes(b"x")
    notes = media_notes(f"@{outside / 'x.mp4'}", project)
    assert len(notes) == 1 and "x.mp4" in notes[0]
    assert str(outside) not in notes[0]  # Only the name is shown, never the folder.
