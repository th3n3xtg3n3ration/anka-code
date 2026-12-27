# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A conversation carried on in Telegram: the owner's words in, the answers back, ended by stop."""
# ruff: noqa: F811  (the Telegram tests' fixtures are used by name here)

import pytest

from anka.cli import telegram
from anka.cli.chat_outbox import Outbox
from anka.cli.telegram import TelegramError
from anka.conversation import handover, inbox
from anka.conversation.session import SessionManager
from tests.unit.test_telegram import (  # noqa: F401 (the fixtures are found by name)
    OWNER,
    STRANGER,
    fake,
    home,
    message,
    paired,
    run,
    workspace,
)


@pytest.fixture
def manager(tmp_path):
    return SessionManager(tmp_path / "sessions")


@pytest.fixture
def carried(manager, monkeypatch):
    monkeypatch.setattr("anka.conversation.session.SessionManager", lambda *a, **k: manager)
    return handover.start(manager, "session-a", "telegram", 777, now=100.0)


def test_a_conversation_is_carried_on_until_it_is_ended(manager):
    assert handover.current(manager, "telegram") is None
    record = handover.start(manager, "session-a", "telegram", 777)
    assert (
        handover.current(manager, "telegram")["chat_id"] == 777 and record["session"] == "session-a"
    )
    assert handover.end(manager, "telegram") is True and handover.end(manager, "telegram") is False
    with pytest.raises(handover.HandoverError):
        handover.start(manager, "session-a", "slack", 1)  # Only Telegram is carried on so far.


def test_the_owners_words_wait_as_their_own_turn_and_never_reach_the_model_as_data(
    manager, carried
):
    handover.chat_in(manager, "telegram", "  testleri   çalıştır ")
    handover.chat_in(manager, "telegram", "sonra özet ver")
    assert inbox.take(manager, "session-a") == []  # Not data of another session.
    assert inbox.cards(manager, "session-a") == []
    assert inbox.owner_take(manager, "session-a") == ["testleri çalıştır", "sonra özet ver"]
    assert inbox.owner_take(manager, "session-a") == []  # Given once.


def test_an_answer_goes_back_shortened_into_the_chat_outbox(
    manager, carried, monkeypatch, tmp_path
):
    monkeypatch.setattr("anka.cli.chat_outbox.outbox_path", lambda: tmp_path / "outbox.json")
    assert handover.send_back(manager, "telegram", "x" * 3000) is True
    [item] = Outbox(tmp_path / "outbox.json").items("telegram")
    assert item["conversation"] == "777" and len(item["text"]) == handover.MAX_BACK
    assert item["text"].endswith("…")


def test_nothing_is_sent_back_when_nothing_is_carried_on(manager):
    assert handover.send_back(manager, "telegram", "hello") is False


def test_the_chat_stop_and_the_bots_own_words(manager, carried, monkeypatch):
    monkeypatch.setattr("anka.conversation.session.SessionManager", lambda *a, **k: manager)
    assert telegram._carried_reply("status") is None  # The desk answers its own words.
    assert telegram._carried_reply("bu bir istek").startswith("Sent to the conversation")
    assert telegram._carried_reply("Stop here").startswith("Stopped here")
    assert handover.current(manager, "telegram") is None
    assert telegram._carried_reply("bu bir istek") is None  # Nothing carried on: the desk's words.


class FakeBot:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, chat_id, text):
        if self.fail:
            raise TelegramError("the chat is not reachable")
        self.sent.append((chat_id, text))


def test_answers_are_sent_in_order_and_a_failed_one_waits(manager, carried, monkeypatch, tmp_path):
    monkeypatch.setattr("anka.cli.chat_outbox.outbox_path", lambda: tmp_path / "outbox.json")
    outbox = Outbox(tmp_path / "outbox.json")
    handover.send_back(manager, "telegram", "birinci")
    handover.send_back(manager, "telegram", "ikinci")

    def down(conversation, text, thread):
        raise TelegramError("the chat is not reachable")

    echoed = []
    assert outbox.flush("telegram", down, echoed.append) is False
    assert len(outbox.items("telegram")) == 2
    sent = []
    assert outbox.flush("telegram", lambda conversation, text, thread: sent.append(text)) is True
    assert sent == ["(sent again)\nbirinci", "ikinci"]  # It may have arrived before: said so.
    assert outbox.items("telegram") == []


# The bot loop, against the same stand-in Telegram server the Telegram tests use.


def test_the_owners_chat_words_wait_for_the_conversation_and_its_answer_comes_back(
    fake, workspace, home
):
    paired(fake)
    manager = SessionManager()
    handover.start(manager, "session-a", "telegram", OWNER)
    fake.scheduled[2] = lambda: [
        message(20, "bu bir istek"),
        message(21, "bu da başkası", user=STRANGER),
    ]
    run(fake, workspace, 3)
    assert "Sent to the conversation. Its answer comes here when it is done." in fake.sent_texts()
    assert inbox.owner_take(manager, "session-a") == [
        "bu bir istek"
    ]  # The stranger's words are not taken.
    handover.send_back(manager, "telegram", "Yapıldı: testler geçti.")
    fake.sent.clear()
    fake.scheduled.clear()
    fake.get_updates_calls = 0  # The count goes on from the first run otherwise.
    run(fake, workspace, 2)
    assert fake.sent_texts() == ["Yapıldı: testler geçti."]
    assert fake.sent[0]["chat_id"] == OWNER
    assert Outbox().items("telegram") == []


def test_stop_here_in_the_chat_ends_the_handover_and_the_desk_still_answers_its_words(
    fake, workspace, home
):
    paired(fake)
    manager = SessionManager()
    handover.start(manager, "session-a", "telegram", OWNER)
    fake.scheduled[2] = lambda: [message(30, "status"), message(31, "stop here")]
    run(fake, workspace, 3)
    assert handover.current(manager, "telegram") is None
    assert (
        "Stopped here. The conversation is no longer carried on in Telegram." in fake.sent_texts()
    )
    assert inbox.owner_take(manager, "session-a") == []  # The desk's word was not carried.


def test_a_carried_conversation_ends_when_another_account_is_paired_or_turned_off(
    manager, carried, monkeypatch
):
    monkeypatch.setattr("anka.conversation.session.SessionManager", lambda *a, **k: manager)
    telegram.end_carried(keep_account=777)  # The same owner: it goes on.
    assert handover.current(manager, "telegram") is not None
    telegram.end_carried(keep_account=999)  # Another account paired: it ends.
    assert handover.current(manager, "telegram") is None
    handover.start(manager, "session-a", "telegram", 777)
    telegram.end_carried()  # Turned off: it ends.
    assert handover.current(manager, "telegram") is None
