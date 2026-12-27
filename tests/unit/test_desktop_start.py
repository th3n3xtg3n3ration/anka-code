# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The start entry of Anka Desktop on each system, in made home folders only (nothing is run)."""

import plistlib
import struct
import sys

from anka.cli.language import t
from anka.desktop import start
from anka.desktop.start import icns, ico, mascot_png

PROGRAM = "/opt/tools/bin/anka"


def _size(png):
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", png[16:24])


def test_the_picture_is_a_square_png_of_the_mascot():
    png = mascot_png()
    assert _size(png) == (256, 256)
    assert icns(png)[:8] == b"icns" + struct.pack(">I", len(icns(png)))
    assert icns(png)[8:12] == b"ic08"
    assert ico(png)[:4] == b"\x00\x00\x01\x00"
    assert struct.unpack("<H", ico(png)[4:6]) == (1,)


def test_nothing_is_written_without_a_yes(tmp_path):
    assert start.install(PROGRAM, tmp_path, "linux", lambda q: False) == []
    assert not any(tmp_path.iterdir())


def test_the_question_names_every_file(tmp_path):
    seen = []
    start.install(PROGRAM, tmp_path, "darwin", lambda q: seen.append(q) or False)
    assert "Anka Desktop.app/Contents/Info.plist" in seen[0].replace("\\", "/")
    assert "anka.icns" in seen[0]


def test_macos_bundle_starts_the_window_with_its_icon(tmp_path):
    start.install(PROGRAM, tmp_path, "darwin", lambda q: True)
    contents = tmp_path / "Applications" / "Anka Desktop.app" / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundleIconFile"] == "anka.icns"
    assert info["CFBundleIdentifier"] == "com.anka.code.desktop"
    launcher = contents / "MacOS" / "anka-desktop"
    assert launcher.read_text(encoding="utf-8") == f"#!/bin/sh\nexec {PROGRAM} desktop\n"
    if sys.platform != "win32":  # Windows keeps no such mark, and never writes this bundle.
        assert launcher.stat().st_mode & 0o111
    assert (contents / "Resources" / "anka.icns").read_bytes()[:4] == b"icns"


def test_linux_desktop_entry_has_the_icon_and_the_command(tmp_path):
    start.install(PROGRAM, tmp_path, "linux", lambda q: True)
    entry = tmp_path / ".local" / "share" / "applications" / "anka-desktop.desktop"
    text = entry.read_text(encoding="utf-8")
    icon = tmp_path / ".local" / "share" / "icons" / "anka.png"
    assert f"Exec={PROGRAM} desktop" in text
    assert f"Icon={icon}" in text and "Name=Anka Desktop" in text
    assert _size(icon.read_bytes()) == (256, 256)


def test_windows_writes_the_icon_and_makes_a_start_menu_shortcut(tmp_path):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)

    start.install(PROGRAM, tmp_path, "win32", lambda q: True, run=fake_run)
    icon = tmp_path / "AppData" / "Local" / "Anka" / "anka.ico"
    assert icon.read_bytes()[:4] == b"\x00\x00\x01\x00"
    assert len(calls) == 1 and calls[0][0] == "powershell"
    script = calls[0][-1]
    assert "Start Menu" in script and "Anka Desktop.lnk" in script
    assert "TargetPath = '/opt/tools/bin/anka'" in script and "Arguments = 'desktop'" in script


def test_a_quote_in_the_path_is_doubled_for_powershell(tmp_path):
    changes = start.plan("C:\\Tools\\o'brien\\anka.exe", tmp_path, "win32")
    assert "o''brien" in changes[1].text


def test_refresh_rewrites_only_an_existing_entry(tmp_path):
    assert start.refresh("/new/anka", tmp_path, "linux") is False
    start.install(PROGRAM, tmp_path, "linux", lambda q: True)
    assert start.refresh("/new/anka", tmp_path, "linux") is True
    text = (tmp_path / ".local" / "share" / "applications" / "anka-desktop.desktop").read_text(
        encoding="utf-8"
    )
    assert "Exec=/new/anka desktop" in text


def test_remove_takes_back_only_the_entry(tmp_path):
    start.install(PROGRAM, tmp_path, "darwin", lambda q: True)
    other = tmp_path / "Applications" / "Other.app"
    other.mkdir()
    removed = start.remove(tmp_path, "darwin")
    assert removed == [str(tmp_path / "Applications" / "Anka Desktop.app")]
    assert other.exists() and not start.present(tmp_path, "darwin")
    assert start.status(tmp_path, "darwin") == t("Anka Desktop has no start entry yet.")


def test_the_entry_is_found_for_the_plain_sentences():
    from anka.cli.plain_words import pick

    assert pick("install the Anka window") == ("desk_entry", "")
    assert pick("Anka penceresini kur") == ("desk_entry", "")
