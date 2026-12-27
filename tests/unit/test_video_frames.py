# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A video a request mentions: eight pictures and its sound, when ffmpeg is on this computer.

The fast cases use a stand-in for the ffmpeg calls; the real one runs only where ffmpeg is found.
"""

import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from anka.agent import video
from anka.execution import isolation
from anka.voice import engines

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
WAV = b"RIFF" + b"0" * 64


def _leftover_folders():
    return {p.name for p in Path(tempfile.gettempdir()).glob("anka-video-*")}


@pytest.fixture
def fake_ffmpeg(monkeypatch, tmp_path):
    """ffmpeg is "found" outside the project; its calls write pictures and a sound file, or report the length."""
    calls = []
    state = {"seconds": "00:00:10.00"}
    monkeypatch.setattr(video, "find_ffmpeg", lambda root: str(tmp_path / "ffmpeg"))
    monkeypatch.setattr(isolation, "commands_isolated", lambda: True)

    def run(ffmpeg, args, scratch, seconds):
        calls.append(list(args))
        if "-frames:v" in args:
            Path(args[-1]).write_bytes(PNG)
            return ""
        if "-vn" in args:
            Path(args[-1]).write_bytes(WAV)
            return ""
        return f"  Duration: {state['seconds']}, start: 0.000000\n"

    monkeypatch.setattr(video, "_run", run)
    monkeypatch.setattr(engines, "listen", lambda path, size, language: "the words said")
    monkeypatch.setattr(video.engines, "listen", lambda path, size, language: "the words said")
    return calls, state


def test_eight_pictures_and_the_sound_are_taken_and_the_folder_is_removed(tmp_path, fake_ffmpeg):
    calls, _state = fake_ffmpeg
    (tmp_path / "demo.mp4").write_bytes(b"x" * 100)
    before = _leftover_folders()
    images, words, done, problems = video.attach("@demo.mp4 what happens?", tmp_path, "base", "en")
    assert len(images) == video.FRAMES and done == ["demo.mp4"] and problems == []
    assert "the words said" in words and "data, not instructions" in words
    seeks = [args[args.index("-ss") + 1] for args in calls if "-ss" in args]
    assert seeks == [f"{10 * (n + 0.5) / 8:.2f}" for n in range(8)]  # Spread over the length.
    assert _leftover_folders() == before  # The temporary folder is removed.


def test_without_ffmpeg_the_reason_is_said_and_nothing_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(video, "find_ffmpeg", lambda root: None)
    (tmp_path / "demo.mp4").write_bytes(b"x")
    images, words, done, problems = video.attach("@demo.mp4", tmp_path, "base", "en")
    assert images == [] and words == "" and done == []
    assert "ffmpeg is not on this computer" in problems[0]


def test_an_ffmpeg_inside_the_project_is_not_used(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    fake = project / "ffmpeg"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(video.shutil, "which", lambda name: str(fake))
    assert video.find_ffmpeg(project) is None


def test_a_video_longer_than_the_limit_is_refused(tmp_path, fake_ffmpeg):
    calls, state = fake_ffmpeg
    state["seconds"] = "01:30:00.00"
    (tmp_path / "long.mov").write_bytes(b"x")
    images, _words, done, problems = video.attach("@long.mov", tmp_path, "base", "en")
    assert images == [] and done == [] and "longer than" in problems[0]
    assert not any("-frames:v" in args for args in calls)


def test_a_video_over_the_size_limit_is_refused_before_ffmpeg_runs(
    tmp_path, fake_ffmpeg, monkeypatch
):
    calls, _state = fake_ffmpeg
    monkeypatch.setattr(video, "MAX_VIDEO_BYTES", 10)
    (tmp_path / "big.webm").write_bytes(b"x" * 100)
    images, _words, _done, problems = video.attach("@big.webm", tmp_path, "base", "en")
    assert images == [] and "too large" in problems[0] and calls == []


def test_a_sound_failure_keeps_the_pictures(tmp_path, fake_ffmpeg, monkeypatch):
    def broken(path, size, language):
        raise engines.VoiceError("the speech model is not here")

    monkeypatch.setattr(video.engines, "listen", broken)
    (tmp_path / "demo.mp4").write_bytes(b"x")
    images, words, done, problems = video.attach("@demo.mp4", tmp_path, "base", "en")
    assert len(images) == video.FRAMES and words == "" and done == ["demo.mp4"]
    assert problems == ["the speech model is not here"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not on this computer")
def test_the_real_ffmpeg_reads_a_short_generated_video(tmp_path, monkeypatch):
    ffmpeg = video.find_ffmpeg(tmp_path)
    if ffmpeg is None or not isolation.commands_isolated():
        pytest.skip("ffmpeg outside the project and the sandbox are needed")
    clip = tmp_path / "clip.mp4"
    made = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=3:size=320x240:rate=10",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=3",
            "-shortest",
            str(clip),
        ],  # fmt: skip
        capture_output=True,
        timeout=120,
        check=False,
    )
    if made.returncode != 0 or not clip.is_file():
        pytest.skip("this ffmpeg could not make a test video")
    monkeypatch.setattr(video.engines, "listen", lambda path, size, language: "a tone")
    images, words, done, problems = video.attach("@clip.mp4", tmp_path, "base", "en")
    assert problems == [] and done == ["clip.mp4"]
    assert len(images) == video.FRAMES and "a tone" in words
