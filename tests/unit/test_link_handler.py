# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The link files for Linux and Windows: written into a chosen folder, never installed."""

import configparser
import os

import pytest

from anka.cli import link_handler


def test_the_linux_entry_hands_anka_links_to_anka_link(tmp_path):
    written = link_handler.write_files(tmp_path, "/opt/anka/bin/anka")
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(written["linux"], encoding="utf-8")
    entry = parser["Desktop Entry"]
    assert entry["Exec"] == '"/opt/anka/bin/anka" link %u'
    assert entry["MimeType"] == "x-scheme-handler/anka;"
    assert entry["Type"] == "Application" and entry["NoDisplay"] == "true"


def test_a_program_path_with_spaces_stays_one_quoted_word(tmp_path):
    written = link_handler.write_files(tmp_path, '/Users/me/My Tools/anka "beta"')
    text = written["linux"].read_text(encoding="utf-8")
    assert 'Exec="/Users/me/My Tools/anka \\"beta\\"" link %u' in text


def test_the_windows_file_is_a_current_user_registry_file_with_crlf(tmp_path):
    written = link_handler.write_files(tmp_path, r"C:\Program Files\Anka\anka.exe")
    raw = written["windows"].read_bytes()
    assert raw.startswith(b"Windows Registry Editor Version 5.00\r\n")
    text = raw.decode("utf-8")
    assert "[HKEY_CURRENT_USER\\Software\\Classes\\anka\\shell\\open\\command]" in text
    assert "HKEY_LOCAL_MACHINE" not in text
    assert r'@="\"C:\\Program Files\\Anka\\anka.exe\" link \"%1\""' in text
    assert "\r\n" in text and "\n" not in text.replace("\r\n", "")


def test_only_the_two_files_are_written_and_nothing_is_installed(tmp_path):
    link_handler.write_files(tmp_path, "anka")
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        link_handler.DESKTOP_NAME,
        link_handler.REGISTRY_NAME,
    ]


@pytest.mark.skipif(os.name == "nt", reason="file modes are not kept on Windows")
def test_the_linux_entry_is_readable_and_not_executable(tmp_path):
    written = link_handler.write_files(tmp_path, "anka")
    assert oct(written["linux"].stat().st_mode & 0o777) == "0o644"


@pytest.mark.parametrize("program", ["", "anka\nrm -rf /", "anka\x00", "x" * 400])
def test_a_program_that_is_not_one_plain_line_is_refused(tmp_path, program):
    with pytest.raises(ValueError):
        link_handler.write_files(tmp_path, program)
    assert list(tmp_path.iterdir()) == []


def test_a_folder_that_is_not_there_is_refused(tmp_path):
    with pytest.raises(ValueError):
        link_handler.write_files(tmp_path / "missing", "anka")


def test_an_old_file_stays_whole_when_a_write_is_cut_short(tmp_path, monkeypatch):
    link_handler.write_files(tmp_path, "anka")
    before = (tmp_path / link_handler.DESKTOP_NAME).read_bytes()

    def broken(target, data):
        raise OSError("the disk was full")

    monkeypatch.setattr(link_handler, "atomic_write", broken)
    with pytest.raises(OSError):
        link_handler.write_files(tmp_path, "anka-new")
    assert (tmp_path / link_handler.DESKTOP_NAME).read_bytes() == before
