# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Reading an answer aloud with the system's own voice: say, System.Speech, spd-say or espeak-ng.

The text is cleaned first: code blocks are left out, addresses and file paths are shortened to a
word, and markdown marks are dropped. The speech starts in the background; a new request or
stop() ends it at once.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Optional, Tuple

# Long answers are read up to here: a voice that reads on for minutes is not wanted.
MAX_CHARS = 2000

_FENCE = re.compile(r"```.*?(```|\Z)", re.S)
_URL = re.compile(r"\bhttps?://\S+")
_PATH = re.compile(r"(?<![\w:])(?:[\w.~-]+[/\\])+([\w.-]+)")
_MARKS = re.compile(r"[`*_#>|]+|^\s*[-+]\s+|^\s*\d+[.)]\s+", re.M)
_SPACE = re.compile(r"[ \t]+")


def clean_for_speech(text: str) -> str:
    """The words of an answer as they are to be read: no code, no links, no paths or marks."""
    text = _FENCE.sub(" ", text)
    text = _URL.sub("link", text)
    text = _PATH.sub(lambda match: match.group(1), text)
    text = _MARKS.sub("", text)
    text = _SPACE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.splitlines() if line.strip())
    return text[:MAX_CHARS].strip()


def find_speaker() -> Optional[Tuple[str, ...]]:
    """The command that reads text: a file is named after it, or the text comes on stdin."""
    if sys.platform == "darwin" and shutil.which("say"):
        return ("say", "-f")
    if sys.platform == "win32" and shutil.which("powershell"):
        return (
            "powershell",
            "-NoProfile",
            "-Command",
            "Add-Type -AssemblyName System.Speech; $s = New-Object "
            "System.Speech.Synthesis.SpeechSynthesizer; $s.Speak([Console]::In.ReadToEnd())",
        )
    if shutil.which("spd-say"):
        return ("spd-say", "--wait")
    if shutil.which("espeak-ng"):
        return ("espeak-ng", "--stdin")
    return None


class Speaker:
    """Reads one text at a time; a second text or stop() ends the first."""

    def __init__(self, command: Optional[Tuple[str, ...]] = None) -> None:
        self.command = command if command is not None else find_speaker()
        self._lock = threading.Lock()
        self._process: Optional[subprocess.Popen] = None
        self._folder: Optional[Path] = None

    def available(self) -> bool:
        return self.command is not None

    def say(self, text: str) -> bool:
        """Starts reading; False when no voice is here or nothing is left to read."""
        self.stop()
        words = clean_for_speech(text)
        if not words or self.command is None:
            return False
        with self._lock:
            args = list(self.command)
            if args[0] == "say":
                self._folder = Path(tempfile.mkdtemp(prefix="anka-speak-"))
                spoken = self._folder / "answer.txt"
                spoken.write_text(words, encoding="utf-8")
                args.append(str(spoken))
                self._process = subprocess.Popen(
                    args,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                self._process = subprocess.Popen(
                    args,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if self._process.stdin is not None:  # Text on stdin: no shell, no quoting.
                    self._process.stdin.write(words.encode("utf-8"))
                    self._process.stdin.close()
        return True

    def stop(self) -> None:
        with self._lock:
            process, self._process = self._process, None
            folder, self._folder = self._folder, None
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        if process is not None and self.command and self.command[0] == "spd-say":
            subprocess.run(
                ["spd-say", "--stop"],
                timeout=5,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)

    def wait(self, timeout: float) -> bool:
        """Waits until the reading has ended; False when it is still going at the timeout."""
        with self._lock:
            process = self._process
        if process is None:
            return True
        try:
            process.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            return False

    def busy(self) -> bool:
        with self._lock:
            return self._process is not None and self._process.poll() is None
