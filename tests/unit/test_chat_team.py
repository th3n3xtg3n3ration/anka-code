# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests for the bridge: who may give work in Slack and Discord, proposals, and pairing."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, List, Optional

import pytest

from anka.cli import chat_team, language
from anka.cli.chat_rules import GROUP, PRIVATE, Held, held_path
from anka.cli.chat_team import Bridge, ChatError, Link, Message, decide, pair, run_app, setup_app
from anka.kernel.store import TaskStore

OWNER = "U_OWNER"
MEMBER = "U_MEMBER"
STRANGER = "U_STRANGER"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    yield folder
    language.use("en")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


class Desk:
    """The status desk, as a stand-in: it records the words it was asked."""

    def __init__(self) -> None:
        self.asked: List[str] = []

    def answer(self, text: str) -> str:
        self.asked.append(text)
        return f"desk: {text}"


def bridge_for(workspace: Path, desk: Optional[Desk] = None, members=(MEMBER,)) -> Bridge:
    return Bridge(
        "slack", workspace, OWNER, list(members), Held(workspace / "held.json"), desk or Desk()
    )


def message(who: str, text: str, place: str = PRIVATE, mention: bool = True, files=()) -> Message:
    return Message(
        "slack",
        place,
        "C1" if place == GROUP else "D1",
        who,
        "Ali",
        text,
        mention,
        "1.5" if place == GROUP else "",
        files,
    )


def tasks(workspace: Path) -> List[Any]:
    return [
        row
        for row in TaskStore().list(workspace, limit=50)
        if row.workspace == str(workspace.resolve())
    ]


def test_the_owner_in_private_starts_work_in_safe_mode(workspace):
    reply = bridge_for(workspace).handle(message(OWNER, "fix the typo in README"))
    assert reply.startswith("Started task-")
    (row,) = tasks(workspace)
    assert row.description == "fix the typo in README"
    assert row.approval_mode == "Safe"


def test_a_member_in_a_channel_proposes_and_nothing_starts(workspace):
    reply = bridge_for(workspace).handle(message(MEMBER, "delete the old logs", GROUP))
    assert "#1" in reply
    assert tasks(workspace) == []
    assert bridge_for(workspace).held.items()[0]["text"] == "delete the old logs"


def test_the_owners_own_words_in_a_channel_wait_too(workspace):
    bridge_for(workspace).handle(message(OWNER, "run the tests", GROUP))
    assert tasks(workspace) == []


def test_a_channel_hears_only_mentions(workspace):
    assert (
        bridge_for(workspace).handle(message(MEMBER, "run the tests", GROUP, mention=False)) is None
    )
    assert bridge_for(workspace).held.items() == []


def test_a_channel_member_gets_only_the_read_words(workspace):
    desk = Desk()
    bridge = bridge_for(workspace, desk)
    assert bridge.handle(message(MEMBER, "status", GROUP)) == "desk: status"
    assert bridge.handle(message(MEMBER, "stop", GROUP)) is None  # Silent: no stop from a channel.
    assert bridge.handle(message(MEMBER, "yes", GROUP)) is None
    assert bridge.handle(message(MEMBER, "away", GROUP)) is None
    assert desk.asked == ["status"]


def test_strangers_get_no_answer_in_private_or_channel(workspace):
    bridge = bridge_for(workspace)
    assert bridge.handle(message(STRANGER, "status")) is None
    assert bridge.handle(message(STRANGER, "fix it", GROUP)) is None
    assert bridge.held.items() == [] and tasks(workspace) == []


def test_the_owner_approves_a_held_proposal_in_private(workspace):
    bridge = bridge_for(workspace)
    bridge.handle(message(MEMBER, "add tests for parser", GROUP))
    reply = bridge.handle(message(OWNER, "approve 1"))
    assert reply.startswith("Started task-")
    assert [row.description for row in tasks(workspace)] == ["add tests for parser"]
    assert bridge.handle(message(OWNER, "approve 1")) == "No proposal #1."


def test_the_owner_can_refuse_a_proposal_and_nothing_runs(workspace):
    bridge = bridge_for(workspace)
    bridge.handle(message(MEMBER, "delete everything", GROUP))
    assert bridge.handle(message(OWNER, "refuse 1")) == "Dropped #1."
    assert tasks(workspace) == []


def test_a_member_cannot_approve_its_own_proposal(workspace):
    bridge = bridge_for(workspace)
    bridge.handle(message(MEMBER, "run it", GROUP))
    reply = bridge.handle(message(MEMBER, "approve 1", GROUP))  # Only a proposal: it is held too.
    assert "#2" in reply
    assert tasks(workspace) == []
    assert [item["text"] for item in bridge.held.items()] == ["run it", "approve 1"]


def test_another_apps_message_is_ignored(workspace):
    other = Message("discord", PRIVATE, "D1", OWNER, "Ali", "status")
    assert bridge_for(workspace).handle(other) is None


