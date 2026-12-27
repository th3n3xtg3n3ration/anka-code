# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Where the machine's rules are on Windows: the system says, never the environment.

Who could abuse it: a user who sets the ProgramData variable to an empty folder of their own, so
that the company rules seem to be absent; a system where the folder cannot be found, which must
refuse work instead of falling back to a guess. The stand-in tests run on every system; the one
that asks Windows itself runs only on Windows.
"""

import os
import sys

import pytest

from anka.agent import trust
from anka.cli.config.manager import ConfigError, ConfigManager
from anka.company import rules
from anka.company.rules import RulesError

REAL_MACHINE_FOLDER = rules.machine_folder


def test_the_environment_variable_is_not_used_when_the_system_answers(tmp_path, monkeypatch):
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("ProgramData", str(empty))
    found = rules.machine_folder("win32", program_data=lambda: "C:/Real/ProgramData")
    assert found.name == "Anka" and "Real" in str(found)
    assert str(empty) not in str(found)


def test_a_system_that_cannot_say_where_programdata_is_refuses_work(monkeypatch):
    def cannot():
        raise RulesError("the ProgramData folder cannot be found, so no rules are used")

    with pytest.raises(RulesError):
        rules.machine_folder("win32", program_data=cannot)
    monkeypatch.setattr(
        rules, "machine_folder", lambda *a, **k: REAL_MACHINE_FOLDER("win32", program_data=cannot)
    )
    reading = rules.reading_for_run()
    assert reading.errors and "cannot be found" in reading.errors[0]


def test_settings_stop_when_the_machine_folder_cannot_be_found(tmp_path, monkeypatch):
    def cannot():
        raise RulesError("the ProgramData folder cannot be found, so no rules are used")

    monkeypatch.setattr(
        rules, "machine_folder", lambda *a, **k: REAL_MACHINE_FOLDER("win32", program_data=cannot)
    )
    monkeypatch.setattr(trust, "allowed", lambda path: True)
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    with pytest.raises(ConfigError, match="Work stops"):
        ConfigManager(workspace_path=tmp_path / "project").load_config()


def test_status_still_runs_when_the_folder_cannot_be_found(monkeypatch):
    from anka.company.cli import status_lines

    def cannot():
        raise RulesError("the ProgramData folder cannot be found, so no rules are used")

    monkeypatch.setattr(
        rules, "machine_folder", lambda *a, **k: REAL_MACHINE_FOLDER("win32", program_data=cannot)
    )
    lines = status_lines()
    assert any("cannot be found" in line for line in lines)


@pytest.mark.skipif(sys.platform == "win32", reason="this checks that other systems refuse")
def test_off_windows_the_system_question_is_refused_not_guessed():
    with pytest.raises(RulesError):
        rules.windows_program_data()


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows can answer for ProgramData")
def test_on_windows_the_system_gives_an_existing_programdata_folder():
    found = rules.windows_program_data()
    assert os.path.isdir(found)
    assert os.path.basename(found).lower() == "programdata"
