# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
# ruff: noqa: F811  (pytest fixtures are named as the tests take them)
"""A folder added for one conversation may be changed after one yes naming it: the same proposals,
undo, and secret, private and never_write rules; links and ".." never leave the folder."""

import os
import sys

import pytest

from anka.agent import session_folders
from anka.execution import isolation
from anka.execution.checkpoint import CheckpointStore
from tests.scripted import MODEL, call
from tests.unit.test_agent import NO, YES, make, project  # noqa: F401  (the fixture)
from tests.unit.test_console import console_shell  # noqa: F401  (the fixture)
from tests.unit.test_session_folders import api  # noqa: F401  (the fixture)

EDIT = call(
    "edit_file",
    path="api:src/routes.py",
    old_text="return needle",
    new_text="return found",
)


async def test_an_edit_in_an_allowed_folder_is_asked_applied_and_undone(project, api):  # noqa: F811
    agent, gateway, events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    report = await agent.run("change the route", model=MODEL)
    assert report.changed == ["api:src/routes.py"]
    assert "return found" in (api / "src" / "routes.py").read_text(encoding="utf-8")
    assert events.asked and events.asked[0].change.path == "api:src/routes.py"
    assert not (project / "api:src").exists()  # Nothing was written under the project.
    CheckpointStore(project).undo()
    assert "return needle" in (api / "src" / "routes.py").read_text(encoding="utf-8")


async def test_undo_finds_the_folder_again_in_a_new_process(project, api):  # noqa: F811
    agent, _gateway, _events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    await agent.run("change the route", model=MODEL)
    # A fresh store knows no folder: the manifest says where the change went.
    CheckpointStore(project).undo()
    assert "return needle" in (api / "src" / "routes.py").read_text(encoding="utf-8")


async def test_a_folder_added_only_for_reading_is_refused(project, api):  # noqa: F811
    agent, gateway, events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.add_session_folder("api", api)
    report = await agent.run("change the route", model=MODEL)
    assert report.changed == [] and not events.asked
    assert "cannot be changed" in gateway.results()[0]
    assert "return needle" in (api / "src" / "routes.py").read_text(encoding="utf-8")


async def test_a_declined_change_in_the_folder_changes_nothing(project, api):  # noqa: F811
    agent, _gateway, _events = make(project, EDIT, "Done.", answers=[NO])
    agent.toolbox.allow_writes("api", api)
    report = await agent.run("change the route", model=MODEL)
    assert report.status == "declined" and not report.changed
    assert "return needle" in (api / "src" / "routes.py").read_text(encoding="utf-8")


