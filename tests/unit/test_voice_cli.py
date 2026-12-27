# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka voice FILE`: the words of a sound file printed on this computer."""

import pytest
from typer.testing import CliRunner

from anka.cli.main import app
from anka.voice import engines


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_the_words_of_a_file_are_printed(home, monkeypatch):
    sound = home / "note.wav"
    sound.write_bytes(b"RIFF")
    seen = {}

    def listen(path, size, language):
        seen.update(path=path, size=size, language=language)
        return "remember the meeting"

    monkeypatch.setattr(engines, "listen", listen)
    result = CliRunner().invoke(app, ["voice", str(sound)])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "remember the meeting"
    assert seen["size"] == "base" and seen["language"] == "auto"
    assert sound.is_file()  # A file the user names stays where it is.


def test_a_missing_file_is_named(home):
    result = CliRunner().invoke(app, ["voice", str(home / "none.wav")])
    assert result.exit_code != 0
    assert "There is no sound file" in result.output


def test_a_missing_speech_program_gives_the_install_line(home, monkeypatch):
    sound = home / "note.wav"
    sound.write_bytes(b"RIFF")
    monkeypatch.setattr(engines.shutil, "which", lambda name: None)
    monkeypatch.setattr(engines.importlib.util, "find_spec", lambda name: None)
    result = CliRunner().invoke(app, ["voice", str(sound)])
    assert result.exit_code != 0
    assert "brew install whisper-cpp" in result.output
