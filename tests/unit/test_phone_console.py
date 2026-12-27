# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The phone page run by the console: the same server as `anka phone`, asked in the console."""

from __future__ import annotations

import asyncio
import http.client
import json
import socket
import threading
import time
from pathlib import Path

import pytest

from anka.agent import programs
from anka.cli import plain_words
from anka.screen.phone_console import ConsolePhone


@pytest.fixture(autouse=True)
def config_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "config"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    return home


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    return folder


def start(workspace: Path, lines: list, write: bool = False) -> ConsolePhone:
    return ConsolePhone(workspace, "127.0.0.1", write=write, echo=lines.append, test_loopback=True)


def pair_request(server, code: str, out: dict) -> None:
    """What a phone does: POST the code with the page's own Host, Origin and token."""
    conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    body = json.dumps({"code": code})
    conn.request(
        "POST",
        "/pair",
        body=body,
        headers={
            "Host": server.allowed_host,
            "Origin": server.allowed_origin,
            "X-Anka-Token": server.token,
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        },
    )
    reply = conn.getresponse()
    out["status"] = reply.status
    out["cookie"] = reply.getheader("Set-Cookie")
    reply.read()
    conn.close()


def test_starts_on_loopback_and_shows_address_and_code_like_anka_phone(workspace):
    lines: list = []
    item = start(workspace, lines)
    try:
        assert item.running
        assert any(item.server.url() in line for line in lines)
        assert any(item.server.pairing.code in line for line in lines)
        assert item.server.writing.on is False
        assert item.server.answers.on is False
    finally:
        item.kill()


def test_write_switch_comes_from_the_console_choice(workspace):
    lines: list = []
    item = start(workspace, lines, write=True)
    try:
        assert item.server.writing.on is True
        assert item.server.answers.on is False  # Answers are a separate switch, still off.
    finally:
        item.kill()


def test_pairing_is_asked_as_a_console_question_and_yes_lets_the_phone_in(workspace):
    lines: list = []
    item = start(workspace, lines)
    out: dict = {}
    try:
        code = item.server.pairing.code
        worker = threading.Thread(target=pair_request, args=(item.server, code, out))
        worker.start()
        deadline = time.monotonic() + 5
        questions = []
        while not questions and time.monotonic() < deadline:
            questions = item.questions()
            time.sleep(0.02)
        assert [q[0] for q in questions] == ["phone"]
        assert "127.0.0.1" in questions[0][2]
        # Asked once: the same question is not offered again.
        item.asked(questions[0][0], questions[0][1])
        assert item.questions() == []
        item.answer("phone", True)
        worker.join(timeout=10)
        assert out["status"] == 200
        assert out["cookie"] and "anka_phone" in out["cookie"]
    finally:
        item.kill()


def test_no_in_the_console_declines_the_phone(workspace):
    lines: list = []
    item = start(workspace, lines)
    out: dict = {}
    try:
        worker = threading.Thread(
            target=pair_request, args=(item.server, item.server.pairing.code, out)
        )
        worker.start()
        deadline = time.monotonic() + 5
        while not item.questions() and time.monotonic() < deadline:
            time.sleep(0.02)
        item.answer("phone", False)
        worker.join(timeout=10)
        assert out["status"] == 403
        assert not out.get("cookie")
    finally:
        item.kill()


def test_kill_ends_the_server_and_says_so(workspace):
    lines: list = []
    item = start(workspace, lines)
    port = item.server.port
    item.kill()
    assert item.running is False
    assert any("stopped" in line.lower() or "stop" in line.lower() for line in lines)
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=1)
    item.kill()  # Twice is harmless.


def test_the_page_is_a_program_of_the_console_and_ends_with_it(workspace):
    lines: list = []
    item = start(workspace, lines)
    registry = programs.Programs(workspace)
    registry.add_served(item)
    assert item in registry.running()
    assert item.number == 1
    asyncio.run(registry.all[0].stop())
    assert item.running is False
    assert item not in registry.running()


@pytest.mark.parametrize(
    "sentence, key",
    [
        ("I want to write from my phone", "phone"),
        ("telefonumdan yazmak istiyorum", "phone"),
        ("connect my phone", "phone"),
        ("telefonumu bağla", "phone"),
        ("show the phone page", "phone"),
        ("stop the phone page", "phone_stop"),
        ("telefonu kapat", "phone_stop"),
    ],
)
def test_sentences_start_or_stop_the_phone_page(sentence, key):
    found = plain_words.pick(sentence)
    assert found is not None and found[0] == key
