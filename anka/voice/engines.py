# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Speech to text with a program already on this computer, and the recording of a sound file.

Found, never installed: whisper.cpp (its `whisper-cli`) or the Python package faster-whisper. A
model file of whisper.cpp is fetched only after the user's yes, see `download_model`.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

from anka.cli.language import t
from anka.company import rules as company_rules
from anka.workspace import config_root

SIZES = ("tiny", "base", "small", "medium", "large")
# Rough sizes of the whisper.cpp model files, in megabytes, shown before a download is asked for.
MODEL_MB = {"tiny": 75, "base": 142, "small": 466, "medium": 1500, "large": 2900}
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{size}.bin"
TIMEOUT_SECONDS = 300
# The sound a microphone gives: mono, 16 kHz, the form the recognisers take best.
RATE = "16000"

# Run by the Python that has faster-whisper: arguments only, the model is read from this computer.
_FASTER_SCRIPT = (
    "import sys\n"
    "from faster_whisper import WhisperModel\n"
    "size, path, lang = sys.argv[1:4]\n"
    "model = WhisperModel(size, local_files_only=True)\n"
    "segments, _ = model.transcribe(path, language=None if lang == 'auto' else lang)\n"
    "print(' '.join(segment.text.strip() for segment in segments))\n"
)


class VoiceError(RuntimeError):
    """A voice step that cannot be done here; the message says why and what to do."""


@dataclass(frozen=True)
class Recogniser:
    name: str  # "whisper.cpp" or "faster-whisper"
    program: str  # The whisper-cli file, or the Python that runs faster-whisper.


def voice_dir() -> Path:
    return config_root() / "voice"


def model_file(size: str) -> Path:
    return voice_dir() / f"ggml-{size}.bin"


def find_recogniser() -> Optional[Recogniser]:
    cli = shutil.which("whisper-cli")
    if cli:
        return Recogniser("whisper.cpp", cli)
    if importlib.util.find_spec("faster_whisper") is not None:
        return Recogniser("faster-whisper", sys.executable)
    return None


def install_hint() -> str:
    return t(
        "Install one of them: brew install whisper-cpp on macOS, or pip install faster-whisper."
    )


def find_recorder() -> Optional[Tuple[str, ...]]:
    """The command that records the microphone to a file given at the end, or None.

    Windows has no safe default device name here, so no recorder is offered there.
    """
    if sys.platform == "win32":
        return None
    if shutil.which("rec"):
        return ("rec", "-q", "-c", "1", "-r", RATE)
    if shutil.which("ffmpeg"):
        device = (
            ("-f", "avfoundation", "-i", ":0")
            if sys.platform == "darwin"
            else (
                "-f",
                "pulse",
                "-i",
                "default",
            )
        )
        return (
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            *device,
            "-ac",
            "1",
            "-ar",
            RATE,
            "-y",
        )
    return None


def speech_input_usable() -> bool:
    """True only when both a recogniser and a recorder are here; the window shows its sign then."""
    return find_recogniser() is not None and find_recorder() is not None


def transcribe(path: Path, recogniser: Recogniser, size: str, language: str) -> str:
    """The text of one sound file. Raises VoiceError with the reason when it cannot be done."""
    try:
        company_rules.check_model(f"whisper-{size}")  # A speech model is a model for the rules too.
    except company_rules.ModelRefused as exc:
        raise VoiceError(str(exc)) from exc
    if recogniser.name == "whisper.cpp":
        model = model_file(size)
        if not model.is_file():
            raise VoiceError(
                t("The speech model {size} is not on this computer yet.", size=size)
                + " "
                + t("Say /voice model {size} yes to fetch it.", size=size)
            )
        args = [recogniser.program, "-m", str(model), "-f", str(path), "-nt", "-np"]
        args += ["-l", language or "auto"]
    else:
        args = [recogniser.program, "-I", "-c", _FASTER_SCRIPT, size, str(path), language or "auto"]
    try:
        done = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise VoiceError(t("The speech program took too long and was stopped.")) from exc
    if done.returncode != 0:
        raise VoiceError(
            t(
                "The speech program could not read the sound, or model {size} is not there.",
                size=size,
            )
        )
    words = " ".join(done.stdout.split())
    if not words:  # Said plainly, so that nobody waits for words that never come.
        raise VoiceError(t("No words were heard in the sound."))
    return words


