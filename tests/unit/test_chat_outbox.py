# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Tests for the outbox: a message is kept before it is sent, and a crash never loses it or hides a double."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from anka.cli import language
from anka.cli.chat_outbox import MAX_AGE_SECONDS, MAX_ITEMS, Outbox


@pytest.fixture(autouse=True)
def english():
    language.use("en")
    yield
    language.use("en")


class Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def sent_log(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def child(code: str, outbox: Path, log: Path) -> int:
    """Runs a child Python that uses the outbox; the code may end the process with os._exit."""
    script = (
        "import json, os\n"
        "from pathlib import Path\n"
        "from anka.cli.chat_outbox import Outbox\n"
        f"box = Outbox(Path({str(outbox)!r}))\n"
        "def send(conversation, text, thread):\n"
        f"    with open({str(log)!r}, 'a', encoding='utf-8') as handle:\n"
        "        handle.write(json.dumps([conversation, text]) + '\\n')\n"
        + textwrap.dedent(code)
        + "\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = os.getcwd()
    return subprocess.run([sys.executable, "-c", script], env=env).returncode


def test_a_sent_message_leaves_nothing_behind(tmp_path):
    box = Outbox(tmp_path / "outbox.json", Clock())
    sent = []
    assert box.deliver("slack", lambda c, t, th: sent.append((c, t)), "C1", "hello")
    assert sent == [("C1", "hello")]
    assert box.items("slack") == []


def test_a_message_that_fails_stays_and_is_sent_again_marked_in_order(tmp_path):
    box = Outbox(tmp_path / "outbox.json", Clock())
    fail = {"on": True}
    sent = []

    def send(conversation, text, thread):
        if fail["on"]:
            raise OSError("no connection")
        sent.append(text)

    assert not box.deliver("slack", send, "C1", "first")
    assert not box.deliver("slack", send, "C1", "second")  # Kept behind the first: order holds.
    assert [i["text"] for i in box.items("slack")] == ["first", "second"]
    fail["on"] = False
    assert box.flush("slack", send)
    assert sent == ["(sent again)\nfirst", "second"]  # Second was never tried: plain.
    assert box.items("slack") == []


def test_a_kill_between_keep_and_send_sends_once_and_not_marked(tmp_path):
    outbox, log = tmp_path / "outbox.json", tmp_path / "log.txt"
    code = 'box.keep("slack", "C1", "kept only")\nos._exit(9)'
    assert child(code, outbox, log) == 9
    assert sent_log(log) == []
    box = Outbox(outbox)
    box.recover("slack")
    assert box.flush("slack", lambda c, t, th: sent_log_append(log, c, t))
    assert sent_log(log) == [["C1", "kept only"]]  # Plain: it was never sent before the crash.


def test_a_kill_between_send_and_remove_is_sent_again_and_marked(tmp_path):
    outbox, log = tmp_path / "outbox.json", tmp_path / "log.txt"
    # The send writes its line, then the process dies before the outbox removes the message.
    code = (
        'box.keep("slack", "C1", "news line", kind="news")\n'
        "def dying(c, t, th):\n"
        "    send(c, t, th)\n"
        "    os._exit(7)\n"
        'box.flush("slack", dying)'
    )
    assert child(code, outbox, log) == 7
    assert sent_log(log) == [["C1", "news line"]]
    assert len(Outbox(outbox).items("slack")) == 1  # Still kept: not yet removed.
    box = Outbox(outbox)
    box.recover("slack")
    assert box.flush("slack", lambda c, t, th: sent_log_append(log, c, t))
    assert sent_log(log)[-1] == ["C1", "(sent again)\nnews line"]
    assert box.items("slack") == []


def sent_log_append(path: Path, conversation: str, text: str) -> None:
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps([conversation, text]) + "\n")


def test_a_question_left_over_is_dropped_and_its_offer_forgotten_not_resent(tmp_path):
    forgotten = []
    box = Outbox(
        tmp_path / "outbox.json", Clock(), dropped=lambda item: forgotten.append(item["ref"])
    )
    box.keep(
        "slack",
        "C1",
        "Anka waits: allow abc (once)",
        kind="question",
        ref={"task_id": "t1", "fingerprint": "f1"},
    )
    box.mark_sending(box.items("slack")[0]["id"])  # The send began, then the crash.
    sent = []
    box.recover("slack")
    assert box.flush("slack", lambda c, t, th: sent.append(t))
    assert sent == []  # Never sent as a valid old question.
    assert forgotten == [{"task_id": "t1", "fingerprint": "f1"}]  # Offered anew by the caller.


def test_a_question_kept_but_not_sent_is_dropped_at_the_start(tmp_path):
    forgotten = []
    box = Outbox(
        tmp_path / "outbox.json", Clock(), dropped=lambda item: forgotten.append(item["ref"])
    )
    box.keep("slack", "C1", "question", kind="question", ref={"task_id": "t2", "fingerprint": "f2"})
    box.recover("slack")
    assert box.items("slack") == []
    assert forgotten == [{"task_id": "t2", "fingerprint": "f2"}]


def test_at_most_fifty_messages_are_kept(tmp_path):
    box = Outbox(tmp_path / "outbox.json", Clock())
    for number in range(MAX_ITEMS + 5):
        box.keep("slack", "C1", f"m{number}")
    texts = [i["text"] for i in box.items("slack")]
    assert len(texts) == MAX_ITEMS
    assert texts[0] == "m5"  # The oldest go first.


def test_a_message_older_than_a_day_is_not_sent(tmp_path):
    clock = Clock()
    box = Outbox(tmp_path / "outbox.json", clock)
    box.keep("slack", "C1", "old")
    clock.now += MAX_AGE_SECONDS + 1
    assert box.items("slack") == []


def test_other_apps_are_not_sent_by_this_app(tmp_path):
    box = Outbox(tmp_path / "outbox.json", Clock())
    box.keep("discord", "D1", "for discord")
    sent = []
    assert box.flush("slack", lambda c, t, th: sent.append(t))
    assert sent == []
    assert len(box.items("discord")) == 1


def test_a_damaged_file_sends_nothing_and_is_moved_aside(tmp_path):
    path = tmp_path / "outbox.json"
    path.write_text("{not json", encoding="utf-8")
    box = Outbox(path, Clock())
    assert box.items("slack") == []
    assert not path.exists()  # Moved, not sent from and not written over.
    assert (tmp_path / "outbox.damaged.json").read_text(encoding="utf-8") == "{not json"


@pytest.mark.skipif(os.name == "nt", reason="Windows keeps no POSIX mode bits")
def test_the_file_is_private(tmp_path):
    path = tmp_path / "outbox.json"
    Outbox(path, Clock()).keep("slack", "C1", "private")
    assert path.stat().st_mode & 0o777 == 0o600


def test_the_text_is_cut_to_the_reply_limit(tmp_path):
    box = Outbox(tmp_path / "outbox.json", Clock())
    box.keep("slack", "C1", "x" * 5000)
    assert len(box.items("slack")[0]["text"]) == 3000


def test_the_turkish_mark_is_written(tmp_path):
    language.use("tr")
    try:
        assert language.t("(sent again)") == "(yeniden gönderildi)"
    finally:
        language.use("en")


class Status(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(f"refused ({status})")
        self.status = status


def test_a_refusal_that_will_not_get_better_drops_one_message_and_the_rest_go_on(tmp_path):
    box = Outbox(tmp_path / "outbox.json", Clock())
    box.keep("slack", "C-gone", "to a deleted channel")
    box.keep("slack", "C1", "after it")
    sent, lines = [], []

    def send(conversation, text, thread):
        if conversation == "C-gone":
            raise Status(404)
        sent.append(text)

    assert box.flush("slack", send, lines.append)
    assert sent == ["after it"]  # Not "(sent again)": the first was never accepted.
    assert box.items("slack") == []
    assert len(lines) == 1 and "dropped" in lines[0]


@pytest.mark.parametrize(
    "status, refused",
    [(400, True), (403, True), (404, True), (408, False), (429, False), (500, False), (502, False)],
)
def test_only_a_4xx_other_than_408_and_429_is_a_refusal(status, refused):
    from anka.cli.chat_outbox import REFUSED, verdict

    assert (verdict(Status(status)) == REFUSED) is refused


def test_a_refused_connection_stops_the_line_and_is_not_marked_again(tmp_path):
    from anka.cli.chat_outbox import NotSent

    box = Outbox(tmp_path / "outbox.json", Clock())
    box.keep("slack", "C1", "first")
    state = {"up": False}

    def send(conversation, text, thread):
        if not state["up"]:
            raise NotSent("connection refused")
        sent.append(text)

    sent = []
    assert not box.flush("slack", send)
    assert box.items("slack")[0]["sending"] is False  # Nothing left: the next try is plain.
    state["up"] = True
    assert box.flush("slack", send)
    assert sent == ["first"]


def test_a_lost_answer_is_marked_sent_again(tmp_path):
    box = Outbox(tmp_path / "outbox.json", Clock())
    box.keep("slack", "C1", "maybe arrived")

    def lost(conversation, text, thread):
        raise TimeoutError("no answer")

    sent = []
    assert not box.flush("slack", lost)
    assert box.items("slack")[0]["sending"] is True
    assert box.flush("slack", lambda c, t, th: sent.append(t))
    assert sent == ["(sent again)\nmaybe arrived"]


def test_a_damaged_file_is_moved_aside_once_and_never_written_over(tmp_path):
    path = tmp_path / "outbox.json"
    path.write_text("{not json", encoding="utf-8")
    box = Outbox(path, Clock())
    box.keep("slack", "C1", "new")
    assert (tmp_path / "outbox.damaged.json").read_text(encoding="utf-8") == "{not json"
    assert [i["text"] for i in box.items("slack")] == ["new"]
    box.keep("slack", "C1", "second")  # Not moved again: the new file is ordinary.
    assert (tmp_path / "outbox.damaged.json").read_text(encoding="utf-8") == "{not json"


@pytest.mark.skipif(os.name == "nt", reason="Windows keeps no POSIX mode bits")
def test_the_moved_damaged_file_is_private(tmp_path):
    path = tmp_path / "outbox.json"
    path.write_text("{not json", encoding="utf-8")
    Outbox(path, Clock()).items("slack")
    assert (tmp_path / "outbox.damaged.json").stat().st_mode & 0o777 == 0o600


def test_a_connection_that_was_refused_is_not_sent_though_it_was_wrapped(tmp_path):
    import urllib.error

    from anka.cli.chat_outbox import never_connected

    assert never_connected(urllib.error.URLError(ConnectionRefusedError(111, "refused")))
    assert not never_connected(urllib.error.URLError(TimeoutError("slow")))


def test_news_waits_in_the_outbox_in_quiet_hours_and_replies_go_on(tmp_path):
    box = Outbox(tmp_path / "outbox.json", Clock())
    box.keep("slack", "D1", "Finished: x.", kind="news")
    box.keep("slack", "D1", "a reply")
    sent = []
    assert box.flush("slack", lambda c, t, th: sent.append(t), hold_news=True)
    assert sent == ["a reply"]  # The news waits, and is still in the file.
    assert [i["kind"] for i in box.items("slack")] == ["news"]
    assert box.flush("slack", lambda c, t, th: sent.append(t))
    assert sent == ["a reply", "Finished: x."]
