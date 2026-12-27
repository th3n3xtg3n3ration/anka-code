# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka bug-report: one redacted file, shown first, no network and no key in it."""

import datetime as dt
import logging
import os
import stat

import pytest
from typer.testing import CliRunner

from anka.cli import bug_report, log_cmd
from anka.cli.main import app


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    monkeypatch.setattr(bug_report.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    yield
    log_cmd.uninstall()
    logging.getLogger(log_cmd.LOGGER).setLevel(logging.NOTSET)


NOW = dt.datetime(2026, 1, 2, 3, 4, 5)


def test_the_report_names_the_version_and_the_system():
    text = bug_report.build(NOW)
    assert "version:" in text
    assert "created: 2026-01-02 03:04:05" in text
    assert "(nothing recorded yet)" in text


def test_keys_and_the_home_folder_are_not_in_the_report(tmp_path):
    with pytest.raises(KeyError):
        with log_cmd.run():
            logging.getLogger("anka.x").warning(
                "provider refused: api_key=sk-ant-api03-SECRETVALUE123456"
            )
            raise KeyError("the request was write my diary")
    logging.getLogger("anka.x").warning(f"could not read {tmp_path / 'home'}/notes.txt")
    text = bug_report.build(NOW)
    assert "SECRETVALUE" not in text
    assert str(tmp_path / "home") not in text
    assert "~/notes.txt" in text
    assert "end with code 1" in text


def test_a_broken_log_line_does_not_stop_the_report(tmp_path):
    log_cmd.path().parent.mkdir(parents=True, exist_ok=True)
    log_cmd.path().write_bytes(b"\xff\xfe broken \x00 line\n")
    text = bug_report.build(NOW)
    assert "broken" in text


def test_the_file_is_written_after_the_text_is_shown_and_is_private(tmp_path):
    target = tmp_path / "out" / "report.txt"
    written = bug_report.write("hello\n", target)
    assert written == target
    assert target.read_text(encoding="utf-8") == "hello\n"
    assert not [p for p in target.parent.iterdir() if p.name.startswith(".")]


def test_an_interrupted_write_keeps_the_old_file(tmp_path, monkeypatch):
    target = tmp_path / "report.txt"
    target.write_text("old\n", encoding="utf-8")

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken_replace)
    with pytest.raises(OSError):
        bug_report.write("new\n", target)
    assert target.read_text(encoding="utf-8") == "old\n"
    assert not [p for p in tmp_path.iterdir() if ".anka-" in p.name]


@pytest.mark.skipif(os.name == "nt", reason="file modes are not kept on Windows")
def test_the_report_file_is_only_for_its_user(tmp_path):
    target = bug_report.write("x\n", tmp_path / "r.txt")
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_the_command_shows_the_report_and_writes_it(tmp_path):
    result = CliRunner().invoke(app, ["bug-report", "--file", str(tmp_path / "bug.txt")])
    assert result.exit_code == 0, result.output
    assert "Anka Code bug report" in result.output
    assert (tmp_path / "bug.txt").read_text(encoding="utf-8").startswith("Anka Code bug report")


def test_the_command_without_a_file_uses_the_anka_folder(tmp_path):
    result = CliRunner().invoke(app, ["bug-report"])
    assert result.exit_code == 0, result.output
    written = list((tmp_path / "anka" / "reports").glob("bug-report-*.txt"))
    assert len(written) == 1


def test_a_folder_that_cannot_be_written_is_a_failure(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    result = CliRunner().invoke(app, ["bug-report", "--file", str(blocker / "x.txt")])
    assert result.exit_code == 1


def test_a_secret_already_in_the_log_file_is_masked_again(tmp_path):
    # A log written by an older Anka, or edited by hand, is redacted here too.
    log_cmd.path().parent.mkdir(parents=True, exist_ok=True)
    log_cmd.path().write_text(
        "2026-01-02 03:04:05 WARNING x token=ghp_ABCDEFGHIJKLMNOPQRSTUV\n", encoding="utf-8"
    )
    text = bug_report.build(NOW)
    assert "ABCDEFGHIJKLMNOPQRSTUV" not in text
    assert "[redacted]" in text