def test_an_empty_message_is_not_work(workspace):
    assert bridge_for(workspace).handle(message(OWNER, "   ")) is None


def test_files_only_are_held_with_their_names(workspace):
    bridge = bridge_for(workspace)
    bridge.handle(message(MEMBER, "", GROUP, files=("plan.md",)))
    assert "[files: plan.md]" in bridge.held.items()[0]["text"]


def test_a_full_queue_of_proposals_says_so(workspace, monkeypatch):
    monkeypatch.setattr(Held, "add", lambda self, *args: None)
    assert "Too many" in bridge_for(workspace).handle(message(MEMBER, "x", GROUP))


def test_decide_with_no_number_says_so(workspace):
    assert decide(Held(workspace / "held.json"), "approve", 7) == "No proposal #7."


class FakeLink(Link):
    """Replays scripted messages; records what would have been sent. Nothing leaves this process."""

    app = "slack"

    def __init__(self, script: List[Message], bot_id: str = "U_BOT", refuse=False) -> None:
        self.script = script
        self.bot_id = bot_id
        self.refuse = refuse
        self.sent: List[tuple] = []

    def check(self) -> str:
        if self.refuse:
            raise ChatError("Slack refused: invalid_auth")
        return self.bot_id

    def send(self, conversation: str, text: str, thread: str = "") -> None:
        self.sent.append((conversation, text, thread))

    def listen(self, handler, should_stop) -> None:
        for item in self.script:
            if should_stop():
                return
            handler(item)


def test_pairing_takes_the_owner_who_sends_the_code():
    echoed: List[str] = []
    link = FakeLink([])
    code_holder = {}

    def echo(line: str) -> None:
        echoed.append(line)
        match = re.search(r"chat: (\S+)", line)
        if match:
            code_holder["code"] = match.group(1)

    def script_link(handler, should_stop):
        handler(Message("slack", GROUP, "C1", STRANGER, "X", code_holder["code"]))  # Not private.
        handler(
            Message("slack", PRIVATE, "D9", STRANGER, "X", "wrong code")
        )  # A stranger: no pair.
        handler(Message("slack", PRIVATE, "D_OWNER", OWNER, "Ali", code_holder["code"]))

    link.listen = script_link  # type: ignore[assignment]
    result = pair(link, echo, lambda question: True, should_stop=lambda: False)
    assert result == (OWNER, "D_OWNER")
    assert any("Number: U_OWNER" in line for line in echoed)


def test_pairing_refused_by_the_terminal_keeps_nothing(workspace, monkeypatch):
    monkeypatch.setattr(chat_team, "save_state", lambda app, state: pytest.fail("nothing saved"))
    link = FakeLink([])
    seen = {}

    def echo(line: str) -> None:
        match = re.search(r"chat: (\S+)", line)
        if match:
            seen["code"] = match.group(1)

    def script_link(handler, should_stop):
        handler(Message("slack", PRIVATE, "D_OWNER", OWNER, "Ali", seen["code"]))

    link.listen = script_link  # type: ignore[assignment]
    assert pair(link, echo, lambda question: False) is None


def test_setup_stops_when_the_bot_is_refused(workspace):
    echoed: List[str] = []
    assert setup_app("slack", FakeLink([], refuse=True), echoed.append, lambda q: True) == 1
    assert echoed == ["Slack refused: invalid_auth"]


def test_a_saved_owner_runs_the_bridge_and_the_reply_is_sent(workspace, monkeypatch):
    monkeypatch.setattr(
        chat_team,
        "load_state",
        lambda app: {"owner": OWNER, "members": [MEMBER], "dm": "D1", "approvals": False},
    )
    link = FakeLink([message(OWNER, "status")])
    assert run_app("slack", workspace, link, lambda line: None) == 0
    assert [conversation for conversation, _, _ in link.sent] == ["D1"]


def test_run_without_an_owner_says_how_to_set_up(workspace):
    echoed: List[str] = []
    assert run_app("discord", workspace, FakeLink([]), echoed.append) == 1
    assert echoed == ["discord is not set up. Run: anka chat setup discord"]


def test_a_failed_queue_keeps_the_proposal(workspace, monkeypatch):
    bridge = bridge_for(workspace)
    bridge.handle(message(MEMBER, "add tests for parser", GROUP))

    def broken(*args, **kwargs):
        raise OSError("the queue is locked")

    monkeypatch.setattr(TaskStore, "submit", broken)
    with pytest.raises(OSError):
        bridge.handle(message(OWNER, "approve 1"))
    monkeypatch.undo()
    assert [item["text"] for item in bridge.held.items()] == ["add tests for parser"]
    assert bridge.handle(message(OWNER, "approve 1")).startswith("Started task-")


