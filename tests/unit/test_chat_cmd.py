# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests for `anka chat` in the terminal: setup refusals, members, proposals and the command line."""

from __future__ import annotations

import time
from pathlib import Path
from typing import List

import pytest
from typer.testing import CliRunner

from anka.cli import chat_cmd, chat_team, language
from anka.cli.chat_rules import Held, held_path
from anka.cli.credentials import CredentialManager
from anka.cli.main import app


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    yield folder
    language.use("en")


def capture() -> tuple:
    lines: List[str] = []
    return lines, lines.append


def test_asking_for_a_proposal_that_is_not_there_says_so():
    lines, echo = capture()
    assert chat_cmd.main(["pending"], Path.cwd(), echo, lambda q: "", lambda q: True) == 0
    assert lines == ["No proposal waits for you."]
    lines.clear()
    assert chat_cmd.main(["approve", "3"], Path.cwd(), echo, lambda q: "", lambda q: True) == 0
    assert lines == ["No proposal #3."]


def test_the_owner_sees_and_refuses_a_held_proposal(tmp_path):
    Held(held_path()).add("slack", str(tmp_path), "Ali U7", "delete the cache")
    lines, echo = capture()
    chat_cmd.main(["pending"], tmp_path, echo, lambda q: "", lambda q: True)
    assert lines and lines[0].startswith("#1 [slack] Ali U7: delete the cache")
    lines.clear()
    chat_cmd.main(["refuse", "1"], tmp_path, echo, lambda q: "", lambda q: True)
    assert lines == ["Dropped #1."]
    assert Held(held_path()).items() == []


def test_members_are_named_listed_and_removed(tmp_path):
    lines, echo = capture()
    assert (
        chat_cmd.main(
            ["members", "slack", "add", "U7"], tmp_path, echo, lambda q: "", lambda q: True
        )
        == 0
    )
    assert lines[-1] == "Members of slack: 1."
    lines.clear()
    chat_cmd.main(["members", "slack", "list"], tmp_path, echo, lambda q: "", lambda q: True)
    assert lines == ["U7"]
    lines.clear()
    chat_cmd.main(
        ["members", "slack", "remove", "U7"], tmp_path, echo, lambda q: "", lambda q: True
    )
    assert lines[-1] == "Members of slack: 0."


def test_a_wrong_command_shows_the_usage(tmp_path):
    lines, echo = capture()
    assert chat_cmd.main([], tmp_path, echo, lambda q: "", lambda q: True) == 1
    assert lines[0].startswith("Use: anka chat setup|run|off")
    assert (
        chat_cmd.main(
            ["members", "matrix", "add", "x"], tmp_path, echo, lambda q: "", lambda q: True
        )
        == 1
    )


def test_tokens_of_the_wrong_shape_are_not_kept(tmp_path):
    lines, echo = capture()
    assert (
        chat_cmd.main(["setup", "slack"], tmp_path, echo, lambda q: "not-a-token", lambda q: True)
        == 1
    )
    assert lines == ["These are not the tokens of slack. Nothing was saved."]
    assert CredentialManager().get_key("slack_app") is None


def test_setup_of_an_unknown_app_is_refused(tmp_path):
    lines, echo = capture()
    assert chat_cmd.main(["setup", "signal"], tmp_path, echo, lambda q: "", lambda q: True) == 1
    assert lines == ["Use: anka chat setup slack or discord"]


def test_run_with_nothing_set_up_says_how(tmp_path):
    lines, echo = capture()
    assert chat_cmd.main(["run"], tmp_path, echo, lambda q: "", lambda q: True) == 1
    assert lines == ["No chat app is set up. Run: anka chat setup slack"]


def test_off_removes_the_pairing_and_the_tokens(tmp_path, monkeypatch):
    CredentialManager().set_key("discord", "x" * 30)
    chat_team.save_state("discord", {"owner": "111", "members": []})
    lines, echo = capture()
    assert chat_cmd.main(["off", "discord"], tmp_path, echo, lambda q: "", lambda q: True) == 0
    assert CredentialManager().get_key("discord") is None
    state = chat_team.load_state("discord")
    assert state["owner"] == "" and state["members"] == []
    assert lines == ["discord is off: the tokens and the pairing are deleted."]


