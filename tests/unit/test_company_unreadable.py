# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A rules folder or file the user cannot read is an error, not a silence.

Who could abuse it: an administrator who makes the rules readable only to root; a user who
makes a rules file unreadable hoping that its rules vanish. In a trusted folder the work stops and
the sentence names the path; in an untrusted folder it is only a note and never blocks the user.
"""

import os
from types import SimpleNamespace

import pytest

from anka.agent import trust
from anka.cli.config.manager import ConfigError, ConfigManager
from anka.company import rules

ROOT_OWNED = SimpleNamespace(st_uid=0, st_mode=0o40755)


def _info(folder_owner=0, folder_mode=0o40755):
    def info(path):
        if path.name in {"computer.yaml", "company.yaml", "company.yaml.sig", "allowed_signers"}:
            return SimpleNamespace(st_uid=0, st_mode=0o100644)
        return SimpleNamespace(st_uid=folder_owner, st_mode=folder_mode)

    return info


needs_user = pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="root reads everything; the test needs an ordinary user",
)


@pytest.fixture
def closed_folder(tmp_path):
    folder = tmp_path / "admin"
    folder.mkdir()
    (folder / "computer.yaml").write_text("deny: ['fetch:evil.example']\n", encoding="utf-8")
    yield folder
    folder.chmod(0o755)  # So that the test folder can be removed again.


@needs_user
def test_a_folder_the_user_cannot_open_stops_work_and_names_it(closed_folder):
    closed_folder.chmod(0o000)
    reading = rules.read_folder(closed_folder, "linux", _info())
    assert reading.layers == []
    assert reading.errors and str(closed_folder) in reading.errors[0]
    assert "the administrator has to make it readable" in reading.errors[0]


@needs_user
def test_a_rules_file_the_user_cannot_read_stops_work_and_names_it(closed_folder):
    (closed_folder / "computer.yaml").chmod(0o000)
    reading = rules.read_folder(closed_folder, "linux", _info())
    assert reading.layers == []
    assert any("computer.yaml" in error and "readable" in error for error in reading.errors)


@needs_user
def test_settings_refuse_to_load_when_the_folder_cannot_be_read(
    closed_folder, tmp_path, monkeypatch
):
    closed_folder.chmod(0o000)
    monkeypatch.setattr(rules, "machine_folder", lambda *a, **k: closed_folder)
    real = rules.read_folder
    monkeypatch.setattr(rules, "read_folder", lambda path, *a, **k: real(path, "linux", _info()))
    monkeypatch.setattr(trust, "allowed", lambda path: True)
    with pytest.raises(ConfigError, match="Work stops") as caught:
        ConfigManager(workspace_path=tmp_path / "project").load_config()
    assert str(closed_folder) in str(caught.value)


@needs_user
def test_an_untrusted_folder_the_user_cannot_open_is_only_a_note(closed_folder):
    closed_folder.chmod(0o000)
    reading = rules.read_folder(closed_folder, "linux", _info(folder_owner=501))
    assert reading.errors == []
    assert reading.notes and "not used" in reading.notes[0]


def test_a_missing_folder_is_still_nothing_and_not_an_error(tmp_path):
    reading = rules.read_folder(tmp_path / "absent", "linux", _info())
    assert reading.errors == [] and reading.notes == [] and reading.layers == []
