# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Saved conversations: titles, copies, the list, and the search."""

import json
import os
import sys
import time

import pytest
from typer.testing import CliRunner

from anka.cli.main import app
from anka.conversation.session import ConversationTurn, SessionManager, _fold, _may_contain


def stored(manager, workspace, request, answer="Done.", title="", messages=()):
    """Save one conversation the way the agent does; return its name."""
    manager.start_new()
    session = manager.get_or_create_session()
    session.workspace, session.title, session.messages = str(workspace), title, list(messages)
    session.add_turn(ConversationTurn("turn-1", request, answer))
    manager.save_session(session)
    return session.session_id


def test_a_title_is_kept_and_a_copy_leaves_the_original_alone(tmp_path):
    manager = SessionManager(tmp_path)
    original = stored(manager, "/p", "fix the parser", title="Parser")
    before = (tmp_path / f"{original}.json").read_bytes()
    copy = manager.fork()
    assert copy.session_id != original and copy.title == "Parser"
    copy.add_turn(ConversationTurn("turn-2", "now the lexer", "Done."))
    manager.save_session(copy)
    assert (tmp_path / f"{original}.json").read_bytes() == before
    again = SessionManager(tmp_path)
    assert [turn.user_prompt for turn in again.resume(original).turns] == ["fix the parser"]
    assert again.resume(original).title == "Parser"
    assert len(again.resume(copy.session_id).turns) == 2


def test_the_list_is_the_projects_newest_first(tmp_path):
    manager = SessionManager(tmp_path)
    old = stored(manager, "/p", "first   request\nof all")
    other = stored(manager, "/elsewhere", "another project")
    new = stored(manager, "/p", "second request", title="Named")
    os.utime(tmp_path / f"{old}.json", (1_000, 1_000))
    found, unreadable = manager.summaries("/p")
    assert [item.session_id for item in found] == [new, old] and unreadable == 0
    assert (found[0].title, found[1].title) == ("Named", "")
    assert found[1].first_request == "first request of all" and found[1].turns == 1
    assert other in [item.session_id for item in manager.summaries()[0]]
    assert len(manager.summaries("/p", limit=1)[0]) == 1


def test_a_search_reads_requests_answers_and_titles_only(tmp_path):
    manager = SessionManager(tmp_path)
    hidden = [
        {
            "role": "tool",
            "content": "API_TOKEN=tok-in-tool-output",
            "metadata": {"name": "run_command", "images": [{"data": "tok-in-picture"}]},
        },
        {"role": "assistant", "content": "", "metadata": {"native": {"signed": "tok-in-native"}}},
    ]
    asked = stored(
        manager, "/p", "Why does the Scheduler drift?", "Its clock is wrong.", "", hidden
    )
    answered = stored(manager, "/p", "anything", "Look at the İstanbul timezone table, çok önemli.")
    named = stored(manager, "/p", "something", title="Release notes")

    def ids(text):
        return [item.session_id for item in manager.summaries("/p", text)[0]]

    assert ids("scheduler DRIFT") == [asked]
    assert ids("istanbul timezone") == ids("ÇOK ÖNEMLİ") == ids("ISTANBUL") == [answered]
    assert ids("release") == [named]
    assert ids("no such text") == []
    assert "clock is wrong" in manager.summaries("/p", "clock")[0][0].snippet
    # What a tool returned, pictures, and signed reasoning are neither found nor shown.
    for secret in ("tok-in-tool-output", "tok-in-picture", "tok-in-native", "API_TOKEN"):
        assert ids(secret) == []
    shown = json.dumps([vars(item) for item in manager.summaries("/p", "scheduler")[0]])
    assert "tok-in" not in shown and "API_TOKEN" not in shown


@pytest.mark.parametrize(
    "needle", ["i", "k", "istanbul", "işik", "ab", "é", "a b", '"', "\\", "x1", "plain"]
)
def test_skipping_a_file_unread_never_loses_a_match(needle):
    texts = ("İSTANBUL", "\u212a", "IŞIK ışık", "a\u0307b", "É a b", 'say "hi" \\ X1', "Plain")
    assert any(needle in _fold(text) for text in texts)
    for text in texts:
        for raw in (json.dumps({"t": text}, indent=2), json.dumps({"t": text}, ensure_ascii=False)):
            if needle in _fold(text):
                assert _may_contain(raw, needle), (needle, text)
    assert not _may_contain(json.dumps({"a": "nothing here"}), "scheduler")