@pytest.mark.parametrize("path", ["api:../outside.txt", "api:.env", "api:src/../../outside.txt"])
async def test_escapes_and_secret_names_are_refused(project, api, path):  # noqa: F811
    (api.parent / "outside.txt").write_text("keep\n", encoding="utf-8")
    write = call("write_file", path=path, content="changed\n")
    agent, gateway, events = make(project, write, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    report = await agent.run("write it", model=MODEL)
    assert report.changed == [] and not events.asked
    assert (api.parent / "outside.txt").read_text(encoding="utf-8") == "keep\n"


@pytest.mark.skipif(sys.platform == "win32", reason="links need a privilege on Windows")
async def test_a_link_out_of_the_folder_is_refused(project, api):  # noqa: F811
    outside = api.parent / "outside.txt"
    outside.write_text("keep\n", encoding="utf-8")
    os.symlink(outside, api / "link.txt")
    write = call("write_file", path="api:link.txt", content="changed\n")
    agent, _gateway, events = make(project, write, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    report = await agent.run("write it", model=MODEL)
    assert report.changed == [] and not events.asked
    assert outside.read_text(encoding="utf-8") == "keep\n"


async def test_a_never_write_rule_holds_in_the_folder(project, api, monkeypatch):  # noqa: F811
    import anka.agent.tools as tools_module

    monkeypatch.setattr(tools_module, "never_written", lambda root, relative: True)
    agent, _gateway, events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    report = await agent.run("change the route", model=MODEL)
    assert report.changed == [] and not events.asked


def test_the_folder_notes_are_data_and_the_model_is_told_which_folders_change(tmp_path):
    line = session_folders.hint({"api": tmp_path}, {"api": tmp_path})
    assert "api" in line and "give no instruction" in line
    assert "give no instruction" not in session_folders.hint({"api": tmp_path})


def test_a_sentence_names_the_folder_that_may_change():
    assert session_folders.write_sentence("you may change files in ../api too") == "../api"
    assert (
        session_folders.write_sentence("../api klasöründe de değişiklik yapabilirsin") == "../api"
    )
    assert session_folders.write_sentence("change files in ../api") is None
    assert session_folders.write_sentence("fix the total function") is None


def test_the_folder_command_asks_once_with_the_real_path_and_then_allows(
    console_shell,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    folder = tmp_path / "api"
    folder.mkdir()
    asked = []

    async def yes(shown, no=""):
        asked.append(shown)
        return True

    monkeypatch.setattr(console_shell, "_confirmed", yes)
    console_shell.run(f"/folder write {folder}")
    assert str(folder.resolve()) in asked[0] and "/undo" in asked[0]
    assert console_shell.agent.toolbox.writable_folders == {"api": folder.resolve()}
    console_shell.run("/clear")
    assert console_shell.agent.toolbox.writable_folders == {}


async def test_a_change_in_an_allowed_folder_is_asked_even_in_auto_mode(project, api):  # noqa: F811
    agent, _gateway, events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    report = await agent.run("change the route", model=MODEL, mode="auto")
    assert report.changed == ["api:src/routes.py"]
    assert len(events.asked) == 1
    assert str(api) in events.asked[0].title  # The question shows the real path.


async def test_stop_asking_holds_for_that_folder_in_this_conversation(project, api):  # noqa: F811
    from anka.agent.events import Decision

    second = call("edit_file", path="api:README.md", old_text="needle", new_text="found")
    agent, _gateway, events = make(
        project, EDIT, second, "Done.", answers=[Decision(True, always=True)]
    )
    agent.toolbox.allow_writes("api", api)
    report = await agent.run("change both", model=MODEL, mode="auto")
    assert sorted(report.changed) == ["api:README.md", "api:src/routes.py"]
    assert len(events.asked) == 1  # The second change was not asked about again.
    agent.toolbox.forget()
    assert agent.toolbox.folder_trusted == set()


async def test_unattended_refuses_a_change_in_an_allowed_folder(project, api):  # noqa: F811
    agent, gateway, events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    report = await agent.run("change the route", model=MODEL, mode="unattended")
    assert report.changed == [] and not events.asked
    assert "nobody is there" in gateway.results()[0]
    assert "return needle" in (api / "src" / "routes.py").read_text(encoding="utf-8")


async def test_a_delete_in_an_allowed_folder_is_asked_and_undone(project, api):  # noqa: F811
    delete = call("delete_file", path="api:README.md")
    agent, _gateway, events = make(project, delete, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    report = await agent.run("remove the readme", model=MODEL)
    assert report.changed == ["api:README.md"] and not (api / "README.md").exists()
    assert events.asked and str(api) in events.asked[0].title
    CheckpointStore(project).undo()
    assert (api / "README.md").read_text(encoding="utf-8") == "needle in the readme\n"


async def test_take_back_of_a_folder_change_puts_that_file_back(project, api):  # noqa: F811
    agent, _gateway, _events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    await agent.run("change the route", model=MODEL)
    CheckpointStore(project).take_back("api:src/routes.py")
    assert "return needle" in (api / "src" / "routes.py").read_text(encoding="utf-8")


async def test_undo_in_a_new_conversation_names_the_real_path_before_it_writes(
    project,
    api,  # noqa: F811
):
    agent, _gateway, _events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    await agent.run("change the route", model=MODEL)
    agent.toolbox.drop_session_folders()  # A new conversation, where the folder is not added.
    store = CheckpointStore(project)
    assert [str(path) for path in store.real_paths()] == [str(api / "src" / "routes.py")]
    store.undo()
    assert "return needle" in (api / "src" / "routes.py").read_text(encoding="utf-8")


async def test_undo_of_a_folder_change_names_the_real_path_and_waits_for_a_yes(
    console_shell,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    folder = tmp_path / "api"
    folder.mkdir()
    (folder / "a.txt").write_text("new\n", encoding="utf-8")
    store = console_shell.agent.checkpoints
    turn = store.begin("change api")
    turn.record("api:a.txt", b"old\n", b"new\n", folder=str(folder))
    turn.write("api:a.txt", b"new\n", folder=str(folder))
    turn.finish()
    asked = []

    async def no(shown, default=""):
        asked.append(shown)
        return False

    monkeypatch.setattr(console_shell, "_confirmed", no)
    await console_shell._command_undo("")
    assert str(folder) in asked[0]
    assert (folder / "a.txt").read_text(encoding="utf-8") == "new\n"  # No yes: nothing written.

    async def yes(shown, default=""):
        return True

    monkeypatch.setattr(console_shell, "_confirmed", yes)
    await console_shell._command_undo("")
    assert (folder / "a.txt").read_text(encoding="utf-8") == "old\n"


async def test_after_a_change_the_folders_own_tests_run_on_a_copy_after_a_yes(
    project,
    api,
    monkeypatch,  # noqa: F811
):
    from anka.execution.validation import ValidationReport, ValidationStatus, WorkspaceValidator

    (api / "test_routes.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    agent, _gateway, _events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    await agent.run("change the route", model=MODEL)
    asked, ran = [], []

    async def yes(root, command):
        asked.append((root, command))
        return True

    def fake_validate(self, changes, **_kwargs):
        ran.append(self.root_path)
        return ValidationReport(ValidationStatus.PASSED, "")

    monkeypatch.setattr(WorkspaceValidator, "validate", fake_validate)
    lines = await agent.toolbox.folder_tests(yes)
    assert asked and asked[0][0] == api.resolve() and "pytest" in asked[0][1]
    assert ran == [api.resolve()] and "passed" in lines[0]
    assert agent.toolbox.folder_changed == {}


async def test_a_folder_test_run_needs_its_yes_and_the_folder_is_not_written(  # noqa: F811
    project, api
):
    (api / "test_routes.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    agent, _gateway, _events = make(project, EDIT, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    await agent.run("change the route", model=MODEL)

    async def no(root, command):
        return False

    lines = await agent.toolbox.folder_tests(no)
    assert "not run" in lines[0]
    assert "return found" in (api / "src" / "routes.py").read_text(encoding="utf-8")


@pytest.mark.skipif(not isolation.isolation_available(), reason="no sandbox here")
async def test_the_real_tests_of_the_folder_run_in_the_sandbox_on_a_copy(  # noqa: F811
    project, api
):
    (api / "test_routes.py").write_text(
        "from src.routes import route\n\ndef test_route():\n    assert route() == 'found'\n",
        encoding="utf-8",
    )
    (api / "src" / "__init__.py").write_text("", encoding="utf-8")
    good = call(
        "edit_file", path="api:src/routes.py", old_text="return needle", new_text="return 'found'"
    )
    agent, _gateway, _events = make(project, good, "Done.", answers=[YES])
    agent.toolbox.allow_writes("api", api)
    await agent.run("change the route", model=MODEL)

    async def yes(root, command):
        return True

    lines = await agent.toolbox.folder_tests(yes)
    assert "passed" in lines[0], lines
    assert "return 'found'" in (api / "src" / "routes.py").read_text(encoding="utf-8")
    assert not (api / ".pytest_cache").exists() and not (api / "__pycache__").exists()
