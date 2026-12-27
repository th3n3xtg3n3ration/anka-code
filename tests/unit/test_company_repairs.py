# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules that fail closed in a trusted folder, and that hold at every door.

Who could abuse it: a broken or unsigned rules file that drops the rules quietly; a symbolic
link put in place of a rules file; an allowed_signers file that anyone can write; a folder whose
parent a user can rename; a layer's ask that a user's allow overrides; a budget raised again by a
command or a queued task; a log turned off although a rule keeps it on; a secret in a command
written to the log.
"""

import os
from types import SimpleNamespace

import pytest

from anka.cli.config.manager import ConfigError, ConfigManager
from anka.company import rules

REAL_READ_FOLDER = rules.read_folder
FILES = {"computer.yaml", "company.yaml", "company.yaml.sig", "allowed_signers"}


def _info(owner=0, mode=0o100644, folder_mode=0o40755, user_owned=()):
    def info(path):
        if path.name in user_owned:
            return SimpleNamespace(st_uid=501, st_mode=mode)
        if path.name in FILES:
            return SimpleNamespace(st_uid=owner, st_mode=mode)
        return SimpleNamespace(st_uid=owner, st_mode=folder_mode)

    return info


def _folder(tmp_path, computer=None):
    folder = tmp_path / "admin"
    folder.mkdir()
    if computer is not None:
        (folder / "computer.yaml").write_text(computer, encoding="utf-8")
    return folder


# 1. A broken file in a trusted folder stops work at every door.


def test_a_broken_computer_file_in_a_trusted_folder_is_an_error_not_a_note(tmp_path):
    folder = _folder(tmp_path, "deny: 5\nnope: 1\n")
    reading = rules.read_folder(folder, "linux", _info())
    assert reading.layers == [] and reading.errors
    assert reading.errors[0].startswith("Computer rules cannot be used")


def test_settings_refuse_to_load_when_a_trusted_rules_file_is_broken(tmp_path, monkeypatch):
    folder = _folder(tmp_path, "deny: 5\n")
    monkeypatch.setattr(rules, "machine_folder", lambda *a, **k: folder)
    monkeypatch.setattr(
        rules, "read_folder", lambda path, *a, **k: REAL_READ_FOLDER(path, "linux", _info())
    )
    with pytest.raises(ConfigError, match="Work stops") as caught:
        ConfigManager(workspace_path=tmp_path / "project").load_config()
    assert "computer.yaml" in str(caught.value)


def test_status_still_runs_and_shows_the_broken_file(tmp_path, monkeypatch):
    from anka.company.cli import status_lines

    folder = _folder(tmp_path, "deny: 5\n")
    monkeypatch.setattr(rules, "machine_folder", lambda *a, **k: folder)
    monkeypatch.setattr(
        rules, "read_folder", lambda path, *a, **k: REAL_READ_FOLDER(path, "linux", _info())
    )
    lines = status_lines()
    assert any(
        "Work stops until this is mended" in line and "computer.yaml" in line for line in lines
    )


def test_an_untrusted_folder_is_only_a_note_and_never_blocks_the_user(tmp_path, monkeypatch):
    folder = _folder(tmp_path, "deny: ['fetch:evil.example']\n")
    monkeypatch.setattr(rules, "machine_folder", lambda *a, **k: folder)
    monkeypatch.setattr(
        rules,
        "read_folder",
        lambda path, *a, **k: REAL_READ_FOLDER(path, "linux", _info(folder_mode=0o40777)),
    )
    settings = ConfigManager(workspace_path=tmp_path / "project").load_config()
    assert "fetch:evil.example" not in settings.permissions.deny


# 2. Symbolic links, the signers file, and the parents of the folder.


def test_a_symbolic_link_in_place_of_a_rules_file_is_refused(tmp_path):
    folder = _folder(tmp_path)
    real = tmp_path / "elsewhere.yaml"
    real.write_text("deny: ['write:x']\n", encoding="utf-8")
    os.symlink(real, folder / "computer.yaml")
    reading = rules.read_folder(folder, "linux", _info())
    assert reading.layers == [] and any("symbolic link" in error for error in reading.errors)


def test_an_allowed_signers_file_not_owned_by_the_administrator_is_refused(tmp_path):
    folder = _folder(tmp_path)
    (folder / "company.yaml").write_text("max_usd_per_task: 1\n", encoding="utf-8")
    (folder / "company.yaml.sig").write_bytes(b"x")
    (folder / "allowed_signers").write_text("admin key\n", encoding="utf-8")
    reading = rules.read_folder(folder, "linux", _info(user_owned=("allowed_signers",)))
    assert reading.layers == [] and any("allowed_signers" in error for error in reading.errors)


def test_a_company_file_in_a_folder_whose_signers_are_a_link_is_refused(tmp_path):
    folder = _folder(tmp_path)
    real = tmp_path / "signers"
    real.write_text("admin key\n", encoding="utf-8")
    os.symlink(real, folder / "allowed_signers")
    (folder / "company.yaml").write_text("max_usd_per_task: 1\n", encoding="utf-8")
    (folder / "company.yaml.sig").write_bytes(b"x")
    reading = rules.read_folder(folder, "linux", _info())
    assert reading.layers == [] and any("symbolic link" in error for error in reading.errors)


def test_a_folder_under_a_user_owned_parent_is_refused(tmp_path):
    folder = tmp_path / "rules"
    folder.mkdir()
    problem = rules.folder_problem(folder, "linux", _info_parent(tmp_path))
    assert problem and "is not owned by the administrator" in problem


def _info_parent(parent):
    def info(path):
        if path == parent:
            return SimpleNamespace(st_uid=501, st_mode=0o40755)
        return SimpleNamespace(st_uid=0, st_mode=0o40755)

    return info


def test_a_folder_that_is_itself_a_link_is_refused(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    os.symlink(real, link)
    assert rules.folder_problem(link, "linux", _info()) == "the folder is a symbolic link"


# 3. The company file is checked and parsed as the same bytes.


def test_the_company_file_is_parsed_from_the_bytes_that_were_verified(tmp_path, monkeypatch):
    folder = _folder(tmp_path)
    (folder / "company.yaml").write_text("max_usd_per_task: 1\n", encoding="utf-8")
    (folder / "company.yaml.sig").write_bytes(b"x")
    (folder / "allowed_signers").write_text("admin key\n", encoding="utf-8")
    checked = {}

    def verify(data, signature, signers, which=None, runner=None):
        checked["data"] = data
        (folder / "company.yaml").write_text(
            "max_usd_per_task: 500\n", encoding="utf-8"
        )  # Changed late.
        return None

    monkeypatch.setattr(rules, "signature_problem", verify)
    reading = rules.read_folder(folder, "linux", _info())
    assert reading.errors == []
    assert reading.layers[0].rules.max_usd_per_task == 1  # Not 500: what was checked is used.
    assert checked["data"] == b"max_usd_per_task: 1\n"
