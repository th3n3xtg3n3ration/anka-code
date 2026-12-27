# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The picture goes to the clipboard with system tools only; without one, the caller keeps the file."""

import subprocess
from pathlib import Path

from anka.cli import picture_clipboard


class Recorder:
    """Stands in for subprocess.run: records the arguments and makes the PNG the tool would make."""

    def __init__(self, returncode=0):
        self.calls = []
        self.returncode = returncode

    def __call__(self, arguments, **options):
        self.calls.append(list(arguments))
        if arguments and arguments[0] == "qlmanage":
            folder = Path(arguments[arguments.index("-o") + 1])
            (folder / "answer.svg.png").write_bytes(b"png")
        if arguments and arguments[0] == "rsvg-convert":
            Path(arguments[arguments.index("-o") + 1]).write_bytes(b"png")
        return subprocess.CompletedProcess(arguments, self.returncode)


def have(monkeypatch, *names):
    monkeypatch.setattr(
        picture_clipboard.shutil,
        "which",
        lambda name: f"/bin/{name}" if name in names else None,
    )


def test_mac_gives_the_file_until_a_renderer_keeps_the_picture_size(monkeypatch):
    have(monkeypatch, "qlmanage", "osascript")
    recorder = Recorder()
    assert picture_clipboard.copy_picture("<svg/>", run=recorder, platform="darwin") is False
    assert recorder.calls == []


def test_mac_without_the_renderer_gives_no_picture(monkeypatch):
    have(monkeypatch, "osascript")
    recorder = Recorder()
    assert picture_clipboard.copy_picture("<svg/>", run=recorder, platform="darwin") is False
    assert recorder.calls == []


def test_linux_renders_and_copies_with_wl_copy(monkeypatch):
    have(monkeypatch, "rsvg-convert", "wl-copy")
    recorder = Recorder()
    assert picture_clipboard.copy_picture("<svg/>", run=recorder, platform="linux") is True
    assert recorder.calls[0][0] == "rsvg-convert"
    assert recorder.calls[-1][:2] == ["wl-copy", "--type"]


def test_linux_with_xclip_and_no_renderer_gives_no_picture(monkeypatch):
    have(monkeypatch, "xclip")
    recorder = Recorder()
    assert picture_clipboard.copy_picture("<svg/>", run=recorder, platform="linux") is False


def test_a_failing_tool_is_not_reported_as_success(monkeypatch):
    have(monkeypatch, "qlmanage", "osascript")
    assert (
        picture_clipboard.copy_picture("<svg/>", run=Recorder(returncode=1), platform="darwin")
        is False
    )


def test_windows_is_not_claimed(monkeypatch):
    have(monkeypatch, "qlmanage", "osascript", "rsvg-convert", "wl-copy")
    recorder = Recorder()
    assert picture_clipboard.copy_picture("<svg/>", run=recorder, platform="win32") is False
    assert recorder.calls == []


def test_the_answer_is_never_put_in_a_shell(monkeypatch):
    have(monkeypatch, "qlmanage", "osascript")
    recorder = Recorder()
    picture_clipboard.copy_picture("'; rm -rf ~; '", run=recorder, platform="darwin")
    assert all(isinstance(item, str) for call in recorder.calls for item in call)
    assert all("rm -rf" not in " ".join(call) for call in recorder.calls)