def test_a_retry_after_a_crash_queues_one_task(workspace, monkeypatch):
    bridge = bridge_for(workspace)
    bridge.handle(message(MEMBER, "add tests for parser", GROUP))
    real_drop = Held.drop

    def crash(self, number):
        raise KeyboardInterrupt  # The task is queued; the proposal was not removed yet.

    monkeypatch.setattr(Held, "drop", crash)
    with pytest.raises(KeyboardInterrupt):
        bridge.handle(message(OWNER, "approve 1"))
    monkeypatch.setattr(Held, "drop", real_drop)
    assert bridge.handle(message(OWNER, "approve 1")).startswith("Started task-")
    assert len(tasks(workspace)) == 1
    assert bridge.held.items() == []


def test_a_member_removed_while_running_is_refused_at_once(workspace):
    chat_team.save_state("slack", {"owner": OWNER, "members": [MEMBER]})
    link = FakeLink([])

    def listen(handler, should_stop):
        handler(message(MEMBER, "run the lint", GROUP))  # Still a member: held.
        chat_team.save_state("slack", {"owner": OWNER, "members": []})  # Removed by the terminal.
        handler(message(MEMBER, "run it again", GROUP))  # Now nobody: no answer, nothing held.

    link.listen = listen  # type: ignore[assignment]
    assert run_app("slack", workspace, link, lambda line: None) == 0
    assert len(link.sent) == 1 and "#1" in link.sent[0][1]
    assert [item["text"] for item in Held(held_path()).items()] == ["run the lint"]


def test_the_answer_to_an_approval_names_the_sender_and_the_start_of_the_text(workspace):
    bridge = bridge_for(workspace)
    long = "add tests for the parser " * 20
    bridge.handle(message(MEMBER, long, GROUP))
    reply = bridge.handle(message(OWNER, "approve 1"))
    assert reply.startswith("Started task-")
    assert "from Ali U_MEMBER: add tests for the parser" in reply
    text = reply.split("U_MEMBER: ", 1)[1]
    assert text.startswith("add tests for the parser") and len(text) <= 200


def test_a_lost_connection_waits_longer_each_time_and_is_reported_once():
    from anka.cli.chat_team import Reconnect

    told = []
    clock = [1000.0]
    wait = Reconnect("slack", told.append, clock=lambda: clock[0])
    pauses = [wait.lost() for _ in range(9)]
    assert pauses == [5.0, 10.0, 20.0, 40.0, 80.0, 160.0, 300.0, 300.0, 300.0]
    assert len(told) == 1  # Said once for the whole outage.
    wait.opened()
    assert len(told) == 2  # And once more when it is back.


def test_a_connection_that_stayed_up_resets_the_pause():
    from anka.cli.chat_team import Reconnect

    clock = [1000.0]
    wait = Reconnect("discord", lambda line: None, clock=lambda: clock[0])
    wait.opened()
    assert wait.lost() == 5.0
    wait.opened()
    clock[0] += 120  # Up for two minutes: the next loss starts from the first pause again.
    assert wait.lost() == 5.0
    wait.opened()
    clock[0] += 1  # Up for a second only: the pause keeps growing.
    assert wait.lost() == 10.0


class _Desk:
    def answer(self, text):
        return "desk:" + text


@pytest.mark.parametrize("app", ["slack", "discord", "telegram", "teams"])
@pytest.mark.parametrize(
    "owner, who",
    [("", "U_OWNER"), ("U_OWNER", ""), ("", "")],
)
def test_an_empty_id_is_nobody_in_every_app(app, owner, who, tmp_path):
    # With no owner saved, or a message with no sender id, nothing is answered and nothing starts.
    for place in (PRIVATE, GROUP):
        bridge = Bridge(app, tmp_path, owner, [], Held(tmp_path / "held.json"), _Desk())
        msg = Message(app, place, "C1", who, "x", "status", mention=True)
        assert bridge.handle(msg) is None


@pytest.mark.parametrize("app", ["slack", "discord", "telegram", "teams"])
def test_an_owner_with_an_id_is_answered_in_every_app(app, tmp_path):
    bridge = Bridge(app, tmp_path, "U_OWNER", [], Held(tmp_path / "held.json"), _Desk())
    msg = Message(app, PRIVATE, "C1", "U_OWNER", "x", "status")
    assert bridge.handle(msg) == "desk:status"


def test_tell_me_each_step_is_a_command_for_the_owner_in_private(tmp_path):
    bridge = Bridge("slack", tmp_path, "U_OWNER", [], Held(tmp_path / "held.json"), _Desk())
    msg = Message("slack", PRIVATE, "D1", "U_OWNER", "x", "tell me each step")
    assert bridge.handle(msg) == "desk:tell me each step"
    member = Bridge("slack", tmp_path, "U_OWNER", ["U_M"], Held(tmp_path / "held.json"), _Desk())
    assert (
        member.handle(Message("slack", GROUP, "C1", "U_M", "x", "tell me each step", mention=True))
        is None
    )
