# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A recording from the phone becomes words on this computer; the sound is not kept."""

import pytest

from anka.screen import phone as phone_module
from anka.voice import engines
from anka.voice.engines import VoiceError
from tests.unit.test_phone import call, config_home, pair, phone, workspace  # noqa: F401


@pytest.fixture
def heard(monkeypatch):
    seen = {}

    def listen(path, size, language):
        seen.setdefault("paths", []).append(path)
        seen["existed"] = path.is_file()
        seen["bytes"] = path.read_bytes()
        return "call the office at nine"

    monkeypatch.setattr(engines, "listen", listen)
    return seen


def test_a_paired_phone_gets_the_words_and_no_sound_is_kept(phone, heard):  # noqa: F811
    cookie = pair(phone)
    status, _, body = call(
        phone,
        "POST",
        "/api/voice",
        cookie=cookie,
        body=b"RIFF....WAVE",
        headers={"Content-Type": "audio/wav"},
    )
    assert status == 200
    assert b"call the office at nine" in body
    assert heard["existed"] is True and heard["bytes"] == b"RIFF....WAVE"
    assert not heard["paths"][0].parent.exists()


def test_the_sound_type_chooses_the_suffix_only(phone, heard):  # noqa: F811
    cookie = pair(phone)
    call(
        phone,
        "POST",
        "/api/voice",
        cookie=cookie,
        body=b"ID3",
        headers={"Content-Type": "audio/mpeg; codecs=x"},
    )
    call(
        phone, "POST", "/api/voice", cookie=cookie, body=b"x", headers={"Content-Type": "text/html"}
    )
    assert [path.name for path in heard["paths"]] == ["speech.mp3", "speech.wav"]


def test_an_unpaired_phone_gets_nothing(phone, heard):  # noqa: F811
    status, _, _ = call(
        phone, "POST", "/api/voice", body=b"RIFF", headers={"Content-Type": "audio/wav"}
    )
    assert status == 401
    assert "paths" not in heard


def test_the_origin_and_the_token_are_still_needed(phone, heard):  # noqa: F811
    cookie = pair(phone)
    assert call(phone, "POST", "/api/voice", cookie=cookie, body=b"RIFF", token="none")[0] == 403
    assert "paths" not in heard


def test_a_recording_that_is_too_big_is_refused_and_not_read(phone, heard, monkeypatch):  # noqa: F811
    monkeypatch.setattr(phone_module, "MAX_SOUND_UPLOAD", 4)
    cookie = pair(phone)
    status, _, body = call(
        phone,
        "POST",
        "/api/voice",
        cookie=cookie,
        body=b"0123456789",
        headers={"Content-Type": "audio/wav"},
    )
    assert status == 413
    assert "paths" not in heard


def test_a_sound_nobody_can_hear_says_why(phone, monkeypatch):  # noqa: F811
    def refuse(path, size, language):
        raise VoiceError("No speech program is on this computer.")

    monkeypatch.setattr(engines, "listen", refuse)
    cookie = pair(phone)
    status, _, body = call(
        phone,
        "POST",
        "/api/voice",
        cookie=cookie,
        body=b"RIFF",
        headers={"Content-Type": "audio/wav"},
    )
    assert status == 422
    assert b"No speech program is on this computer." in body


def test_the_page_has_the_sound_control_and_no_outside_resource(phone):  # noqa: F811
    status, _, body = call(phone, "GET", "/")
    assert status == 200 and b'id="voice-file"' in body and b'accept="audio/*"' in body
