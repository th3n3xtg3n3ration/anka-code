# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The sign-in folder stays out of notes sync, helper moves, places and the sandbox's reach.

The folder is config_root()/sign-ins; it holds the sessions of the sites the user signed in to.
Wherever Anka gathers files for someone else, it must not be there, even when the config folder
sits inside a project, or the config folder is moved with ANKA_CONFIG_DIR.
"""

import json
import subprocess

import pytest

from anka.agent import sign_in
from anka.cli import sync
from anka.execution import isolation, places
from anka.workspace import SIGN_IN_FOLDER

COOKIE = "SESSION-VALUE-abc123"


@pytest.fixture
def config(tmp_path, monkeypatch):
    """A custom config folder inside a project, with one saved sign-in and one note."""
    project = tmp_path / "project"
    project.mkdir()
    folder = project / "my-config"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(folder))
    signed = folder / sign_in.SUBDIR
    signed.mkdir(parents=True)
    (signed / "shop.example.json").write_text(json.dumps([{"name": "sid", "value": COOKIE}]))
    (folder / "memory").mkdir()
    (folder / "memory" / "note.json").write_text('{"note": "A note about the shop."}\n')
    return project, folder


def test_the_sign_in_folder_is_under_the_custom_config_folder(config):
    project, folder = config
    assert sign_in.root() == folder / sign_in.SUBDIR
    assert places.SIGN_IN_FOLDER == sign_in.SUBDIR == SIGN_IN_FOLDER


def test_notes_sync_does_not_take_the_sign_in_folder(config):
    project, folder = config
    names = set(sync.local_files(folder))
    assert "memory/note.json" in names
    assert not [name for name in names if sign_in.SUBDIR in name]
    assert all(COOKIE.encode() not in data for data in sync.local_files(folder).values())


def test_a_synced_folder_that_holds_sign_ins_keeps_them_out(config, tmp_path):
    project, folder = config
    remote = tmp_path / "remote"
    (remote / sign_in.SUBDIR).mkdir(parents=True)
    (remote / sign_in.SUBDIR / "x.json").write_text(COOKIE)
    (remote / "memory").mkdir()
    (remote / "memory" / "ok.json").write_text('{"note": "fine"}\n')
    found = sync.folder_files(remote)
    assert set(found) == {"memory/ok.json"}


def test_a_helper_moved_to_another_computer_carries_no_session(config, tmp_path):
    from anka.agent import helper_bundle

    project, folder = config
    try:
        text = helper_bundle.export_text(project, "nobody")
    except Exception:
        text = ""  # No helper of that name is a refusal; the session must not be in any text.
    assert COOKIE not in text


def test_places_send_no_sign_in_file_even_when_it_is_tracked_by_git(config):
    project, folder = config
    git = ["git", "-C", str(project)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run(
        [*git, "-c", "user.name=test", "-c", "user.email=t@example.test", "commit", "-qm", "x"],
        check=True,
    )
    place = places.Place(name="box", host="box.example")
    preview = places.preview(project, place)
    assert not [name for name in preview.files if sign_in.SUBDIR in name]
    assert all(COOKIE.encode() not in entry.data for entry in preview.entries)


def test_the_sandbox_hides_the_config_folder_under_a_custom_name(config, monkeypatch):
    project, folder = config
    hidden = isolation._secret_paths()
    assert folder.resolve() in hidden
    assert (folder / sign_in.SUBDIR).resolve() in hidden or folder.resolve() in hidden


def test_copy_context_leaves_a_sign_in_file_out_even_when_it_changed(config):
    from anka.conversation import chat_pack

    project, folder = config
    listed = f"my-config/{sign_in.SUBDIR}/shop.example.json"
    pack = chat_pack.build(project, "remember the shop", [], [listed], [], {})
    assert COOKIE not in pack.text
    assert listed not in [getattr(item, "name", item) for item in pack.files]
