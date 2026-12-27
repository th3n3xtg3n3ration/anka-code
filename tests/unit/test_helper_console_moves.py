# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The helper console: notes search, export and import; the page shows the tools a file names."""

import asyncio
import json

import pytest

from anka.agent.helpers import HelperStore
from anka.cli import helper as cli
from anka.cli import helper_console
from anka.workspace import config_root
from tests.scripted import ScriptedGateway
from tests.unit.test_helper_run import (  # noqa: F401
    AGENT,
    Screen,  # noqa: F401
    console_shell,
    root,
)


def test_find_keeps_the_notes_that_hold_every_word_ignoring_capitals(root):  # noqa: F811
    store = HelperStore(root, "reviewer")
    store.add_note("Payments are checked in pay.py")
    store.add_note("calc.py has no tests")
    assert cli.find_notes(store, "PAY pay.py") == ["Payments are checked in pay.py"]
    assert cli.find_notes(store, "payments tests") == []
    assert cli.find_notes(store, "") == []


def test_the_console_find_prints_the_notes_and_says_when_there_are_none(root):  # noqa: F811
    store = HelperStore(root, "reviewer")
    store.add_note("Payments are checked in pay.py")
    shell = console_shell(root, ScriptedGateway(), Screen())
    asyncio.run(helper_console.command(shell, "reviewer find payments"))
    assert "Payments are checked in pay.py" in shell.output()
    asyncio.run(helper_console.command(shell, "reviewer find refunds"))
    assert "No note of reviewer has all of those words" in shell.output()
    with pytest.raises(RuntimeError):
        asyncio.run(helper_console.command(shell, "reviewer find"))


def test_the_console_export_writes_a_new_file_and_refuses_to_replace_one(root, tmp_path):  # noqa: F811
    HelperStore(root, "reviewer").add_note("calc.py has no tests")
    target = tmp_path / "moved.json"
    shell = console_shell(root, ScriptedGateway(), Screen())
    asyncio.run(helper_console.command(shell, f"reviewer export {target}"))
    assert json.loads(target.read_text(encoding="utf-8"))["notes"] == ["calc.py has no tests"]
    with pytest.raises(RuntimeError, match="already there"):
        asyncio.run(helper_console.command(shell, f"reviewer export {target}"))


def test_the_console_import_shows_the_file_and_takes_it_in_only_with_yes(root, tmp_path):  # noqa: F811
    HelperStore(root, "reviewer").add_note("calc.py has no tests")
    moved = tmp_path / "moved.json"
    asyncio.run(
        helper_console.command(
            console_shell(root, ScriptedGateway(), Screen()), f"reviewer export {moved}"
        )
    )
    other = root.parent / "other"
    (other / ".anka" / "agents").mkdir(parents=True)
    shell = console_shell(other, ScriptedGateway(), Screen())
    asyncio.run(helper_console.command(shell, f"import {moved}"))
    assert "Take it in with: /helper import" in shell.output()
    assert HelperStore(other, "reviewer").notes() == []
    assert not (config_root() / "agents" / "reviewer.md").exists()
    asyncio.run(helper_console.command(shell, f"import {moved} yes"))
    assert "Taken in as reviewer" in shell.output()
    assert HelperStore(other, "reviewer").notes() == ["calc.py has no tests"]


def test_the_console_import_refuses_a_broken_file(root, tmp_path):  # noqa: F811
    broken = tmp_path / "broken.json"
    broken.write_text("not json", encoding="utf-8")
    shell = console_shell(root, ScriptedGateway(), Screen())
    with pytest.raises(RuntimeError, match="cannot be read"):
        asyncio.run(helper_console.command(shell, f"import {broken} yes"))
    assert not (config_root() / "agents" / "reviewer.md").exists()


def test_the_page_names_the_tools_and_servers_the_file_asks_for(root):  # noqa: F811
    (root / ".anka" / "agents" / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews code\ntools: read_file, edit_file\n"
        "servers: docs\n---\nReview.\n",
        encoding="utf-8",
    )
    head = cli.head_of(root, "reviewer")
    assert head[0] == "Job: Reviews code"
    assert head[1] == "Tools it may use: read_file, server docs"
    page = cli.page(HelperStore(root, "reviewer"), head)
    assert page[:2] == head
    assert cli.head_of(root, "nobody") == []
