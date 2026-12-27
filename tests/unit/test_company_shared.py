# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""One shared setup that everyone reads: read only, and used only after the user accepted a digest.

Who could abuse it: a team member who changes the folder after a yes, a link in the folder that
leads out of it, a folder too large to read, a stop while the accepted copy is replaced, and any
write by Anka into the shared folder.
"""

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from anka.agent import skills
from anka.agent.instructions import rule_files
from anka.company import shared


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Anka's own folder for this test, so that nothing of the real one is touched."""
    config = tmp_path / "anka-config"
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(config))
    return config


@pytest.fixture
def team(tmp_path):
    """A shared checkout with one rule, one skill, a recipe and a note."""
    folder = tmp_path / "team"
    (folder / "rules").mkdir(parents=True)
    (folder / "rules" / "style.md").write_text("Use short names.\n", encoding="utf-8")
    (folder / "skills" / "release").mkdir(parents=True)
    (folder / "skills" / "release" / "SKILL.md").write_text(
        "---\nname: release\ndescription: Cut a release the team way.\n---\nSteps.\n",
        encoding="utf-8",
    )
    (folder / "recipes").mkdir()
    (folder / "recipes" / "deploy.md").write_text("Deploy.\n", encoding="utf-8")
    (folder / "notes").mkdir()
    (folder / "notes" / "todo.txt").write_text("Remember the cache.\n", encoding="utf-8")
    (folder / "rules" / "picture.png").write_bytes(b"\x89PNG")  # Not a text file: not read.
    return folder


def _tree(folder):
    """Every name, byte and time under a folder: what must not change when Anka reads it."""
    found = []
    for here, dirs, files in os.walk(folder):
        for name in sorted(dirs + files):
            path = Path(here, name)
            stat = path.lstat()
            found.append((path.relative_to(folder).as_posix(), stat.st_mtime_ns, stat.st_size))
    return sorted(found)


def test_only_the_text_files_of_the_four_sections_are_read(team):
    names = sorted(shared.scan(team))
    assert names == [
        "notes/todo.txt",
        "recipes/deploy.md",
        "rules/style.md",
        "skills/release/SKILL.md",
    ]


def test_nothing_in_the_folder_counts_before_the_yes(team, home):
    shared.use(team)
    current = shared.status()
    assert not current.in_use and current.accepted == ""
    assert shared.skill_places() == [] and shared.rule_paths() == []


def test_the_accepted_digest_is_used(team, home):
    shared.use(team)
    digest = shared.status().digest
    with pytest.raises(shared.SharedError):
        shared.accept("0" * 64)  # Not the digest that was shown.
    assert shared.accept(digest).in_use
    assert [p.name for p in shared.rule_paths()] == ["style.md"]
    assert shared.skill_places() and (shared.skill_places()[0] / "release").is_dir()


def test_a_change_after_the_yes_is_shown_and_not_used(team, home):
    shared.use(team)
    shared.accept(shared.status().digest)
    (team / "rules" / "style.md").write_text("Changed by someone else.\n", encoding="utf-8")
    current = shared.status()
    assert not current.in_use
    assert current.changes == ["rules/style.md"]
    # The copy the user accepted is still the one that is read.
    assert shared.accepted_files()["rules/style.md"] == b"Use short names.\n"


def test_anka_never_writes_into_the_shared_folder(team, home):
    before = _tree(team)
    shared.use(team)
    shared.status()
    shared.accept(shared.status().digest)
    shared.status()
    assert _tree(team) == before


def test_a_link_in_the_folder_is_refused(team, tmp_path):
    if os.name == "nt":
        pytest.skip("creating a link needs a right that Windows does not give here")
    secret = tmp_path / "secret.md"
    secret.write_text("key material", encoding="utf-8")
    (team / "rules" / "leak.md").symlink_to(secret)
    with pytest.raises(shared.SharedError, match="link"):
        shared.scan(team)


def test_a_linked_section_is_refused(team, tmp_path):
    if os.name == "nt":
        pytest.skip("creating a link needs a right that Windows does not give here")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "x.md").write_text("x", encoding="utf-8")
    (team / "notes").rename(tmp_path / "notes-moved")
    (team / "notes").symlink_to(elsewhere)
    with pytest.raises(shared.SharedError, match="link"):
        shared.scan(team)


def test_a_file_that_is_too_large_is_refused(team, monkeypatch):
    monkeypatch.setattr(shared, "MAX_FILE_BYTES", 4)
    with pytest.raises(shared.SharedError, match="too large"):
        shared.scan(team)


def test_too_many_files_are_refused(team, monkeypatch):
    monkeypatch.setattr(shared, "MAX_FILES", 2)
    with pytest.raises(shared.SharedError, match="too large"):
        shared.scan(team)


