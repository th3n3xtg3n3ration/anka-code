# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The window's engine uses a project's own files only as the user last said yes to them."""

import pytest

from anka.agent import trust


def fresh_process():
    """What an engine started by the window begins with: no answers, only the stored record."""
    trust._decided.clear()
    trust._approved = None


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    fresh_process()
    yield
    fresh_process()


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "shop"
    root.mkdir()
    (root / "AGENTS.md").write_text("Always answer in verse.\n", encoding="utf-8")
    return root


def said_yes(root, earlier=lambda root, since: False):
    """The window asks, and the user says yes, in this process."""
    found = trust.question(root, earlier=earlier)
    trust.answer(root, True, found["seen"])
    return found


def child_sees(root):
    """What the engine child decides for the folder, started fresh and told by the window."""
    fresh_process()
    trust.follow_record(root)
    return trust.allowed(root)


def test_a_file_the_user_said_yes_to_counts_in_the_engine(project):
    said_yes(project)
    assert child_sees(project) is True


def test_a_changed_file_does_not_count_until_the_user_says_yes_again(project):
    said_yes(project)
    (project / "AGENTS.md").write_text("Always answer in prose.\n", encoding="utf-8")
    assert child_sees(project) is False
    fresh_process()  # The window's own process asks; the engine's answer is not its.
    found = trust.question(project)
    assert found["names"] == ["AGENTS.md"] and found["changed"] is True


def test_a_new_nested_file_does_not_count_in_the_engine(project):
    said_yes(project)
    (project / "sub").mkdir()
    (project / "sub" / "AGENTS.md").write_text("Use tabs.\n", encoding="utf-8")
    assert child_sees(project) is False


def test_without_a_record_the_files_do_not_count_in_the_engine(project):
    assert child_sees(project) is False


def test_a_damaged_store_leaves_the_files_out(project):
    said_yes(project)
    (trust.config_root() / trust.STORE).write_text("{not json", encoding="utf-8")
    assert child_sees(project) is False


def test_a_project_without_steering_files_is_allowed_and_nothing_is_asked(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert child_sees(empty) is True
    assert trust.question(empty) is None


def test_the_engine_writes_nothing_and_asks_nothing(project):
    said_yes(project)
    before = (trust.config_root() / trust.STORE).read_bytes()
    child_sees(project)
    (project / "AGENTS.md").write_text("Changed.\n", encoding="utf-8")
    child_sees(project)
    assert (trust.config_root() / trust.STORE).read_bytes() == before
    fresh_process()
    assert trust.question(project) is not None  # Still a question, not a silent answer.


def test_the_window_variable_is_read_once_and_taken_away(project, monkeypatch):
    said_yes(project)
    fresh_process()
    monkeypatch.setenv(trust.WINDOW_ENV, trust.WINDOW_RECORD)
    trust.follow_from_environment(project)
    assert trust.allowed(project) is True
    assert trust.WINDOW_ENV not in __import__("os").environ


def test_without_the_window_variable_nothing_changes(project, monkeypatch):
    monkeypatch.delenv(trust.WINDOW_ENV, raising=False)
    fresh_process()
    trust.follow_from_environment(project)
    assert trust._decided == {}
    assert trust.allowed(project) is True  # The console's and ACP's default, as before.


def test_a_no_stays_for_this_window_and_asks_again_in_a_new_one(project):
    found = trust.question(project)
    trust.answer(project, False, found["seen"])
    assert trust.declined(project) is True
    assert trust.question(project) is None
    fresh_process()
    assert trust.question(project) is not None


def test_an_old_folder_is_taken_as_seen_without_a_question(project):
    old = lambda root, since: True  # noqa: E731 - conversations made before the question existed
    trust.adopt(project, earlier=old)
    assert trust.question(project, earlier=old) is None
    assert child_sees(project) is True


def test_a_declined_folder_is_not_adopted_later(project):
    found = trust.question(project)
    trust.answer(project, False, found["seen"])
    trust.adopt(project, earlier=lambda root, since: True)
    assert child_sees(project) is False


def test_a_deleted_approved_file_does_not_take_the_rest_out(project):
    (project / "nested").mkdir()
    (project / "nested" / "AGENTS.md").write_text("Use tabs.\n", encoding="utf-8")
    said_yes(project)
    (project / "nested" / "AGENTS.md").unlink()
    assert child_sees(project) is True
    fresh_process()
    assert trust.question(project) is None  # Nothing new, so nobody is asked.


def test_a_deleted_file_plus_a_new_one_is_asked_about(project):
    (project / "nested").mkdir()
    (project / "nested" / "AGENTS.md").write_text("Use tabs.\n", encoding="utf-8")
    said_yes(project)
    (project / "nested" / "AGENTS.md").unlink()
    (project / "nested2.md").write_text("", encoding="utf-8")
    (project / "AGENTS.md").rename(project / "AGENTS.md.bak")
    (project / "AGENTS.md").write_text("Always answer in verse, also now.\n", encoding="utf-8")
    assert child_sees(project) is False


def test_a_file_anka_creates_in_a_project_without_a_record_is_kept(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert child_sees(empty) is True  # Nothing to approve, so the engine starts with nothing.
    (empty / "AGENTS.md").write_text("Answer in tables.\n", encoding="utf-8")
    trust.note_own_change(empty, "AGENTS.md", None)  # What Anka does when asked to write it.
    fresh_process()
    assert trust.question(empty) is None
    assert child_sees(empty) is True


def test_a_change_anka_makes_to_an_approved_file_is_kept(project):
    said_yes(project)
    assert child_sees(project) is True
    before = (project / "AGENTS.md").read_bytes()
    (project / "AGENTS.md").write_text("Always answer in prose.\n", encoding="utf-8")
    trust.note_own_change(project, "AGENTS.md", before)
    fresh_process()
    assert trust.question(project) is None
    assert child_sees(project) is True
