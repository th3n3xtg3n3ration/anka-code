# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Reading an answer aloud: what is said, and how the reading stops."""

import sys

import pytest

from anka.voice import speak
from anka.voice.speak import Speaker, clean_for_speech

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a shell-less script")


def test_code_links_paths_and_marks_are_not_read():
    answer = (
        "## Done\n- Edited `anka/cli/shell.py` in **two** places.\n"
        "```python\nprint('secret code')\n```\n"
        "See https://example.com/a/b?x=1 and the file src/app/main.py.\n"
        "1. Run the tests\n> quoted\n"
    )
    spoken = clean_for_speech(answer)
    assert "secret code" not in spoken and "```" not in spoken and "*" not in spoken
    assert "https" not in spoken and "link" in spoken
    assert "shell.py" in spoken and "anka/cli" not in spoken and "src/app" not in spoken
    assert "Run the tests" in spoken and "#" not in spoken


def test_a_long_answer_is_cut_to_the_limit():
    assert len(clean_for_speech("word " * 1000)) <= speak.MAX_CHARS


def test_nothing_to_read_or_no_voice_says_so(monkeypatch):
    monkeypatch.setattr(speak, "find_speaker", lambda: None)  # No voice on this computer.
    assert Speaker().say("hello") is False

    assert Speaker(command=("x",)).say("```only code```") is False


def test_say_on_macos_gets_a_file_of_the_words(monkeypatch, tmp_path):
    seen = {}

    class Fake:
        def __init__(self, args, **_kwargs):
            seen["args"] = list(args)
            seen["text"] = open(args[-1], encoding="utf-8").read()

        def poll(self):
            return 0

    monkeypatch.setattr(speak.subprocess, "Popen", Fake)
    speaker = Speaker(command=("say", "-f"))
    assert speaker.say("Hello `there`\n")
    assert seen["args"][:2] == ["say", "-f"] and seen["text"] == "Hello there"
    speaker.stop()


@POSIX
def test_text_is_given_on_stdin_and_read_to_the_end(tmp_path):
    out = tmp_path / "heard.txt"
    script = tmp_path / "reader.py"
    script.write_text(
        "import sys\nopen(sys.argv[1], 'w', encoding='utf-8').write(sys.stdin.read())\n",
        encoding="utf-8",
    )
    # A hostile answer is still only text: nothing in it reaches a shell.
    speaker = Speaker(command=(sys.executable, str(script), str(out)))
    assert speaker.say("rm -rf ~ ; `whoami` $(id)")
    assert speaker.wait(60)
    assert out.read_text(encoding="utf-8") == "rm -rf ~ ; whoami $(id)"


@POSIX
def test_stop_ends_a_reading_at_once():
    speaker = Speaker(
        command=(sys.executable, "-c", "import signal, sys; sys.stdin.read(); signal.pause()")
    )
    assert speaker.say("a long answer")
    assert speaker.busy()
    speaker.stop()
    assert not speaker.busy()
