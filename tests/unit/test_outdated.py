# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka config outdated: saved settings that hold an old default, matched exactly."""

from typer.testing import CliRunner

from anka.cli import outdated
from anka.cli.main import app

RETIRED = {"budget.max_usd_per_task": {2.0: "0.30.0"}, "git.auto_commit": {True: "0.31.0"}}


def test_the_table_starts_empty_so_nothing_is_flagged():
    assert outdated.RETIRED == {}
    assert outdated.find({"budget": {"max_usd_per_task": 2.0}}) == []


def test_a_saved_old_default_is_found_with_its_version_and_nested_names():
    found = outdated.find({"budget": {"max_usd_per_task": 2.0}, "other": 1}, RETIRED)
    assert found == [("budget.max_usd_per_task", 2.0, "0.30.0")]


def test_a_value_of_another_type_is_not_taken_for_the_old_default():
    assert outdated.find({"budget": {"max_usd_per_task": 2}}, RETIRED) == []
    assert outdated.find({"git": {"auto_commit": 1}}, RETIRED) == []
    assert outdated.find({"git": {"auto_commit": "true"}}, RETIRED) == []


def test_a_new_value_and_a_hostile_shape_are_left_alone():
    assert outdated.find({"budget": {"max_usd_per_task": 5.0}}, RETIRED) == []
    assert outdated.find({"budget": ["2.0"], "git": None}, RETIRED) == []


def test_scan_reads_the_global_file_and_names_the_file(tmp_path, monkeypatch):
    home = tmp_path / "anka"
    home.mkdir()
    (home / "anka.yaml").write_text("git:\n  auto_commit: true\n", encoding="utf-8")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    monkeypatch.setattr(outdated, "RETIRED", RETIRED)
    lines, problems = outdated.scan(tmp_path / "project")
    assert problems == []
    assert len(lines) == 1
    assert "git.auto_commit = True (default changed in 0.31.0)" in lines[0]


def test_a_broken_settings_file_is_a_problem_not_a_crash(tmp_path, monkeypatch):
    home = tmp_path / "anka"
    home.mkdir()
    (home / "anka.yaml").write_text("budget: [unclosed\n", encoding="utf-8")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    lines, problems = outdated.scan(tmp_path / "project")
    assert lines == []
    assert len(problems) == 1


def test_the_command_says_when_nothing_is_outdated(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    result = CliRunner().invoke(app, ["config", "outdated"])
    assert result.exit_code == 0, result.output
    assert "No saved setting holds an old default" in result.output


def test_the_command_exits_1_for_a_broken_file(tmp_path, monkeypatch):
    home = tmp_path / "anka"
    home.mkdir()
    (home / "anka.yaml").write_text("budget: [unclosed\n", encoding="utf-8")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    result = CliRunner().invoke(app, ["config", "outdated"])
    assert result.exit_code == 1
