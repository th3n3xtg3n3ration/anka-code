# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The microphone button of Anka Desktop: one press starts a recording, the next gives the words.

The words go into the box of the window; they are never sent by themselves. Only one recording
is held at a time.
"""

from __future__ import annotations

import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from anka.cli.language import t
from anka.voice import engines
from anka.voice.engines import Recording, VoiceError
from anka.voice.speak import Speaker

SOUND_SUFFIXES = (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm")


class DeskVoice:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._recording: Optional[Recording] = None
        self._speaker: Optional[Speaker] = None

    def state(self, voice: Any) -> Dict[str, Any]:
        """The signs: the microphone where voice works, a recording, reading aloud on and reading now."""
        with self._lock:
            recording = self._recording is not None
        return {
            "usable": engines.speech_input_usable(),
            "recording": recording,
            "speak": bool(voice.speak),
            "reading": self._reader().busy(),
        }

    def _reader(self) -> Speaker:
        with self._lock:
            if self._speaker is None:
                self._speaker = Speaker()
            return self._speaker

    def say(self, text: str, voice: Any) -> Dict[str, Any]:
        """Reads an answer aloud when the setting is on; a new text ends the one before."""
        if not voice.speak:
            return {"reading": False}
        return {"reading": self._reader().say(text)}

    def hush(self) -> None:
        """Stops the reading now: a new request, Esc, or closing the window."""
        if self._speaker is not None:
            self._speaker.stop()

    def toggle(self, voice: Any) -> Dict[str, Any]:
        """Starts a recording, or ends it and returns the words; `voice` is the settings' voice part."""
        with self._lock:
            if self._recording is None:
                recorder = engines.find_recorder()
                if recorder is None:
                    raise VoiceError(
                        t("No program here records the microphone, so voice input is off.")
                    )
                if engines.find_recogniser() is None:
                    raise VoiceError(
                        t("No speech program is on this computer.") + " " + engines.install_hint()
                    )
                self._recording = Recording(recorder)
                return {"recording": True, "text": ""}
            recording, self._recording = self._recording, None
        # Outside the lock: the listening takes a while, and a stop must not wait for it.
        words = recording.heard(voice.model, voice.language)
        return {"recording": False, "text": words}

    def heard_file(self, data: bytes, name: str, voice: Any) -> str:
        """The words of a sound file dropped in the window; its copy is removed at once."""
        folder = Path(tempfile.mkdtemp(prefix="anka-voice-"))
        suffix = Path(name).suffix.lower()
        path = folder / ("speech" + (suffix if suffix in SOUND_SUFFIXES else ".wav"))
        try:
            path.write_bytes(data)
            return engines.listen(path, voice.model, voice.language)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
