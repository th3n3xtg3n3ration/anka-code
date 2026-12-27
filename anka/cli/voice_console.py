# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/voice in the console: speak instead of typing, hear answers, and tune the speech model.

A recording goes into the box as text; it is never sent by itself. `/voice` starts a recording and
the next `/voice` stops it. Reading aloud is switched with `/voice speak on` or off.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from rich.text import Text

from anka.cli.language import t
from anka.voice import engines
from anka.voice.engines import Recording, VoiceError
from anka.voice.speak import Speaker

if TYPE_CHECKING:
    from anka.cli.shell import Shell

# A sound file longer than this is not listened to: it would hold the console for too long.
MAX_FILE_BYTES = 200 * 1024 * 1024


@dataclass
class VoiceState:
    """What the console holds for voice: a recording in progress and the reading aloud."""

    recording: Optional[Recording] = None
    speaker: Optional[Speaker] = None

    def reader(self) -> Speaker:
        if self.speaker is None:
            self.speaker = Speaker()
        return self.speaker

    def reading(self) -> bool:
        return self.speaker is not None and self.speaker.busy()

    def hush(self) -> None:
        if self.speaker is not None:
            self.speaker.stop()


def _fill_box(shell: "Shell", words: str) -> None:
    current = shell.screen.buffer.text.rstrip()
    shell.screen.buffer.text = f"{current} {words}".strip() if current else words


def _say(shell: "Shell", line: str) -> None:
    shell.console.print(Text(line))


async def run(shell: "Shell", argument: str) -> None:
    words = argument.strip()
    head, _, rest = words.partition(" ")
    if not words:
        await _toggle(shell)
    elif words == "start":
        if shell.voice.recording is None:
            await _toggle(shell)
    elif words == "stop":
        if shell.voice.recording is None:
            raise RuntimeError(t("Nothing is being recorded."))
        await _toggle(shell)
    elif words == "hush":
        shell.voice.reader().stop()
        _say(shell, t("Reading stopped."))
    elif head == "speak":
        if rest.strip() not in ("on", "off"):
            raise RuntimeError(t("Say /voice speak on or /voice speak off"))
        await shell._config_set("voice.speak", rest.strip())
    elif head == "model":
        await _model(shell, rest.split())
    else:
        await _file(shell, words)


async def _toggle(shell: "Shell") -> None:
    state: VoiceState = shell.voice
    if state.recording is None:
        if engines.find_recorder() is None:
            raise RuntimeError(t("No program here records the microphone, so voice input is off."))
        if engines.find_recogniser() is None:
            raise RuntimeError(
                t("No speech program is on this computer.") + " " + engines.install_hint()
            )
        state.recording = Recording(engines.find_recorder())
        _say(shell, t("● Recording. Type /voice again to stop; the words go into the box."))
        return
    recording, state.recording = state.recording, None
    voice = shell.cfg.voice
    _say(shell, t("Listening..."))
    words = await asyncio.to_thread(recording.heard, voice.model, voice.language)
    _fill_box(shell, words)


async def _file(shell: "Shell", name: str) -> None:
    path = Path(name).expanduser()
    if not path.is_file():
        raise RuntimeError(t("There is no sound file {name}", name=name))
    if path.stat().st_size > MAX_FILE_BYTES:
        raise RuntimeError(t("The sound file is too big: more than 200 MB."))
    voice = shell.cfg.voice
    words = await asyncio.to_thread(engines.listen, path, voice.model, voice.language)
    _fill_box(shell, words)


async def _model(shell: "Shell", parts: list) -> None:
    if not parts or parts[0] not in engines.SIZES:
        raise RuntimeError(t("Say a size: {sizes}", sizes=", ".join(engines.SIZES)))
    size = parts[0]
    if engines.model_file(size).is_file() or engines.find_recogniser() is None:
        await shell._config_set("voice.model", size)
        return
    if len(parts) < 2 or parts[1] != "yes":
        _say(
            shell,
            t(
                "The model {size} is about {mb} MB, from {source}, and is not on this computer. "
                "Say /voice model {size} yes to fetch it.",
                size=size,
                mb=engines.MODEL_MB[size],
                source="huggingface.co",
            ),
        )
        return
    _say(shell, t("Fetching the model {size}...", size=size))
    try:
        await asyncio.to_thread(engines.download_model, size)
    except (OSError, VoiceError) as exc:
        raise RuntimeError(t("The model could not be fetched: {error}", error=str(exc))) from exc
    await shell._config_set("voice.model", size)
    _say(shell, t("✓ The model {size} is here.", size=size))
