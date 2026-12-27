# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/voice in the console: a recording becomes words in the box; reading and the model are set."""

import pytest

from anka.cli import voice_console
from anka.voice import engines
from anka.voice.engines import Recogniser
from tests.unit.test_console import console_shell  # noqa: F401


@pytest.fixture
def voice_home(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    return tmp_path


def fake_recogniser(monkeypatch, words):
    monkeypatch.setattr(engines, "find_recogniser", lambda: Recogniser("whisper.cpp", "/stand-in"))
    seen = {}

    def listen(path, size, language):
        seen.update(path=path, size=size, language=language, existed=path.is_file())
        return words

    monkeypatch.setattr(engines, "listen", listen)
    monkeypatch.setattr(voice_console.engines, "listen", listen)
    return seen


def test_voice_without_a_microphone_program_says_so(console_shell, voice_home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(engines, "find_recorder", lambda: None)
    with pytest.raises(RuntimeError, match="voice input is off"):
        console_shell.run("/voice")


def test_a_recording_goes_into_the_box_and_is_not_sent(console_shell, voice_home, monkeypatch):  # noqa: F811
    fake_recogniser(monkeypatch, "list the open tasks")
    monkeypatch.setattr(engines, "find_recorder", lambda: ("stand-in-recorder",))
    started = []

    class Recording:
        def __init__(self, command):
            started.append(command)

        def heard(self, size, language):
            return "list the open tasks"

    monkeypatch.setattr(voice_console, "Recording", Recording)
    console_shell.screen.buffer.text = ""
    console_shell.run("/voice")  # The first press starts it.
    assert started == [("stand-in-recorder",)]
    assert console_shell.voice.recording is not None
    assert "Recording" in console_shell.console.file.getvalue()
    console_shell.run("/voice")  # The second press stops it; the words wait in the box.
    assert console_shell.voice.recording is None
    assert console_shell.screen.buffer.text == "list the open tasks"


def test_a_sound_file_is_listened_to_with_the_chosen_model(console_shell, voice_home, monkeypatch):  # noqa: F811
    seen = fake_recogniser(monkeypatch, "from the file")
    sound = voice_home / "note.wav"
    sound.write_bytes(b"RIFF")
    console_shell.cfg.voice.model = "small"
    console_shell.cfg.voice.language = "tr"
    console_shell.run(f"/voice {sound}")
    assert seen == {"path": sound, "size": "small", "language": "tr", "existed": True}
    assert "from the file" in console_shell.screen.buffer.text
    assert sound.is_file()  # A file the user named is not deleted.


def test_a_missing_sound_file_is_named(console_shell, voice_home):  # noqa: F811
    with pytest.raises(RuntimeError, match="There is no sound file"):
        console_shell.run("/voice nothing-here.wav")


def test_speak_on_and_off_change_the_setting(console_shell, voice_home):  # noqa: F811
    console_shell.run("/voice speak on")
    assert console_shell.cfg.voice.speak is True
    console_shell.run("/voice speak off")
    assert console_shell.cfg.voice.speak is False
    with pytest.raises(RuntimeError, match="speak on"):
        console_shell.run("/voice speak maybe")


def test_a_model_not_here_is_asked_for_with_name_source_and_size(
    console_shell,  # noqa: F811
    voice_home,
    monkeypatch,
):
    monkeypatch.setattr(engines, "find_recogniser", lambda: Recogniser("whisper.cpp", "/x"))
    console_shell.run("/voice model medium")
    shown = console_shell.console.file.getvalue()
    assert "1500 MB" in shown and "huggingface.co" in shown and "/voice model medium yes" in shown
    assert console_shell.cfg.voice.model == "base"  # Nothing is fetched or changed without the yes.
    assert not engines.model_file("medium").exists()


def test_a_yes_fetches_the_model_and_keeps_it(console_shell, voice_home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(engines, "find_recogniser", lambda: Recogniser("whisper.cpp", "/x"))
    fetched = []
    monkeypatch.setattr(voice_console.engines, "download_model", lambda size: fetched.append(size))
    console_shell.run("/voice model tiny yes")
    assert fetched == ["tiny"]
    assert console_shell.cfg.voice.model == "tiny"


def test_an_unknown_model_size_is_refused(console_shell, voice_home):  # noqa: F811
    with pytest.raises(RuntimeError, match="Say a size"):
        console_shell.run("/voice model giant")


def test_an_answer_is_read_aloud_only_when_the_setting_is_on(
    console_shell,  # noqa: F811
    voice_home,
    monkeypatch,
):
    import asyncio

    said = []

    class Reader:
        def say(self, text):
            said.append(text)

        def stop(self):
            pass

    async def handle(_text):
        console_shell.view.said.append("The tests pass.")
        console_shell.view.last_answer = "The tests pass."

    monkeypatch.setattr(console_shell, "handle", handle)
    monkeypatch.setattr(voice_console.VoiceState, "reader", lambda self: Reader())
    console_shell.cfg.voice.speak = False
    asyncio.run(console_shell._handle_and_report("run the tests"))
    assert said == []
    console_shell.cfg.voice.speak = True
    asyncio.run(console_shell._handle_and_report("run the tests again"))
    assert said == ["The tests pass."]


def test_a_new_request_ends_the_reading_of_the_last_answer(console_shell, voice_home, monkeypatch):  # noqa: F811
    import asyncio
    import sys

    from anka.voice.speak import Speaker

    speaker = Speaker(
        command=(sys.executable, "-c", "import signal, sys; sys.stdin.read(); signal.pause()")
    )
    console_shell.voice.speaker = speaker
    assert speaker.say("a long answer")
    assert speaker.busy()

    async def handle(_text):
        pass

    monkeypatch.setattr(console_shell, "handle", handle)
    asyncio.run(console_shell._handle_and_report("next"))
    assert not speaker.busy()


def test_a_key_during_reading_is_told_the_reading_is_on_and_can_stop_it():
    import sys

    from anka.voice.speak import Speaker

    state = voice_console.VoiceState()
    state.speaker = Speaker(
        command=(sys.executable, "-c", "import signal, sys; sys.stdin.read(); signal.pause()")
    )
    assert state.reading() is False
    assert state.speaker.say("a long answer")
    assert state.reading() is True
    state.hush()  # What any key does while the answer is read: it stops here, the key goes on.
    assert state.reading() is False
