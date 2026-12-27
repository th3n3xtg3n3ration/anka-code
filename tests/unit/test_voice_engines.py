# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Speech to text with programs found on this computer; a stand-in stands for whisper-cli."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from anka.voice import engines
from anka.voice.engines import Recogniser, Recording, VoiceError

POSIX = pytest.mark.skipif(sys.platform == "win32", reason="the stand-ins are shell-less scripts")

# Writes its arguments to ARGS_FILE and prints the words TEXT given in the environment.
WHISPER_STAND_IN = """#!{python}
import json, os, sys
with open(os.environ["ARGS_FILE"], "w", encoding="utf-8") as handle:
    json.dump(sys.argv[1:], handle)
if os.environ.get("FAIL"):
    sys.exit(3)
print(os.environ.get("TEXT", "hello   there"))
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    return tmp_path


def stand_in(folder: Path, name: str, body: str) -> Path:
    path = folder / name
    path.write_text(body.replace("{python}", sys.executable), encoding="utf-8")
    path.chmod(0o755)
    return path


def test_finds_whisper_cli_first_and_faster_whisper_second(monkeypatch):
    monkeypatch.setattr(
        engines.shutil, "which", lambda name: "/opt/whisper-cli" if name == "whisper-cli" else None
    )
    assert engines.find_recogniser() == Recogniser("whisper.cpp", "/opt/whisper-cli")
    monkeypatch.setattr(engines.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        engines.importlib.util,
        "find_spec",
        lambda name: object() if name == "faster_whisper" else None,
    )
    assert engines.find_recogniser() == Recogniser("faster-whisper", sys.executable)


def test_nothing_found_gives_the_install_line(monkeypatch, home):
    monkeypatch.setattr(engines.shutil, "which", lambda name: None)
    monkeypatch.setattr(engines.importlib.util, "find_spec", lambda name: None)
    assert engines.find_recogniser() is None
    with pytest.raises(VoiceError, match="brew install whisper-cpp"):
        engines.listen(home / "a.wav", "base", "auto")


@POSIX
def test_whisper_cli_gets_model_file_and_language_as_arguments(home, monkeypatch):
    program = stand_in(home, "whisper-cli", WHISPER_STAND_IN)
    model = engines.model_file("small")
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    args_file = home / "args.json"
    monkeypatch.setenv("ARGS_FILE", str(args_file))
    sound = home / "a; rm -rf x.wav"  # Never a shell: the name is one argument.
    sound.write_bytes(b"RIFF")
    words = engines.transcribe(sound, Recogniser("whisper.cpp", str(program)), "small", "tr")
    assert words == "hello there"  # Spaces and lines are made one.
    import json

    passed = json.loads(args_file.read_text(encoding="utf-8"))
    assert passed == ["-m", str(model), "-f", str(sound), "-nt", "-np", "-l", "tr"]


@POSIX
def test_missing_model_is_refused_with_the_way_out(home):
    program = stand_in(home, "whisper-cli", WHISPER_STAND_IN)
    with pytest.raises(VoiceError, match="/voice model small yes"):
        engines.transcribe(home / "a.wav", Recogniser("whisper.cpp", str(program)), "small", "auto")


@POSIX
def test_a_failing_program_gives_a_plain_message(home, monkeypatch):
    program = stand_in(home, "whisper-cli", WHISPER_STAND_IN)
    model = engines.model_file("tiny")
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    monkeypatch.setenv("FAIL", "1")
    monkeypatch.setenv("ARGS_FILE", str(home / "args.json"))
    with pytest.raises(VoiceError, match="could not read the sound"):
        engines.transcribe(home / "a.wav", Recogniser("whisper.cpp", str(program)), "tiny", "auto")


def test_a_file_is_fetched_only_as_a_whole(home):
    source = home / "model.bin"
    source.write_bytes(b"x" * 1000)
    target = engines.download_model("tiny", url=source.as_uri())
    assert target.read_bytes() == b"x" * 1000
    assert not target.with_suffix(".part").exists()


def test_a_cut_download_leaves_no_model_and_no_part(home):
    class Cut:
        def read(self, _size):
            raise ConnectionError("cut")

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        headers = {}

    original = engines.urllib.request.urlopen
    engines.urllib.request.urlopen = lambda *_a, **_k: Cut()
    try:
        with pytest.raises(ConnectionError):
            engines.download_model("base", url="http://unused.invalid/")
    finally:
        engines.urllib.request.urlopen = original
    assert not engines.model_file("base").exists()
    assert not engines.model_file("base").with_suffix(".part").exists()


def test_unknown_size_is_refused_before_any_fetch(home):
    with pytest.raises(VoiceError):
        engines.download_model("huge", url="http://unused.invalid/")


def test_recorder_is_not_offered_on_windows(monkeypatch):
    monkeypatch.setattr(engines.sys, "platform", "win32")
    assert engines.find_recorder() is None


def test_recording_without_a_file_says_so_and_removes_its_folder(home):
    recording = Recording((sys.executable, "-c", "pass"))  # Writes nothing: no file is made.
    with pytest.raises(VoiceError, match="Nothing was recorded"):
        recording.heard("base", "auto")
    assert not recording.folder.exists()


@POSIX
def test_stop_ends_a_recorder_that_does_not_finish_by_itself(home):
    # Dies on the interrupt, as a recorder would be stopped; discard() must leave nothing behind.
    recording = Recording((sys.executable, "-c", "import signal; signal.pause()"))
    recording.discard()
    assert recording.process.poll() is not None
    assert not recording.folder.exists()


@POSIX
def test_a_sound_with_no_words_is_said_plainly(home, monkeypatch):
    program = stand_in(home, "whisper-cli", WHISPER_STAND_IN)
    model = engines.model_file("tiny")
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model")
    monkeypatch.setenv("TEXT", "   ")
    monkeypatch.setenv("ARGS_FILE", str(home / "args.json"))
    with pytest.raises(VoiceError, match="No words were heard"):
        engines.transcribe(home / "a.wav", Recogniser("whisper.cpp", str(program)), "tiny", "auto")


# A stand-in for the recorder: it says its process id, writes a sound, and ends only when told.
STAND_IN = (
    "import os, sys, time; open(sys.argv[2], 'w').write(str(os.getpid()));"
    "open(sys.argv[3], 'w').write('sound'); time.sleep(60)"
)


def _wait(condition, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@POSIX
@pytest.mark.parametrize("how", ["killed", "ended"])
def test_the_microphone_does_not_stay_on_when_anka_ends(tmp_path, how):
    """Seen in a real try: the console was gone and the recorder went on alone."""
    note, where = tmp_path / "pid", tmp_path / "where"
    script = (
        "import sys, time\n"
        "from anka.voice.engines import Recording\n"
        f"r = Recording((sys.executable, '-c', {STAND_IN!r}, '-', {str(note)!r}))\n"
        f"open({str(where)!r}, 'w').write(str(r.folder))\n"
        f"time.sleep({60 if how == 'killed' else 3})\n"
    )
    console = subprocess.Popen([sys.executable, "-c", script])
    try:
        assert _wait(lambda: note.is_file() and note.read_text() and where.is_file())
        recorder, folder = int(note.read_text()), Path(where.read_text())
        assert _alive(recorder) and folder.is_dir()
        if how == "killed":
            console.kill()
        console.wait(timeout=30)
        assert _wait(lambda: not _alive(recorder)), "the recorder still runs"
        assert _wait(lambda: not folder.exists()), "the sound is still there"
    finally:
        if console.poll() is None:
            console.kill()
            console.wait()


@POSIX
def test_a_forgotten_recording_ends_by_itself_and_its_words_can_still_be_used(tmp_path):
    note = tmp_path / "pid"
    recording = Recording((sys.executable, "-c", STAND_IN, "-", str(note)), limit=1.5)
    assert _wait(lambda: note.is_file() and note.read_text())
    recorder = int(note.read_text())
    assert _wait(lambda: not _alive(recorder))
    recording.stop()
    assert recording.path.read_text() == "sound"
    recording.discard()
    assert not recording.folder.exists()