def download_model(
    size: str,
    progress: Callable[[int, int], None] = lambda done, total: None,
    url: str = "",
) -> Path:
    """Fetch one whisper.cpp model after the user said yes. The file appears only when complete."""
    if size not in SIZES:
        raise VoiceError(t("Choose one of the sizes: {sizes}.", sizes=", ".join(SIZES)))
    target = model_file(size)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    try:
        with urllib.request.urlopen(url or MODEL_URL.format(size=size), timeout=60) as reply:
            total = int(reply.headers.get("Content-Length") or 0)
            done = 0
            with open(part, "wb") as handle:
                while chunk := reply.read(1 << 16):
                    handle.write(chunk)
                    done += len(chunk)
                    progress(done, total)
        os.replace(part, target)
    except BaseException:
        part.unlink(missing_ok=True)  # A cut download leaves no half model behind.
        raise
    return target


# The microphone must never stay on alone. This keeper starts the recorder and reads one byte from
# Anka: "k" ends the recording and keeps the file. When Anka ends in any way, also killed, the pipe
# closes: the recorder is stopped and the sound removed. The time limit holds for a forgotten one.
_KEEPER = """
import shutil, signal, subprocess, sys, threading
folder, limit = sys.argv[1], float(sys.argv[2])
quiet = subprocess.DEVNULL
child = subprocess.Popen(sys.argv[3:], stdin=quiet, stdout=quiet, stderr=quiet)
def end():
    if child.poll() is None:
        child.send_signal(signal.SIGINT)
    try:
        child.wait(timeout=10)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()
timer = threading.Timer(limit, end)
timer.daemon = True
timer.start()
word = sys.stdin.buffer.read(1)
end()
if word != b"k":
    shutil.rmtree(folder, ignore_errors=True)
"""
MAX_RECORDING_SECONDS = 600


class Recording:
    """A microphone recording that runs until stop() is called; the file is removed by discard()."""

    def __init__(self, command: Tuple[str, ...], limit: float = MAX_RECORDING_SECONDS) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="anka-voice-"))
        self.path = self.folder / "speech.wav"
        keeper = [sys.executable, "-I", "-c", _KEEPER, str(self.folder), str(limit)]
        self.process = subprocess.Popen(
            [*keeper, *command, str(self.path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # Ctrl+C and a closed terminal reach Anka, which then says so.
        )

    def stop(self) -> None:
        """Ends the recording so that the file is complete; a program that does not end is killed."""
        if self.process.stdin is not None and not self.process.stdin.closed:
            try:
                self.process.stdin.write(b"k")
                self.process.stdin.close()
            except OSError:
                pass  # The keeper has ended already.
        try:
            self.process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            if hasattr(os, "killpg"):  # The recorder is in the keeper's group and goes with it.
                os.killpg(self.process.pid, signal.SIGKILL)
            self.process.kill()
            self.process.wait()

    def heard(self, size: str, language: str) -> str:
        """The words of the recording; the sound is removed at once, also when that fails."""
        try:
            self.stop()
            if not self.path.is_file():
                raise VoiceError(t("Nothing was recorded. Check the microphone and try again."))
            return listen(self.path, size, language)
        finally:
            shutil.rmtree(self.folder, ignore_errors=True)

    def discard(self) -> None:
        self.stop()
        shutil.rmtree(self.folder, ignore_errors=True)


def listen(path: Path, size: str, language: str) -> str:
    """The words of a sound file, with the first program found here; the file is not removed."""
    recogniser = find_recogniser()
    if recogniser is None:
        raise VoiceError(t("No speech program is on this computer.") + " " + install_hint())
    return transcribe(path, recogniser, size, language)
