# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Files that go to a person in Slack or Discord: what may go, the yes, and the uploads themselves."""

from __future__ import annotations

import os
from pathlib import Path
from typing import List

import pytest

from anka.cli import chat_files, language
from anka.cli.chat_discord import DiscordLink
from anka.cli.chat_files import check_file, send_file
from anka.cli.chat_slack import SlackLink
from anka.cli.chat_team import ChatError, Link
from tests.chat_fakes import JsonFake

TOKEN = "MTIzNDU2Nzg5MC.abcdef.ghijklmnopqrstuvwxyz0123456789"
APP_TOKEN = "xapp-" + "1-A0TEST-1234567890-abcdefghijklmnop"
BOT_TOKEN = "xoxb-" + "1234567890-abcdefghijklmnopqrstuvwx"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    yield folder
    language.use("en")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


class RecordingLink(Link):
    app = "slack"

    def __init__(self, fail: bool = False) -> None:
        self.sent: List[tuple] = []
        self.fail = fail

    def send_file(self, who, name, data, comment=""):
        if self.fail:
            raise ChatError("Slack refused the upload")
        self.sent.append((who, name, data))


def test_a_plain_file_of_the_project_goes_with_its_bytes(project):
    (project / "plan.md").write_bytes(b"# plan\n")
    resolved, data = check_file(project / "plan.md", project)
    assert resolved.name == "plan.md" and data == b"# plan\n"


@pytest.mark.parametrize(
    "name", [".env", "secrets/notes.txt", "id_rsa", "server.pem", "token.txt", "db.kdbx", ".netrc"]
)
def test_a_file_that_looks_secret_is_never_sent(project, name):
    target = project / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x", encoding="utf-8")
    with pytest.raises(ChatError, match="key, a token or a password"):
        check_file(target, project)


