# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka feedback: the words and the facts go to a file that is shown first; nothing is sent."""

import datetime as dt
import socket
import subprocess

import pytest
from typer.testing import CliRunner

from anka.cli import bug_report, feedback
from anka.cli.main import app

NOW = dt.datetime(2026, 1, 2, 3, 4, 5)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "anka"))
    monkeypatch.setattr(bug_report.Path, "home", classmethod(lambda cls: tmp_path / "home"))

    # Nothing may reach the network while these tests run.
    def refuse(*_args, **_kwargs):
        raise AssertionError("feedback must not open a connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(subprocess, "Popen", refuse)


def test_the_words_come_first_and_the_facts_follow():
    text = feedback.build("the console is nice", NOW)
    assert text.startswith("Anka Code feedback\n\nthe console is nice\n")
    assert "Anka Code bug report" in text


def test_empty_words_are_refused():
    with pytest.raises(ValueError):
        feedback.build("   ", NOW)


def test_a_key_typed_in_the_words_is_masked():
    text = feedback.build("my key is sk-ant-api03-SECRETVALUE123456 please", NOW)
    assert "SECRETVALUE" not in text
    assert "[redacted]" in text


def test_the_home_folder_in_the_words_is_shown_as_tilde(tmp_path):
    text = feedback.build(f"look at {tmp_path / 'home'}/x.py", NOW)
    assert str(tmp_path / "home") not in text
    assert "~/x.py" in text


def test_a_hostile_control_character_is_removed():
    text = feedback.build("ok\x07\x1b[31m red", NOW)
    assert "\x07" not in text and "\x1b" not in text


def test_the_command_shows_and_writes_without_sending(tmp_path):
    result = CliRunner().invoke(app, ["feedback", "nice", "work"], input="n\n")
    assert result.exit_code == 0, result.output
    assert "Feedback written, nothing sent" in result.output
    written = list((tmp_path / "anka" / "feedback").glob("feedback-*.txt"))
    assert len(written) == 1
    assert written[0].read_text(encoding="utf-8").startswith("Anka Code feedback\n\nnice work")


def test_the_command_without_words_is_refused(tmp_path):
    result = CliRunner().invoke(app, ["feedback"])
    assert result.exit_code == 2


def test_an_unwritable_folder_is_a_failure(tmp_path):
    (tmp_path / "anka").mkdir()
    (tmp_path / "anka" / "feedback").write_text("in the way", encoding="utf-8")
    result = CliRunner().invoke(app, ["feedback", "hello"], input="n\n")
    assert result.exit_code == 1


def test_the_issue_holds_only_the_words_the_version_and_the_system_name(tmp_path, monkeypatch):
    import platform
    from urllib.parse import parse_qs, urlparse

    monkeypatch.setattr(platform, "system", lambda: "Linux")
    url = feedback.issue_url(
        f"great tool, log says {tmp_path / 'home'}/x.log api_key=sk-ant-api03-SECRETVALUE1"
    )
    query = parse_qs(urlparse(url).query)
    body = query["body"][0]
    assert urlparse(url).netloc == "github.com"
    assert "SECRETVALUE" not in body and str(tmp_path / "home") not in body
    assert "great tool" in body and "Linux" in body
    assert "Traceback" not in body and "anka.log" not in body.lower().replace("x.log", "")


def test_the_issue_words_are_cut_to_a_safe_length():
    url = feedback.issue_url("a" * 5_000)
    assert len(url) < 2_500


def test_a_yes_opens_the_browser_and_a_no_does_not(tmp_path, monkeypatch):
    import webbrowser

    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)
    assert CliRunner().invoke(app, ["feedback", "hello"], input="n\n").exit_code == 0
    assert opened == []
    assert CliRunner().invoke(app, ["feedback", "hello"], input="y\n").exit_code == 0
    assert len(opened) == 1 and opened[0].startswith(feedback.ISSUES)