def test_the_command_line_runs_the_same_actions():
    result = CliRunner().invoke(app, ["chat", "pending"])
    assert result.exit_code == 0
    assert "No proposal waits for you." in result.output
    assert CliRunner().invoke(app, ["chat", "setup", "teams"]).exit_code == 1


def test_sending_a_file_needs_the_app_to_be_set_up_first(tmp_path):
    lines, echo = capture()
    (tmp_path / "plan.md").write_text("x", encoding="utf-8")
    assert (
        chat_cmd.main(
            ["send", "slack", "U7", "plan.md"], tmp_path, echo, lambda q: "", lambda q: True
        )
        == 1
    )
    assert lines == ["slack is not set up. Run: anka chat setup slack"]


def test_a_send_is_not_done_without_the_yes(tmp_path, monkeypatch):
    (tmp_path / "plan.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr(
        chat_cmd, "_link", lambda app: object()
    )  # A link is there, the owner says no.
    lines, echo = capture()
    assert (
        chat_cmd.main(
            ["send", "discord", "U7", "plan.md"], tmp_path, echo, lambda q: "", lambda q: False
        )
        == 1
    )
    assert lines[-1] == "Nothing was sent."


def test_ctrl_c_ends_the_run_quietly_and_stops_the_listeners(monkeypatch, tmp_path):
    from anka.cli import chat_cmd

    seen = {}
    monkeypatch.setattr(chat_cmd, "_link", lambda app: object() if app == "slack" else None)
    monkeypatch.setattr(
        chat_cmd, "load_state", lambda app: {"owner": "U1", "members": [], "dm": "D1"}
    )

    def fake_run_app(app, workspace, link, echo, should_stop):
        seen["stop"] = should_stop
        while not should_stop():
            time.sleep(0.01)

    def interrupted(threads, should_stop):
        raise KeyboardInterrupt

    monkeypatch.setattr(chat_cmd, "run_app", fake_run_app)
    monkeypatch.setattr(chat_cmd, "_wait", interrupted)
    lines = []
    assert chat_cmd.run(tmp_path, lines.append) == 0
    assert seen["stop"]() is True
    assert lines == []  # Quiet: no message on Ctrl+C.


def test_the_app_name_of_setup_is_read_in_any_case(tmp_path, monkeypatch):
    from anka.cli import chat_teams

    called = []
    monkeypatch.setattr(
        chat_teams, "setup_teams", lambda echo, secret, ask, workspace: called.append(1) or 0
    )
    lines, echo = capture()
    assert chat_cmd.main(["setup", "Teams"], tmp_path, echo, lambda q: "", lambda q: True) == 0
    assert called == [1]


def test_quiet_hours_are_written_as_a_span_and_bad_hours_refused():
    from anka.cli import chat_cmd

    assert chat_cmd.quiet_span(23, 7) == "23:00-07:00"
    with pytest.raises(ValueError):
        chat_cmd.quiet_span(25, 7)
    with pytest.raises(ValueError):
        chat_cmd.quiet_span(7, 7)


def test_the_chat_screen_is_at_most_eight_lines(home, tmp_path, monkeypatch):
    from anka.cli import chat_cmd

    monkeypatch.setattr(chat_cmd, "connected", lambda app: app in ("slack", "telegram"))
    lines = chat_cmd.status_lines(tmp_path, {"slack"}, "23:00-07:00")
    assert len(lines) <= 8
    text = "\n".join(lines)
    assert "Slack: connected, listening" in text
    assert "Telegram: connected, not listening" in text
    assert "Discord: not connected" in text
    assert "Quiet hours: 23:00-07:00" in text
    assert "Waiting to be sent: 0" in text


def test_news_to_me_reaches_each_connected_app_and_drop_asks_nothing_itself(
    home, tmp_path, monkeypatch
):
    from anka.cli import chat_cmd
    from anka.cli.chat_outbox import Outbox, waiting

    monkeypatch.setattr(chat_cmd, "connected", lambda app: app == "slack")
    lines, echo = capture()
    chat_team.save_state(
        "slack", {"owner": "U1", "members": [], "dm": "D1", "approvals": False, "news": "C9"}
    )
    assert chat_cmd.main(["news", "me"], tmp_path, echo, lambda q: "", lambda q: True) == 0
    assert chat_team.load_state("slack")["news"] == ""
    Outbox().keep("slack", "D1", "waiting one")
    assert len(waiting("slack")) == 1
    assert chat_cmd.drop_waiting(echo) == 0
    assert waiting() == []