def test_damaged_files_are_counted_and_the_rest_is_listed(tmp_path):
    manager = SessionManager(tmp_path)
    good = stored(manager, "/p", "a good one about parsers")
    whole = (tmp_path / f"{good}.json").read_text(encoding="utf-8")
    (tmp_path / "session-cutoff.json").write_text(whole[:-20], encoding="utf-8")
    (tmp_path / "session-binary.json").write_bytes(b"\xff\xfe\x00parsers")
    (tmp_path / "session-list.json").write_text('["parsers"]', encoding="utf-8")
    (tmp_path / "session-shape.json").write_text('{"turns": ["parsers", 3]}', encoding="utf-8")
    (tmp_path / "session-odd.json").write_text(
        '{"turns": [{"user_prompt": 5}], "title": 7, "workspace": ["parsers"]}', encoding="utf-8"
    )
    (tmp_path / "session-folder.json").mkdir()
    for search in ("", "parsers"):
        found, unreadable = manager.summaries("/p", search)
        assert [item.session_id for item in found] == [good]
        assert unreadable == 4


def test_hundreds_of_long_conversations_are_listed_and_searched_quickly(tmp_path):
    manager = SessionManager(tmp_path)
    output = [{"role": "tool", "content": "line of output\n" * 700, "metadata": {}}] * 10
    first = stored(manager, "/p", "request number 0", messages=output)
    whole = (tmp_path / f"{first}.json").read_text(encoding="utf-8")
    assert len(whole) > 100_000
    for number in range(1, 300):
        text = whole.replace("request number 0", f"request number {number}")
        (tmp_path / f"session-{number:08d}.json").write_text(text, encoding="utf-8")
    started = time.perf_counter()
    assert len(manager.summaries("/p", limit=500)[0]) == 300
    assert [item.first_request for item in manager.summaries("/p", "NUMBER 299")[0]] == [
        "request number 299"
    ]
    assert manager.summaries("/p", "not in any of them")[0] == []
    # Well under a second on a laptop; the limit only catches work that grows much faster.
    assert time.perf_counter() - started < 20


@pytest.fixture
def project(tmp_path, monkeypatch):
    folder = tmp_path / "project"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder.resolve()


def test_anka_sessions_lists_searches_and_says_how_to_go_on(project):
    runner = CliRunner()
    assert "no earlier conversations" in runner.invoke(app, ["sessions"]).output
    manager = SessionManager()
    first = stored(manager, project, "make the \x1b[31mparser\x1b[0m faster", "It is faster now.")
    second = stored(manager, project, "write the release notes", title="Release [bold]0.23")
    stored(manager, "/elsewhere", "parser of another project")
    (manager.storage_dir / "session-broken.json").write_text("{", encoding="utf-8")
    listed = runner.invoke(app, ["sessions"])
    assert listed.exit_code == 0
    assert first in listed.output and second in listed.output
    assert "Release [bold]0.23" in listed.output and "\x1b" not in listed.output
    assert "1 file could not be read" in listed.output and "/resume <id>" in listed.output
    assert "another project" not in listed.output
    found = runner.invoke(app, ["sessions", "--search", "FASTER NOW"])
    assert first in found.output and second not in found.output
    assert "It is faster now." in found.output
    missing = runner.invoke(app, ["sessions", "--search", "kubernetes"])
    assert "holds that text" in missing.output and missing.exit_code == 0
    assert len(runner.invoke(app, ["sessions", "-n", "1"]).output.split("session-")) == 2


def test_a_file_nested_too_deep_is_one_damaged_file_not_a_crash(tmp_path):
    manager = SessionManager(tmp_path)
    good = stored(manager, "/p", "a good one about parsers")
    deep = '{"turns": ' + "[" * 100_000 + "]" * 100_000 + ', "about": "parsers"}'
    (tmp_path / "session-deep.json").write_text(deep, encoding="utf-8")
    for search in ("", "parsers"):
        found, unreadable = manager.summaries("/p", search)
        assert [item.session_id for item in found] == [good] and unreadable == 1


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="the test writes a file name with control characters, which Windows does not allow",
)
def test_a_name_that_resume_refuses_is_not_offered(tmp_path):
    manager = SessionManager(tmp_path)
    good = stored(manager, "/p", "a good one")
    whole = (tmp_path / f"{good}.json").read_text(encoding="utf-8")
    for name in ("session-\x1b[31mred", "session-two words", "session-" + "x" * 130):
        (tmp_path / f"{name}.json").write_text(whole, encoding="utf-8")
        with pytest.raises(ValueError):
            SessionManager(tmp_path).resume(name)
    found, unreadable = manager.summaries("/p")
    assert [item.session_id for item in found] == [good] and unreadable == 0
    # The picker of /resume reads the same folder and must not fail on them either.
    assert [item.session_id for item in manager.list_sessions()] == [good]


def test_without_a_terminal_nothing_is_cut_off(project):
    manager = SessionManager()
    title = " ".join(["word"] * 16)
    request = "the request " + "z" * 40 + " ends with the match"
    stored(manager, project, request, title=title)
    found = CliRunner().invoke(app, ["sessions", "--search", "the match"])
    assert title in found.output and "ends with the match" in found.output
    assert "…" not in found.output.splitlines()[0]
