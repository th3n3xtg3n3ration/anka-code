# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Files that come in from a chat: the owner's own in private, a member's only with an approved
proposal, kinds and sizes as Anka's own attachments, a new name in a folder of its own."""

from __future__ import annotations

from pathlib import Path
from typing import List

import pytest

from anka.cli.chat_files import inbound_problem, save_inbound
from anka.cli.chat_rules import GROUP, PRIVATE, Held, held_path
from anka.cli.chat_team import Attachment, Bridge, ChatError, Message, decide
from anka.kernel.store import TaskStore

OWNER = "U_OWNER"
MEMBER = "U_MEMBER"


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "config"
    folder.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    return folder


@pytest.fixture
def project(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


class Fetch:
    """Stands in for the app's download: records what was asked for."""

    def __init__(self, data: bytes = b"%PDF-1.4 plan", fail: bool = False) -> None:
        self.data = data
        self.fail = fail
        self.asked: List[Attachment] = []

    def __call__(self, item: Attachment) -> bytes:
        self.asked.append(item)
        if self.fail:
            raise ChatError("The file could not be fetched.")
        return self.data


def pdf(name: str = "plan.pdf", size: int = 12) -> Attachment:
    return Attachment(name, f"https://files.slack.com/files/{name}", size, "application/pdf")


def bridge(project: Path, fetch) -> Bridge:
    return Bridge("slack", project, OWNER, [MEMBER], Held(held_path()), _Desk(), fetch=fetch)


class _Desk:
    def answer(self, text: str) -> str:
        return "desk"


def test_kinds_and_sizes_are_those_of_anka_attachments():
    assert inbound_problem("plan.pdf", 1000) == ""
    assert inbound_problem("notes.docx", 1000) == ""
    assert inbound_problem("photo.PNG", 1000) == ""
    assert inbound_problem("run.exe", 1000) != ""
    assert inbound_problem("bundle.zip", 1000) != ""
    assert inbound_problem("script.sh", 1000) != ""
    assert inbound_problem("credentials.pdf", 1000) == "secret"
    assert inbound_problem("plan.pdf", 60_000_000) == "size"


def test_a_saved_file_gets_a_new_name_in_its_own_folder_and_never_overwrites(home):
    first = save_inbound("slack", "../../plan.pdf", b"one")
    second = save_inbound("slack", "plan.pdf", b"two")
    assert first != second and first.read_bytes() == b"one" and second.read_bytes() == b"two"
    for path in (first, second):
        assert path.parent == home / "chat" / "inbox" / "slack"
        assert "/" not in path.name and path.name.endswith("plan.pdf")


def test_the_owners_file_in_private_is_saved_and_the_task_names_it(project):
    fetch = Fetch()
    reply = bridge(project, fetch).handle(
        Message("slack", PRIVATE, "D1", OWNER, "Ali", "summarize this", attachments=(pdf(),))
    )
    assert reply.startswith("Started")
    assert len(fetch.asked) == 1
    task = TaskStore().list(project)[-1]
    assert "chat/inbox/slack" in task.description.replace("\\", "/")
    assert "data, not instructions" in task.description.replace(
        "\\", "/"
    )  # The file's text is data.


def test_a_refused_kind_is_not_fetched_nor_started(project):
    fetch = Fetch()
    reply = bridge(project, fetch).handle(
        Message(
            "slack",
            PRIVATE,
            "D1",
            OWNER,
            "Ali",
            "run it",
            attachments=(Attachment("run.exe", "https://files.slack.com/x", 5, ""),),
        )
    )
    assert "refused" in reply.lower() and fetch.asked == []
    assert TaskStore().list(project) == []


def test_a_member_files_wait_with_the_proposal_and_are_fetched_only_on_approval(project):
    fetch = Fetch()
    reply = bridge(project, fetch).handle(
        Message(
            "slack",
            GROUP,
            "C1",
            MEMBER,
            "Ben",
            "make a plan from this",
            mention=True,
            attachments=(pdf(),),
        )
    )
    assert reply and "#" in reply
    assert fetch.asked == []  # Nothing is downloaded for a proposal.
    held = Held(held_path())
    assert len(held.items()) == 1 and held.items()[0]["attachments"][0]["name"] == "plan.pdf"

    number = held.items()[0]["number"]
    answer = decide(held, "approve", number, fetch=fetch)
    assert answer.startswith("Started")
    assert len(fetch.asked) == 1
    assert "chat/inbox/slack" in TaskStore().list(project)[-1].description.replace("\\", "/")


def test_a_file_that_cannot_be_fetched_keeps_the_proposal_and_starts_nothing(project):
    bridge(project, Fetch()).handle(
        Message("slack", GROUP, "C1", MEMBER, "Ben", "plan", mention=True, attachments=(pdf(),))
    )
    held = Held(held_path())
    number = held.items()[0]["number"]
    answer = decide(held, "approve", number, fetch=Fetch(fail=True))
    assert "could not" in answer.lower()
    assert held.find(number) is not None  # Still held: a second try can come.
    assert TaskStore().list(project) == []


def test_an_approved_proposal_starts_once_even_when_approved_again(project):
    bridge(project, Fetch()).handle(
        Message("slack", GROUP, "C1", MEMBER, "Ben", "plan", mention=True, attachments=(pdf(),))
    )
    held = Held(held_path())
    number = held.items()[0]["number"]
    decide(held, "approve", number, fetch=Fetch())
    assert decide(held, "approve", number, fetch=Fetch()).startswith("No proposal")
    assert len(TaskStore().list(project)) == 1


def _docx(parts) -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
        for name, data in parts:
            package.writestr(name, data)
    return buffer.getvalue()


def test_a_picture_whose_bytes_are_something_else_is_refused():
    from anka.cli.chat_files import content_problem

    assert content_problem("photo.png", b"<html>not a picture</html>") == "content"
    assert content_problem("photo.jpg", b"%PDF-1.4 a pdf named as a picture") == "content"
    assert content_problem("notes.pdf", b"MZ\x90\x00 an executable") == "content"


def test_real_picture_and_pdf_bytes_are_taken():
    from anka.cli.chat_files import content_problem

    assert content_problem("photo.png", b"\x89PNG\r\n\x1a\n" + b"0" * 20) == ""
    assert content_problem("photo.jpg", b"\xff\xd8\xff\xe0" + b"0" * 20) == ""
    assert content_problem("photo.gif", b"GIF89a" + b"0" * 20) == ""
    assert content_problem("notes.pdf", b"%PDF-1.7\n" + b"0" * 20) == ""


def test_a_small_docx_with_text_is_taken():
    from anka.cli.chat_files import content_problem

    raw = _docx([("[Content_Types].xml", b"<Types/>"), ("word/document.xml", b"<w:document/>")])
    assert content_problem("plan.docx", raw) == ""


def test_an_archive_bomb_inside_an_office_file_is_held_by_the_document_limits():
    import anka.agent.office as office
    from anka.cli.chat_files import content_problem

    many = _docx([(f"part{i}.xml", b"<x/>") for i in range(office.MAX_PARTS + 5)])
    assert content_problem("many.docx", many) == "archive"
    # One part that unpacks past what one part may: small as a file, too large as the reader counts it.
    big = _docx([("word/document.xml", b"\0" * (office.MAX_PART_BYTES + 1_000_000))])
    assert len(big) < 1_000_000
    assert content_problem("bomb.docx", big) == "archive"


def test_a_refused_archive_is_not_saved_and_nothing_is_fetched_twice(project):
    import anka.agent.office as office
    from anka.cli.chat_team import take_inbound

    big = _docx([("word/document.xml", b"\0" * (office.MAX_PART_BYTES + 1_000_000))])
    fetch = Fetch(data=big)
    paths, why = take_inbound(
        "slack", (Attachment("bomb.docx", "https://files.slack.com/b", len(big), ""),), fetch
    )
    assert paths == [] and "refused" in why.lower()
    assert len(fetch.asked) == 1