def test_a_link_is_not_followed_out_of_the_project(project, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret plans", encoding="utf-8")
    (project / "notes.txt").symlink_to(outside)
    with pytest.raises(ChatError, match="A link is not sent"):
        check_file(project / "notes.txt", project)


@pytest.mark.skipif(os.name == "nt", reason="Windows needs rights to make links")
def test_a_file_outside_the_project_is_refused(project, tmp_path):
    (tmp_path / "other.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ChatError, match="of this project"):
        check_file(tmp_path / "other.txt", project)


def test_a_folder_or_a_missing_file_is_refused(project):
    (project / "src").mkdir()
    with pytest.raises(ChatError, match="plain file"):
        check_file(project / "src", project)
    with pytest.raises(ChatError, match="no such file"):
        check_file(project / "gone.md", project)


def test_anka_own_folder_is_never_sent(project, home):
    (home / "tasks.db").write_bytes(b"x")
    with pytest.raises(ChatError, match="Anka's own folder"):
        check_file(home / "tasks.db", home)


def test_a_file_over_the_limit_is_refused(project, monkeypatch):
    monkeypatch.setattr(chat_files, "MAX_FILE", 10)
    (project / "big.txt").write_bytes(b"x" * 11)
    with pytest.raises(ChatError, match="bigger than 8 MB"):
        check_file(project / "big.txt", project)


def test_the_file_and_the_person_are_shown_before_the_question(project):
    (project / "plan.md").write_bytes(b"12345")
    lines: List[str] = []
    seen_before_question = {}

    def confirm(question):
        seen_before_question["lines"] = list(lines)
        return False

    link = RecordingLink()
    assert send_file(link, "slack", "U7", "plan.md", project, lines.append, confirm) == 1
    shown = seen_before_question["lines"]
    assert shown == ["File: plan.md (5 bytes). To: U7 in slack."]
    assert link.sent == []  # No yes, nothing sent.


def test_a_yes_sends_the_file_to_the_person(project):
    (project / "plan.md").write_bytes(b"hello")
    link = RecordingLink()
    lines: List[str] = []
    assert send_file(link, "slack", "U7", "plan.md", project, lines.append, lambda q: True) == 0
    assert link.sent == [("U7", "plan.md", b"hello")]
    assert lines[-1] == "Sent plan.md to U7 in slack."


def test_a_failed_upload_says_so_and_nothing_is_claimed(project):
    (project / "plan.md").write_bytes(b"hello")
    lines: List[str] = []
    assert (
        send_file(
            RecordingLink(fail=True),
            "slack",
            "U7",
            "plan.md",
            project,
            lines.append,
            lambda q: True,
        )
        == 1
    )
    assert lines[-1] == "Slack refused the upload"


def test_a_file_name_with_a_path_is_looked_up_in_the_project(project):
    (project / "docs").mkdir()
    (project / "docs" / "a.md").write_bytes(b"a")
    link = RecordingLink()
    assert (
        send_file(link, "discord", "U1", "docs/a.md", project, lambda line: None, lambda q: True)
        == 0
    )
    assert link.sent[0][1] == "a.md"


def slack_fake(upload: str = "stand-in") -> tuple:
    """A Slack stand-in: the upload address is its own, or another host's when upload says so."""
    seen = {"form": None, "upload": None, "complete": None}
    where = {}

    def routes(method, path, headers, body):
        if path == "/api/conversations.open":
            return 200, {"ok": True, "channel": {"id": "D_TEAM"}}
        if path == "/api/files.getUploadURLExternal":
            seen["form"] = body.decode("ascii")
            address = where["base"] + "/upload/v1/abc" if upload == "stand-in" else upload
            return 200, {"ok": True, "upload_url": address, "file_id": "F1"}
        if path == "/upload/v1/abc":
            seen["upload"] = body
            return 200, {}
        if path == "/api/files.completeUploadExternal":
            seen["complete"] = body
            return 200, {"ok": True}
        return 404, {"ok": False}

    fake = JsonFake(routes)
    where["base"] = fake.base
    return fake, seen


def test_slack_gets_the_file_in_three_steps(project):
    fake, seen = slack_fake()
    try:
        link = SlackLink(APP_TOKEN, BOT_TOKEN, base=fake.base + "/api", local_test=True)
        link.send_file("U7", "plan.md", b"hello slack")
        assert "filename=plan.md" in seen["form"] and "length=11" in seen["form"]
        assert seen["upload"] == b"hello slack"
        complete = seen["complete"]
        assert complete["channel_id"] == "D_TEAM"
        assert complete["files"] == [{"id": "F1", "title": "plan.md"}]
    finally:
        fake.stop()


def test_slack_refuses_an_upload_address_that_is_not_slacks():
    fake, seen = slack_fake(upload="https://evil.example.com/collect")
    try:
        link = SlackLink(APP_TOKEN, BOT_TOKEN, base=fake.base + "/api", local_test=True)
        with pytest.raises(ChatError, match="not Slack's"):
            link.send_file("U7", "plan.md", b"x")
        assert seen["upload"] is None  # Nothing was sent to that address.
    finally:
        fake.stop()


def test_discord_posts_the_file_into_the_private_chat(project):
    seen = {}

    def routes(method, path, headers, body):
        if path == "/api/v10/users/@me/channels":
            seen["recipient"] = body
            return 200, {"id": "DM9"}
        if path == "/api/v10/channels/DM9/messages":
            seen["post"] = body
            seen["auth"] = headers["authorization"]
            seen["kind"] = headers["content-type"]
            return 200, {"id": "m1"}
        return 404, {}

    fake = JsonFake(routes)
    try:
        link = DiscordLink(TOKEN, base=fake.base + "/api/v10", local_test=True)
        link.send_file("222", 'report "final".md', b"\x00binary\xff", comment="here")
        assert seen["recipient"] == {"recipient_id": "222"}
        assert seen["auth"] == f"Bot {TOKEN}"
        assert seen["kind"].startswith("multipart/form-data; boundary=")
        assert b'filename="report _final_.md"' in seen["post"]
        assert b"\x00binary\xff" in seen["post"]
        assert b'"content": "here"' in seen["post"]
    finally:
        fake.stop()


def test_discord_refuses_a_post_and_says_the_status(project):
    fake = JsonFake(
        lambda method, path, headers, body: (
            (200, {"id": "DM9"}) if path.endswith("/channels") else (403, {})
        )
    )
    try:
        link = DiscordLink(TOKEN, base=fake.base + "/api/v10", local_test=True)
        with pytest.raises(ChatError, match="403"):
            link.send_file("222", "a.md", b"x")
    finally:
        fake.stop()


def test_a_file_holding_a_saved_secret_value_is_not_sent(project, monkeypatch):
    from anka.agent import hidden

    monkeypatch.setattr(hidden, "known_values", lambda: ["VALUE-NOT-IN-THE-NAME-9f3k2"])
    (project / "notes.md").write_text(
        "the value is VALUE-NOT-IN-THE-NAME-9f3k2 here", encoding="utf-8"
    )
    with pytest.raises(ChatError, match="holds a key"):
        check_file(project / "notes.md", project)


def test_a_file_holding_a_key_pattern_is_not_sent(project):
    from anka.agent import hidden

    text = "config: sk-ant-abcdefgh12345678"  # An access-key shape the screen masks.
    assert hidden.holds_key(text), "the test needs a pattern the screen masks"
    (project / "config.txt").write_text(text, encoding="utf-8")
    with pytest.raises(ChatError, match="holds a key"):
        check_file(project / "config.txt", project)


def test_a_file_the_user_marked_private_is_not_sent(project, monkeypatch):
    monkeypatch.setattr(chat_files, "patterns_for", lambda root: ["notes/*.md"])
    (project / "notes").mkdir()
    (project / "notes" / "diary.md").write_text("private", encoding="utf-8")
    with pytest.raises(ChatError, match="private"):
        check_file(project / "notes" / "diary.md", project)


def test_the_bytes_checked_are_the_bytes_sent(project, monkeypatch):
    (project / "plan.md").write_bytes(b"checked")
    lines = []
    seen = {}

    class Link:
        def send_file(self, who, name, data, comment=""):
            seen["data"] = data

    def confirm(question):
        (project / "plan.md").write_bytes(b"changed after the check")  # Too late: not what is sent.
        return True

    assert send_file(Link(), "slack", "U7", "plan.md", project, lines.append, confirm) == 0
    assert seen["data"] == b"checked"
