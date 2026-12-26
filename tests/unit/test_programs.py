# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Programs that keep running, and formatters after a change."""

import asyncio
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

import pytest

from anka.agent import Decision
from anka.agent.permissions import Permissions
from anka.agent.programs import MAX_RUNNING, Programs
from anka.execution.isolation import isolation_available
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, needs_commands

YES, NO = Decision(True), Decision(False)
PYTHON = Path(sys.executable).as_posix()
SLEEPER = f"{PYTHON} -c 'import os, time; print(os.getpid(), flush=True); time.sleep(300)'"
# Not HTTPServer: it asks for this computer's name first, which can take a minute.
SERVER = (
    f'{PYTHON} -uc \'import http.server as h, socketserver as c; s = c.TCPServer(("127.0.0.1", 0), '
    'h.SimpleHTTPRequestHandler); print("port", s.server_address[1], flush=True); s.serve_forever()\''
)


@pytest.fixture
def programs(tmp_path):
    programs = Programs(tmp_path)
    yield programs
    programs.close()


def alive(pid):
    if os.name == "nt":
        listing = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True)
        return str(pid).encode() in listing.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


async def gone(pid):
    for _ in range(60):
        if not alive(pid):
            return True
        await asyncio.sleep(0.05)
    return False


async def test_a_server_runs_until_it_is_stopped(programs, tmp_path):
    (tmp_path / "hello.txt").write_text("hi", encoding="utf-8")
    server = await programs.start(SERVER)
    await programs.wait(server, 60)  # Until its first words, on a slow computer too.
    port = server.news().split()[1]
    address = f"http://127.0.0.1:{port}/hello.txt"
    read = await asyncio.to_thread(lambda: urllib.request.urlopen(address, timeout=5).read())
    assert read == b"hi"
    await programs.wait(server, 5)
    assert "GET /hello.txt" in server.news() and server.news() == ""
    await server.stop()
    assert not server.running and programs.running() == []


async def test_stopping_reaches_what_a_program_started(programs, tmp_path):
    program = await programs.start(f"trap '' TERM; {SLEEPER} & wait; sleep 300")
    await programs.wait(program, 10)
    child = int(program.news())
    assert alive(child)
    await program.stop()
    assert await gone(child)


async def test_leaving_ends_everything_even_after_the_first_process(programs):
    program = await programs.start(f"{SLEEPER} &")
    await asyncio.sleep(1)
    assert not program.running
    child = int(program.news())
    programs.close()
    assert await gone(child)


async def test_provider_keys_stay_out(programs, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    program = await programs.start("echo [$OPENAI_API_KEY]")
    assert program.news().strip() == "[]"


async def test_there_is_a_limit_and_much_output_is_shortened(programs):
    noisy = await programs.start("yes | head -c 100000")
    news = noisy.news()
    assert len(news) < 17_000 and "84000 bytes left out" in news
    with pytest.raises(RuntimeError, match="no program 9"):
        programs.find(9)
    from anka.agent import programs as module

    module_seconds, module.START_SECONDS = module.START_SECONDS, 0.0
    try:
        for _ in range(MAX_RUNNING):
            await programs.start("sleep 300")
        with pytest.raises(RuntimeError, match="stop one first"):
            await programs.start("sleep 300")
    finally:
        module.START_SECONDS = module_seconds


async def test_the_agent_starts_reads_and_stops_one(programs, tmp_path):
    start = call("start_program", command="echo ready; sleep 300")
    agent, gateway, events = make(
        tmp_path,
        start,
        [call("read_program", number=1), call("stop_program", number="1")],
        "Done.",
        answers=[YES],
        programs=programs,
    )
    await agent.run("go", model=MODEL, mode="auto")
    started, read, stopped = gateway.results()
    assert "running" in started and "ready" in started
    assert "(none)" in read and "ended with exit code" in stopped
    assert [item.kind for item in events.asked] == ["program"]


@pytest.mark.parametrize("mode, reason", [("plan", "plan mode"), ("unattended", "nobody")])
async def test_nothing_is_started_when_it_should_not_be(programs, tmp_path, mode, reason):
    start = call("start_program", command="touch made")
    agent, gateway, events = make(tmp_path, start, "Done.", programs=programs)
    await agent.run("go", model=MODEL, mode=mode)
    assert reason in gateway.results()[0] and not events.asked and not programs.all


async def test_a_declined_program_does_not_start(programs, tmp_path):
    start = call("start_program", command="touch made")
    agent, _gateway, _events = make(tmp_path, start, answers=[NO], programs=programs)
    assert (await agent.run("go", model=MODEL)).status == "declined"
    assert not programs.all


# Formatters ---------------------------------------------------------------

needs_sandbox = pytest.mark.skipif(not isolation_available(), reason="no sandbox")
UPPER = 'for f in {files}; do tr a-z A-Z < "$f" > "$TMPDIR/x" && cat "$TMPDIR/x" > "$f"; done'
WRITE = [
    call("write_file", path="a b.txt", content="abc\n"),
    call("write_file", path="c.md", content="abc\n"),
]


@needs_commands
async def test_changed_files_are_formatted_and_undone_as_one(tmp_path):
    (tmp_path / "old.txt").write_text("abc\n", encoding="utf-8")
    agent, _gateway, events = make(tmp_path, WRITE, "Done.", formatters={"*.txt, *.rst": UPPER})
    await agent.run("go", model=MODEL, mode="auto")
    assert (tmp_path / "a b.txt").read_text(encoding="utf-8") == "ABC\n"
    assert (tmp_path / "c.md").read_text(encoding="utf-8") == "abc\n"
    assert (tmp_path / "old.txt").read_text(encoding="utf-8") == "abc\n"
    assert any(note.startswith("Formatted") for note in events.notes) and not events.asked
    agent.checkpoints.undo()
    assert not (tmp_path / "a b.txt").exists()


@needs_commands
async def test_a_formatter_is_asked_for_and_a_no_does_not_stop_the_work(tmp_path):
    agent, _gateway, events = make(
        tmp_path,
        WRITE[0],
        "Done.",
        call("write_file", path="d.txt", content="abc\n"),
        "Done.",
        answers=[YES, NO, YES],
        formatters={"*.txt": UPPER},
    )
    assert (await agent.run("go", model=MODEL)).status == "done"
    assert (await agent.run("go", model=MODEL)).status == "done"
    assert [item.kind for item in events.asked] == ["edit", "command", "edit"]
    assert (tmp_path / "a b.txt").read_text(encoding="utf-8") == "abc\n"


@needs_commands
async def test_always_covers_the_formatter_for_all_files(tmp_path):
    agent, _gateway, events = make(
        tmp_path,
        WRITE[0],
        "Done.",
        call("write_file", path="d.txt", content="abc\n"),
        "Done.",
        answers=[YES, Decision(True, True), YES],
        formatters={"*.txt": UPPER},
    )
    await agent.run("go", model=MODEL)
    await agent.run("go", model=MODEL)
    assert (tmp_path / "d.txt").read_text(encoding="utf-8") == "ABC\n"
    assert Permissions(tmp_path).allows(f"format:{UPPER}")


@needs_commands
async def test_a_broken_formatter_is_named(tmp_path):
    agent, _gateway, events = make(
        tmp_path, WRITE[0], "Done.", formatters={"*.txt": "no-such-formatter"}
    )
    assert (await agent.run("go", model=MODEL, mode="auto")).status == "done"
    assert any("no-such-formatter" in note for note in events.notes)