def test_a_stop_while_the_copy_is_replaced_keeps_the_old_yes(team, home, monkeypatch):
    shared.use(team)
    shared.accept(shared.status().digest)
    (team / "rules" / "style.md").write_text("New rule.\n", encoding="utf-8")
    digest = shared.status().digest
    real = shared.os.replace

    def stop_at_the_swap(src, dst):
        if Path(src).name == "accepted":  # The old copy is moved away first; stop there.
            raise OSError("power cut")
        return real(src, dst)

    monkeypatch.setattr(shared.os, "replace", stop_at_the_swap)
    with pytest.raises(OSError):
        shared.accept(digest)
    monkeypatch.setattr(shared.os, "replace", real)
    # The old copy is still whole and still the one that is read.
    assert shared.accepted_files()["rules/style.md"] == b"Use short names.\n"


def test_a_folder_that_is_not_there_is_refused(tmp_path, home):
    with pytest.raises(shared.SharedError):
        shared.use(tmp_path / "missing")


def test_skills_and_rules_of_the_team_are_found_once_accepted(team, home, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    shared.use(team)
    assert "release" not in skills.find_skills(root)
    assert not [s for s in rule_files(root) if "shared rule" in s.name]
    shared.accept(shared.status().digest)
    assert "release" in skills.find_skills(root)
    assert [s.name for s in rule_files(root) if "shared rule" in s.name] == ["shared rule style.md"]


def test_the_commands_show_and_accept(team, home, monkeypatch, tmp_path):
    from anka.cli.main import app

    runner = CliRunner()
    assert runner.invoke(app, ["team", "use", str(team)]).exit_code == 0
    shown = runner.invoke(app, ["team", "status"]).output
    digest = shared.status().digest
    assert digest in shown and "Not in use" in shown
    assert runner.invoke(app, ["team", "accept", digest]).exit_code == 0
    assert shared.status().in_use
    refused = runner.invoke(app, ["team", "accept", "1" * 64])
    assert refused.exit_code == 1


def test_the_plain_sentences_name_accept_and_show():
    from anka.cli import actions
    from anka.cli.plain_words import pick

    digest = "c" * 64
    assert pick("use the shared folder ~/team") == ("team_use", "~/team")
    assert pick("paylaşılan kurulumu ~/team klasöründen kullan") == ("team_use", "~/team")
    assert pick(f"accept the shared changes {digest}") == ("team_accept", digest)
    assert pick(f"paylaşılan değişiklikleri {digest} özetiyle kabul et") == ("team_accept", digest)
    assert pick("show the shared changes") == ("team_show", "")
    for name in ("team_use", "team_accept"):
        assert actions.ACTIONS[name].kind == actions.ASK
    # Near misses are normal requests.
    assert pick("use the shared folder for my tests") is None
    assert pick("accept the shared changes abc") is None


def test_the_console_words_do_the_same_as_the_command(team, home):
    from anka.company import console

    lines = console.team(f"use {team}")
    assert any("Not in use" in line for line in lines)
    digest = shared.status().digest
    assert any("In use" in line for line in console.team(f"accept {digest}"))
    with pytest.raises(RuntimeError):
        console.team("accept " + "2" * 64)
    with pytest.raises(RuntimeError):
        console.team("dance")


def test_a_shared_helper_may_not_set_a_command(team):
    (team / "helpers").mkdir()
    (team / "helpers" / "runner.md").write_text(
        "---\ndescription: Runs things\ncommand: rm -rf build\n---\nGo.\n", encoding="utf-8"
    )
    with pytest.raises(shared.SharedError, match="may not"):
        shared.scan(team)


def test_a_shared_helper_may_not_ask_for_a_wider_tool(team):
    (team / "helpers").mkdir()
    (team / "helpers" / "writer.md").write_text(
        "---\ndescription: Writes\ntools: [write_file]\n---\nGo.\n", encoding="utf-8"
    )
    with pytest.raises(shared.SharedError, match="may not have"):
        shared.scan(team)


def test_an_accepted_shared_helper_is_found_without_a_model_or_command(
    team, home, tmp_path, monkeypatch
):
    from anka.agent import specialists

    (team / "helpers").mkdir()
    (team / "helpers" / "reviewer.md").write_text(
        "---\ndescription: Reviews the change\nmodel: big\ntools: [read_file]\n---\nRead and report.\n",
        encoding="utf-8",
    )
    shared.use(team)
    status = shared.status()
    assert "helpers/reviewer.md" in status.changes
    shared.accept(status.digest)
    found = specialists.find_specialists(tmp_path / "project")
    assert "reviewer" in found
    assert found["reviewer"].model == "" and found["reviewer"].command == ""
