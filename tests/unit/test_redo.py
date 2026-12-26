# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""/redo: the last /undo comes back, as long as the files are as the undo left them."""

import pytest

from anka.execution.checkpoint import CheckpointStore
from anka.execution.redo import Redo


def change(store, relative, content, description="change"):
    checkpoint = store.begin(description)
    checkpoint.write(relative, content)
    checkpoint.finish()


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.txt").write_bytes(b"one\n")
    store = CheckpointStore(root, tmp_path / "state")
    return root, store


def test_redo_brings_back_what_undo_took_and_undo_again_takes_it_back(project):
    root, store = project
    change(store, "a.txt", b"two\n")
    Redo(store).undo()
    assert (root / "a.txt").read_bytes() == b"one\n"
    Redo(store).redo()
    assert (root / "a.txt").read_bytes() == b"two\n"
    Redo(store).undo()
    assert (root / "a.txt").read_bytes() == b"one\n"


def test_a_new_file_is_removed_by_undo_and_made_again_by_redo(project):
    root, store = project
    change(store, "new.txt", b"fresh\n")
    Redo(store).undo()
    assert not (root / "new.txt").exists()
    Redo(store).redo()
    assert (root / "new.txt").read_bytes() == b"fresh\n"


def test_a_deleted_file_comes_back_deleted(project):
    root, store = project
    change(store, "a.txt", None)
    Redo(store).undo()
    assert (root / "a.txt").read_bytes() == b"one\n"
    Redo(store).redo()
    assert not (root / "a.txt").exists()


def test_a_change_by_hand_since_the_undo_refuses_and_writes_nothing(project):
    root, store = project
    change(store, "a.txt", b"two\n")
    Redo(store).undo()
    (root / "a.txt").write_bytes(b"by hand\n")
    with pytest.raises(RuntimeError, match="changed after the undo"):
        Redo(store).redo()
    assert (root / "a.txt").read_bytes() == b"by hand\n"
    with pytest.raises(RuntimeError, match="nothing to redo"):
        Redo(store).redo()


def test_a_later_change_ends_the_redo(project):
    root, store = project
    change(store, "a.txt", b"two\n")
    Redo(store).undo()
    change(store, "a.txt", b"three\n", "next request")
    with pytest.raises(RuntimeError, match="later change"):
        Redo(store).redo()
    assert (root / "a.txt").read_bytes() == b"three\n"


def test_an_undo_after_an_undo_keeps_only_the_last_one(project):
    root, store = project
    change(store, "a.txt", b"two\n")
    Redo(store).undo()
    change(store, "a.txt", b"three\n")
    Redo(store).undo()  # Takes back "three" and replaces the redo.
    assert (root / "a.txt").read_bytes() == b"one\n"
    Redo(store).redo()
    assert (root / "a.txt").read_bytes() == b"three\n"


def test_redo_without_an_undo_says_so(project):
    _, store = project
    with pytest.raises(RuntimeError, match="nothing to redo"):
        Redo(store).redo()


def test_undo_with_nothing_to_undo_keeps_no_redo(project):
    _, store = project
    with pytest.raises(RuntimeError, match="nothing to undo"):
        Redo(store).undo()
    assert not (store.directory / "redo" / "last").exists()
