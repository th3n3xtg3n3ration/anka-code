# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka sync FOLDER`: notes and skills meet in a folder; keys, settings and chats never go."""

import os
import sys

import pytest

from anka.cli import sync

FAKE = "sk-ant-api03-EXAMPLEKEYVALUE0123456789"


@pytest.fixture
def home(tmp_path, monkeypatch):
    base = tmp_path / "home"
    base.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(base))
    (base / "memory").mkdir()
    (base / "memory" / "notes.json").write_text('{"note": "likes tabs"}', encoding="utf-8")
    return base


@pytest.fixture
def folder(tmp_path):
    made = tmp_path / "drive"
    made.mkdir()
    return made


def _read(path):
    return path.read_text(encoding="utf-8")


def test_the_plan_is_shown_and_nothing_moves_without_yes(home, folder):
    lines, applied = sync.run(str(folder), yes=False, accept_unknown=True)
    assert applied is False
    assert any("memory/notes.json" in line for line in lines)
    assert "--yes" in lines[-1]
    assert not (folder / "memory" / "notes.json").exists()


def test_with_yes_notes_go_and_the_next_run_has_nothing_to_do(home, folder):
    sync.run(str(folder), yes=True, accept_unknown=True)
    assert _read(folder / "memory" / "notes.json") == '{"note": "likes tabs"}'
    lines, applied = sync.run(str(folder), yes=True, accept_unknown=True)
    assert applied is False
    assert "Nothing to sync" in lines[-1]


def test_a_skill_of_another_device_comes_back(home, folder):
    (folder / "skills" / "deploy").mkdir(parents=True)
    (folder / "skills" / "deploy" / "SKILL.md").write_text("# deploy\n", encoding="utf-8")
    sync.run(str(folder), yes=True, accept_unknown=True)
    assert _read(home / "skills" / "deploy" / "SKILL.md") == "# deploy\n"


def test_keys_settings_and_chats_never_go(home, folder):
    (home / "memory" / "keys.json").write_text(f'{{"token": "{FAKE}"}}', encoding="utf-8")
    (home / "anka.yaml").write_text("conversation_script: [python, x.py]\n", encoding="utf-8")
    (home / "sessions").mkdir()
    (home / "sessions" / "session-a.json").write_text("{}", encoding="utf-8")
    sync.run(str(folder), yes=True, accept_unknown=True)
    sent = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
    assert sent == {"memory/notes.json"}


def test_a_folder_file_with_a_key_is_not_taken_in(home, folder):
    (folder / "memory").mkdir()
    (folder / "memory" / "leak.json").write_text(f'{{"token": "{FAKE}"}}', encoding="utf-8")
    sync.run(str(folder), yes=True, accept_unknown=True)
    assert not (home / "memory" / "leak.json").exists()


def test_both_sides_changed_keeps_both_versions_on_both_sides(home, folder):
    sync.run(str(folder), yes=True, accept_unknown=True)
    (home / "memory" / "notes.json").write_text('{"note": "here"}', encoding="utf-8")
    (folder / "memory" / "notes.json").write_text('{"note": "there"}', encoding="utf-8")
    sync.run(str(folder), yes=True, accept_unknown=True)
    kept = sorted(p.name for p in (home / "memory").glob("notes.conflict-*.json"))
    assert len(kept) == 1
    for root in (home, folder):
        assert _read(root / "memory" / "notes.json") == '{"note": "here"}'
        assert _read(root / "memory" / kept[0]) == '{"note": "there"}'


def test_a_file_removed_on_one_side_comes_back(home, folder):
    sync.run(str(folder), yes=True, accept_unknown=True)
    (home / "memory" / "notes.json").unlink()
    sync.run(str(folder), yes=True, accept_unknown=True)
    assert _read(home / "memory" / "notes.json") == '{"note": "likes tabs"}'
    (folder / "memory" / "notes.json").unlink()
    sync.run(str(folder), yes=True, accept_unknown=True)
    assert _read(folder / "memory" / "notes.json") == '{"note": "likes tabs"}'


