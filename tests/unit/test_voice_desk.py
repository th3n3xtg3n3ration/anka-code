# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The microphone button of Anka Desktop: the sign, one recording at a time, and the words."""

import pytest

from anka.cli.config.manager import VoiceConfig
from anka.desktop import api as api_module
from anka.desktop.api import Api
from anka.voice import desk, engines
from anka.voice.engines import Recogniser


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(api_module.notify.Notifier, "window_kept", lambda self: None)
    return Api(folder=None)


class FakeRecording:
    def __init__(self, command):
        self.command = command
        self.stopped_with = None

    def heard(self, size, language):
        self.stopped_with = (size, language)
        return "write the tests first"


@pytest.fixture
def microphone(monkeypatch):
    monkeypatch.setattr(engines, "find_recorder", lambda: ("stand-in",))
    monkeypatch.setattr(engines, "find_recogniser", lambda: Recogniser("whisper.cpp", "/x"))
    monkeypatch.setattr(desk, "Recording", FakeRecording)


def test_the_sign_shows_only_where_both_programs_are_there(api, monkeypatch):
    monkeypatch.setattr(engines, "find_recorder", lambda: None)
    monkeypatch.setattr(engines, "find_recogniser", lambda: Recogniser("whisper.cpp", "/x"))
    answer = api.call("voice", {"action": "state"})
    assert answer["ok"] is True and answer["usable"] is False and answer["recording"] is False


def test_a_press_records_and_the_next_gives_the_words(api, microphone):
    first = api.call("voice", {"action": "toggle"})
    assert first == {"ok": True, "recording": True, "text": ""}
    assert api.call("voice", {"action": "state"})["recording"] is True
    second = api.call("voice", {"action": "toggle"})
    assert second == {"ok": True, "recording": False, "text": "write the tests first"}
    assert api.call("voice", {"action": "state"})["recording"] is False


def test_without_a_microphone_program_the_press_says_why(api, monkeypatch):
    monkeypatch.setattr(engines, "find_recorder", lambda: None)
    answer = api.call("voice", {"action": "toggle"})
    assert answer["ok"] is False and "voice input is off" in answer["error"]


def test_an_unknown_action_is_refused(api):
    answer = api.call("voice", {"action": "shout"})
    assert answer["ok"] is False


def test_the_model_and_language_of_the_settings_are_used(microphone):
    desk_voice = desk.DeskVoice()
    desk_voice.toggle(VoiceConfig(model="small", language="tr"))
    recording = desk_voice._recording
    answer = desk_voice.toggle(VoiceConfig(model="small", language="tr"))
    assert answer["text"] == "write the tests first"
    assert recording.stopped_with == ("small", "tr")
    assert desk_voice._recording is None


def test_a_second_press_without_a_recording_is_not_a_stop(microphone):
    desk_voice = desk.DeskVoice()
    assert desk_voice.state(VoiceConfig())["recording"] is False
    assert desk_voice.toggle(VoiceConfig())["recording"] is True


def test_a_dropped_sound_file_gives_its_words_and_leaves_no_copy(api, monkeypatch):
    import base64

    seen = {}

    def listen(path, size, language):
        seen["suffix"] = path.suffix
        seen["existed"] = path.is_file()
        seen["folder"] = path.parent
        return "from the dropped file"

    monkeypatch.setattr(engines, "listen", listen)
    data = base64.b64encode(b"RIFF....WAVE").decode("ascii")
    answer = api.call("voice", {"action": "file", "name": "Note.WAV", "data": data})
    assert answer == {"ok": True, "text": "from the dropped file"}
    assert seen["suffix"] == ".wav" and seen["existed"] is True
    assert not seen["folder"].exists()


def test_a_dropped_file_name_chooses_no_place_and_no_program(api, monkeypatch):
    import base64

    seen = {}
    monkeypatch.setattr(
        engines, "listen", lambda path, size, language: seen.setdefault("p", path.name) and "x"
    )
    data = base64.b64encode(b"x").decode("ascii")
    api.call("voice", {"action": "file", "name": "../../evil.sh", "data": data})
    assert seen["p"] == "speech.wav"


def test_broken_base64_is_refused(api):
    answer = api.call("voice", {"action": "file", "name": "a.wav", "data": "%%%not base64"})
    assert answer["ok"] is False


def set_speak(config_dir, on):
    (config_dir / "anka.yaml").write_text(
        f"voice:\n  speak: {'true' if on else 'false'}\n", encoding="utf-8"
    )


def test_the_window_reads_only_when_the_setting_is_on(api, tmp_path, monkeypatch):
    import sys

    from anka.voice.speak import Speaker

    monkeypatch.setattr(
        desk,
        "Speaker",
        lambda: Speaker(
            command=(sys.executable, "-c", "import signal, sys; sys.stdin.read(); signal.pause()")
        ),
    )
    set_speak(tmp_path / "config", False)
    assert api.call("voice", {"action": "say", "text": "hello"}) == {"ok": True, "reading": False}
    set_speak(tmp_path / "config", True)
    assert api.call("voice", {"action": "say", "text": "hello"})["reading"] is True
    assert api.call("voice", {"action": "state"})["reading"] is True
    assert api.call("voice", {"action": "hush"}) == {"ok": True, "reading": False}
    assert api.call("voice", {"action": "state"})["reading"] is False


def test_a_new_request_closing_or_stop_ends_the_reading(api, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(api._desk_voice, "hush", lambda: calls.append("hush"))
    api.call(
        "send", {}
    )  # Refused for its arguments, but a new request is the first thing that happens.
    assert calls == ["hush"]
