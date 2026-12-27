# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka link install`: what is written on each system, after a yes, in a made home folder only."""

import plistlib
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from anka.cli import link_install
from anka.cli.plain_words import LINK_SETUP, pick

PROGRAM = "/opt/tools/bin/anka"


class FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1

    def __init__(self):
        self.keys = {}
        self.values = {}

    class _Key:
        def __init__(self, name):
            self.name = name

        def Close(self):
            pass

    def CreateKey(self, parent, sub):
        base = parent.name if isinstance(parent, FakeWinreg._Key) else parent
        name = f"{base}\\{sub}"
        self.keys[name] = True
        return FakeWinreg._Key(name)

    def SetValueEx(self, key, name, _reserved, _kind, value):
        self.values[(key.name, name)] = value

    def OpenKey(self, parent, sub):
        name = f"{parent}\\{sub}"
        if name not in self.keys:
            raise OSError("missing")
        return FakeWinreg._Key(name)

    def DeleteKey(self, parent, sub):
        name = f"{parent}\\{sub}"
        if name not in self.keys:
            raise OSError("missing")
        del self.keys[name]


def yes(_question):
    return True


def no(_question):
    return False


def test_nothing_is_written_without_a_yes(tmp_path):
    result = link_install.install(PROGRAM, tmp_path, "linux", no)
    assert result == []
    assert not any(tmp_path.iterdir())


def test_the_question_shows_every_change(tmp_path):
    seen = []
    link_install.install(PROGRAM, tmp_path, "linux", lambda q: seen.append(q) or False)
    assert "anka-link.desktop" in seen[0] and "Exec=" in seen[0]
    assert "xdg-mime" in seen[0]


def test_linux_writes_a_desktop_entry_and_asks_xdg_mime(tmp_path):
    calls = []
    link_install.install(
        PROGRAM,
        tmp_path,
        "linux",
        yes,
        run=lambda cmd, **kw: calls.append(cmd),
        which=lambda name: "/usr/bin/xdg-mime",
    )
    desktop = tmp_path / ".local" / "share" / "applications" / "anka-link.desktop"
    text = desktop.read_text(encoding="utf-8")
    assert "x-scheme-handler/anka" in text
    assert f'Exec="{PROGRAM}" link %u' in text
    assert calls == [["xdg-mime", "default", "anka-link.desktop", "x-scheme-handler/anka"]]
    assert link_install.status(tmp_path, "linux").startswith("anka:// links are opened")


def test_linux_without_xdg_mime_writes_the_file_only(tmp_path):
    calls = []
    link_install.install(
        PROGRAM, tmp_path, "linux", yes, run=lambda c, **k: calls.append(c), which=lambda n: None
    )
    assert calls == []
    assert (tmp_path / ".local" / "share" / "applications" / "anka-link.desktop").exists()


OSA = shutil.which("osacompile")
OSASCRIPT = shutil.which("osascript")
needs_osa = pytest.mark.skipif(not OSA, reason="osacompile is a macOS tool")


def test_without_osacompile_nothing_is_written(tmp_path):
    with pytest.raises(ValueError):
        link_install.install(PROGRAM, tmp_path, "darwin", yes, which=lambda name: None)
    assert not any(tmp_path.iterdir())


@needs_osa
def test_macos_app_is_compiled_and_declares_the_scheme(tmp_path):
    link_install.install(PROGRAM, tmp_path, "darwin", yes)
    contents = tmp_path / "Applications" / "Anka Link.app" / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    assert info["CFBundleURLTypes"] == [{"CFBundleURLName": "anka", "CFBundleURLSchemes": ["anka"]}]
    assert info["LSUIElement"] is True


def test_the_handler_quotes_the_program_and_the_link():
    source = link_install._applescript('/opt/my "tools"/anka')
    assert "on open location theURL" in source
    assert "quoted form of theURL" in source
    assert '\\"tools\\"' in source


@pytest.mark.skipif(not OSASCRIPT, reason="osascript is a macOS tool")
def test_the_handler_passes_a_hostile_link_as_one_word(tmp_path):
    """Run the handler through osascript with a fake anka in a made home: no quote or $() acts."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    out = tmp_path / "args.txt"
    fake = bin_dir / "anka"
    fake.write_text(
        '#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done > "' + str(out) + '"\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    url = 'anka://open?project=/tmp/x y&prompt=a "b" $(touch ' + str(tmp_path / "pwn") + ") `id` c"
    source = link_install._applescript(str(fake))
    escaped = url.replace("\\", "\\\\").replace('"', '\\"')
    script = tmp_path / "run.applescript"
    script.write_text(source + '\nopen location "' + escaped + '"\n', encoding="utf-8")
    subprocess.run([OSASCRIPT, str(script)], check=True, timeout=60)
    for _ in range(100):
        if out.exists() and out.read_text(encoding="utf-8").count("\n") >= 2:
            break
        time.sleep(0.1)
    assert out.read_text(encoding="utf-8").split("\n")[:2] == ["link", url]
    assert not (tmp_path / "pwn").exists()


def test_windows_writes_the_current_user_registry_only(tmp_path):
    fake = FakeWinreg()
    link_install.install(PROGRAM, tmp_path, "win32", yes, winreg=fake)
    assert fake.values[("HKCU\\Software\\Classes\\anka", "")] == "URL:anka Protocol"
    assert fake.values[("HKCU\\Software\\Classes\\anka", "URL Protocol")] == ""
    command = fake.values[("HKCU\\Software\\Classes\\anka\\shell\\open\\command", "")]
    assert command == f'"{PROGRAM}" link "%1"'
    assert all(key.startswith("HKCU\\") for key, _ in fake.values)


def test_remove_takes_back_only_what_install_writes(tmp_path):
    link_install.install(PROGRAM, tmp_path, "linux", yes, which=lambda n: None)
    keep = tmp_path / "keep.txt"
    keep.write_text("mine", encoding="utf-8")
    removed = link_install.remove(tmp_path, "linux")
    assert len(removed) == 1 and not Path(removed[0]).exists()
    assert keep.read_text(encoding="utf-8") == "mine"
    assert link_install.status(tmp_path, "linux").endswith("not set up for Anka.")


@needs_osa
def test_macos_and_windows_removal(tmp_path):
    link_install.install(PROGRAM, tmp_path, "darwin", yes)
    assert link_install.remove(tmp_path, "darwin") == [
        str(tmp_path / "Applications" / "Anka Link.app")
    ]
    fake = FakeWinreg()
    link_install.install(PROGRAM, tmp_path, "win32", yes, winreg=fake)
    assert link_install.status(tmp_path, "win32", winreg=fake).endswith("opened by Anka.")
    link_install.remove(tmp_path, "win32", winreg=fake)
    assert link_install.status(tmp_path, "win32", winreg=fake).endswith("not set up for Anka.")


def test_the_program_must_be_on_the_path():
    with pytest.raises(ValueError):
        link_install.program_path(lambda name: None)
    assert link_install.program_path(lambda name: PROGRAM) == PROGRAM


@pytest.mark.parametrize(
    "sentence",
    ["open anka links with Anka", "anka bağlantılarını Anka açsın"],
)
def test_a_plain_sentence_asks_for_the_setup(sentence):
    assert LINK_SETUP.fullmatch(sentence)
    assert pick(sentence) == ("link_setup", "")
