# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A folder added for one conversation: read by alias, never written, forgotten with the conversation."""

import os
import sys
from pathlib import Path

import pytest

from anka.agent import session_folders
from tests.scripted import MODEL, call
from tests.unit.test_agent import make, project  # noqa: F401  (the fixture)
from tests.unit.test_console import console_shell  # noqa: F401  (the fixture)


@pytest.fixture
def api(tmp_path, monkeypatch):
    config = tmp_path / "config"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(config))
    root = tmp_path / "api"
    (root / "src").mkdir(parents=True)
    (root / "src" / "routes.py").write_text("def route():\n    return needle\n", encoding="utf-8")
    (root / "README.md").write_text("needle in the readme\n", encoding="utf-8")
    (root / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    return root


async def run_with(project, api, request_call):  # noqa: F811
    agent, gateway, _events = make(project, request_call, "Done.")
    agent.toolbox.add_session_folder("api", api)
    await agent.run("look", model=MODEL)
    return gateway.results()[0]


async def test_read_file_reads_an_added_folder_by_its_alias(project, api):  # noqa: F811
    text = await run_with(project, api, call("read_file", path="api:src/routes.py"))
    assert "return needle" in text


async def test_list_and_search_take_the_alias(project, api):  # noqa: F811
    listed = await run_with(project, api, call("list_files", pattern="api:*.py"))
    assert "api:src/routes.py" in listed and "README" not in listed
    found = await run_with(project, api, call("search", pattern="needle", files="api:*.py"))
    assert "api:src/routes.py:2: return needle" in found


async def test_secret_names_are_refused_in_the_added_folder(project, api):  # noqa: F811
    text = await run_with(project, api, call("read_file", path="api:.env"))
    assert "may hold secrets" in text and "TOKEN" not in text


async def test_a_private_file_of_the_added_folder_is_refused(project, api, monkeypatch):  # noqa: F811
    (api / "private").mkdir()
    (api / "private" / "plan.md").write_text("secret plan\n", encoding="utf-8")
    config = Path(os.environ["ANKA_CONFIG_DIR"])
    config.mkdir(parents=True, exist_ok=True)
    (config / "anka.yaml").write_text("private_files:\n  - private/*\n", encoding="utf-8")
    text = await run_with(project, api, call("read_file", path="api:private/plan.md"))
    assert "secret plan" not in text


async def test_a_link_leaving_the_added_folder_is_refused(project, api, tmp_path):  # noqa: F811
    outside = tmp_path / "outside.txt"
    outside.write_text("outside text\n", encoding="utf-8")
    (api / "link.txt").symlink_to(outside)
    text = await run_with(project, api, call("read_file", path="api:link.txt"))
    assert "outside text" not in text and "cannot be read" in text


async def test_an_added_folder_cannot_be_written(project, api):  # noqa: F811
    text = await run_with(project, api, call("write_file", path="api:new.txt", content="x"))
    assert "cannot be changed" in text
    assert not (api / "new.txt").exists()


def test_a_drive_letter_is_never_an_alias(tmp_path):
    assert session_folders.split("C:\\work\\x.py", {"C": tmp_path}) is None
    assert session_folders.split("C:/work/x.py", {"api": tmp_path}) is None
    assert session_folders.split("api:src/x.py", {"api": tmp_path}) == ("api", tmp_path, "src/x.py")


def test_the_alias_comes_from_the_folder_name_and_is_unique(tmp_path):
    assert session_folders.default_alias(tmp_path / "api", []) == "api"
    assert session_folders.default_alias(tmp_path / "api", ["api"]) == "api-2"
    assert session_folders.default_alias(tmp_path / "1 shop!", []).startswith("f1-shop")


async def test_the_request_is_unchanged_without_a_folder(project, api):  # noqa: F811
    agent, _gateway, _events = make(project, call("list_files"), "Done.")
    before = await agent.toolbox.request_hints("look at the api")
    agent.toolbox.add_session_folder("api", api)
    with_folder = await agent.toolbox.request_hints("look at the api")
    assert len(with_folder) == len(before) + 1
    assert (
        with_folder[0].startswith("The user added folders for this conversation")
        and "api:" in with_folder[0]
    )
    agent.toolbox.drop_session_folders()
    assert await agent.toolbox.request_hints("look at the api") == before


async def test_forgetting_the_conversation_drops_the_folder(project, api):  # noqa: F811
    agent, _gateway, _events = make(project, call("list_files"), "Done.")
    agent.toolbox.add_session_folder("api", api)
    agent.toolbox.forget()
    assert agent.toolbox.session_folders == {}


def test_the_session_command_shows_the_real_path_and_reads_after_a_yes(
    console_shell,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    api = tmp_path / "api"
    api.mkdir()
    (api / "a.py").write_text("needle\n", encoding="utf-8")
    asked = []

    async def yes(shown, no=""):
        asked.append(shown)
        return True

    monkeypatch.setattr(console_shell, "_confirmed", yes)
    console_shell.run(f"/folder session {api}")
    assert str(api.resolve()) in asked[0] and "read only" in asked[0]
    assert set(console_shell.agent.toolbox.session_folders) == {"api"}
    console_shell.run("/clear")
    assert console_shell.agent.toolbox.session_folders == {}


def test_the_session_command_refuses_the_home_folder_and_asks_nothing(
    console_shell,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))  # The same on Windows.

    async def never(_shown, no=""):
        raise AssertionError("no question for a refused folder")

    monkeypatch.setattr(console_shell, "_confirmed", never)
    with pytest.raises(RuntimeError, match="home folder"):
        console_shell.run(f"/folder session {home}")
    assert console_shell.agent.toolbox.session_folders == {}


@pytest.mark.skipif(sys.platform == "win32", reason="links need a right on Windows")
def test_a_search_does_not_follow_a_link_out_of_the_folder(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("needle outside", encoding="utf-8")
    root = tmp_path / "api"
    root.mkdir()
    (root / "own.txt").write_text("needle inside", encoding="utf-8")
    (root / "link.txt").symlink_to(outside)
    assert session_folders.search(root, "*", "needle") == ["own.txt:1: needle inside"]