def test_an_interruption_loses_nothing_and_the_next_run_finishes(home, folder, monkeypatch):
    (home / "memory" / "b.json").write_text("{}", encoding="utf-8")
    real = sync.atomic_write
    calls = {"n": 0}

    def stop_second(target, data):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        real(target, data)

    monkeypatch.setattr(sync, "atomic_write", stop_second)
    with pytest.raises(KeyboardInterrupt):
        sync.run(str(folder), yes=True, accept_unknown=True)
    monkeypatch.setattr(sync, "atomic_write", real)
    sync.run(str(folder), yes=True, accept_unknown=True)
    assert _read(folder / "memory" / "notes.json") == '{"note": "likes tabs"}'
    assert _read(folder / "memory" / "b.json") == "{}"


def test_another_folder_is_a_first_sync_again(home, folder, tmp_path):
    sync.run(str(folder), yes=True, accept_unknown=True)
    other = tmp_path / "other"
    other.mkdir()
    lines, applied = sync.run(str(other), yes=False, accept_unknown=True)
    assert applied is False and "--yes" in lines[-1]


def test_a_folder_that_does_not_exist_is_refused(home, tmp_path):
    with pytest.raises(sync.SyncError):
        sync.run(str(tmp_path / "nope"), yes=True, accept_unknown=True)


@pytest.mark.skipif(
    sys.platform == "win32", reason="symbolic links need rights Windows may not give"
)
def test_a_link_in_the_folder_is_not_read(home, folder, tmp_path):
    secret = tmp_path / "elsewhere.json"
    secret.write_text('{"x": 1}', encoding="utf-8")
    (folder / "memory").mkdir()
    os.symlink(secret, folder / "memory" / "linked.json")
    sync.run(str(folder), yes=True, accept_unknown=True)
    assert not (home / "memory" / "linked.json").exists()


def test_conflict_names_keep_the_extension():
    assert sync.conflict_name("memory/a.json", "S") == "memory/a.conflict-S.json"
    assert sync.conflict_name("skills/x/README", "S") == "skills/x/README.conflict-S"


def _git_remote(folder, url):
    import subprocess

    subprocess.run(["git", "-C", str(folder), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(folder), "remote", "add", "origin", url], check=True)


def _stand_in_gh(tmp_path, monkeypatch, answer):
    """A gh that answers isPrivate as given; a stand-in only, nothing is asked on the network."""
    script = tmp_path / "gh"
    script.write_text(f"#!/bin/sh\necho {answer}\n", encoding="utf-8")
    script.chmod(0o755)
    real = sync.shutil.which
    monkeypatch.setattr(
        sync.shutil, "which", lambda name: str(script) if name == "gh" else real(name)
    )


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in gh is a shell script")
def test_a_public_github_repository_is_refused(home, folder, tmp_path, monkeypatch):
    _git_remote(folder, "https://github.com/someone/notes.git")
    _stand_in_gh(tmp_path, monkeypatch, "false")
    with pytest.raises(sync.SyncError, match="public"):
        sync.run(str(folder), yes=True)
    assert not (folder / "memory" / "notes.json").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in gh is a shell script")
def test_a_private_github_repository_syncs(home, folder, tmp_path, monkeypatch):
    _git_remote(folder, "git@github.com:someone/notes.git")
    _stand_in_gh(tmp_path, monkeypatch, "true")
    lines, applied = sync.run(str(folder), yes=True)
    assert applied and any("private" in line for line in lines)
    assert (folder / "memory" / "notes.json").exists()


def test_an_unknown_privacy_is_said_and_needs_an_acknowledgement(home, folder):
    lines, applied = sync.run(str(folder), yes=True)
    assert applied is False
    assert any("cannot be known" in line for line in lines)
    assert not (folder / "memory" / "notes.json").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in gh is a shell script")
def test_a_gh_that_cannot_tell_is_unknown_not_public(home, folder, tmp_path, monkeypatch):
    _git_remote(folder, "https://github.com/someone/notes")
    script = tmp_path / "gh"
    script.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    script.chmod(0o755)
    real = sync.shutil.which
    monkeypatch.setattr(
        sync.shutil, "which", lambda name: str(script) if name == "gh" else real(name)
    )
    status, reason = sync.privacy(folder)
    assert status == "unknown" and "could not tell" in reason


def test_a_remote_that_is_not_github_is_unknown(home, folder):
    _git_remote(folder, "https://example.com/someone/notes.git")
    assert sync.privacy(folder)[0] == "unknown"
