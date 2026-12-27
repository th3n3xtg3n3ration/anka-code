# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Adding one skill from a folder: shown first, copied whole after a yes, never half made."""

import os
from pathlib import Path

import pytest

from anka.agent import skill_install
from anka.agent.skill_install import InstallError, install, prepare
from anka.agent.skills import find_skills
from tests.unit.test_console import console_shell  # noqa: F401

SKILL = (
    "---\nname: release-notes\ndescription: Write the release notes from the commits\n---\nSteps.\n"
)


def make(folder: Path, text: str = SKILL) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    return folder


@pytest.fixture
def places(tmp_path):
    return tmp_path / "source", tmp_path / "config" / "skills"


def test_a_skill_folder_is_read_whole(places):
    source, skills = places
    make(source / "release")
    (source / "release" / "scripts").mkdir()
    (source / "release" / "scripts" / "run.sh").write_text("echo ok\n", encoding="utf-8")
    proposal = prepare(source / "release", skills, existing=[])
    assert proposal.name == "release-notes"
    assert set(proposal.files) == {"SKILL.md", "scripts/run.sh"}
    assert proposal.target == skills / "release-notes"


def test_the_copy_is_made_in_its_place(places):
    source, skills = places
    proposal = prepare(make(source / "release"), skills, existing=[])
    target = install(proposal)
    assert (target / "SKILL.md").read_text(encoding="utf-8").startswith("---")
    assert [p.name for p in skills.iterdir()] == ["release-notes"]


def test_a_skill_with_the_same_name_is_not_replaced(places):
    source, skills = places
    # The name is already there: refused before anything is copied.
    with pytest.raises(InstallError, match="there already"):
        prepare(make(source / "again"), skills, existing=["release-notes"])


def test_a_second_install_of_the_same_folder_is_refused(places):
    source, skills = places
    proposal = prepare(make(source / "release"), skills, existing=[])
    install(proposal)
    with pytest.raises(InstallError, match="there already"):
        install(proposal)


@pytest.mark.parametrize(
    "text",
    [
        "no front matter at all\n",
        "---\nname: release-notes\n---\nno description\n",
        "---\nname: Release Notes With Spaces\ndescription: x\n---\n",
        "---\nname: ../escape\ndescription: x\n---\n",
    ],
)
def test_a_skill_without_a_usable_name_or_text_is_refused(places, text):
    source, skills = places
    with pytest.raises(InstallError):
        prepare(make(source / "bad", text), skills, existing=[])


def test_a_link_inside_the_skill_is_refused(places, tmp_path):
    source, skills = places
    folder = make(source / "linked")
    os.symlink(tmp_path, folder / "outside")
    with pytest.raises(InstallError, match="links"):
        prepare(folder, skills, existing=[])


def test_a_link_to_skill_md_is_not_a_skill(places, tmp_path):
    source, skills = places
    real = tmp_path / "real.md"
    real.write_text(SKILL, encoding="utf-8")
    folder = source / "linked-file"
    folder.mkdir(parents=True)
    os.symlink(real, folder / "SKILL.md")
    with pytest.raises(InstallError):
        prepare(folder, skills, existing=[])


def test_a_key_shaped_file_is_refused(places):
    source, skills = places
    folder = make(source / "keyed")
    (folder / "deploy.pem").write_text("-----BEGIN KEY-----\n", encoding="utf-8")
    with pytest.raises(InstallError, match="key"):
        prepare(folder, skills, existing=[])


def test_too_many_or_too_large_is_refused(places, monkeypatch):
    source, skills = places
    folder = make(source / "big")
    monkeypatch.setattr(skill_install, "MAX_TOTAL_BYTES", 10)
    with pytest.raises(InstallError, match="in all"):
        prepare(folder, skills, existing=[])


def test_a_stop_in_the_middle_leaves_nothing_half_made(places, monkeypatch):
    source, skills = places
    proposal = prepare(make(source / "release"), skills, existing=[])

    def broken(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(skill_install.os, "replace", broken)
    with pytest.raises(OSError):
        install(proposal)
    assert not (skills / "release-notes").exists()
    assert not any(p.name.startswith(".") for p in skills.iterdir())


def test_a_folder_that_is_not_a_skill_is_refused(places, tmp_path):
    source, skills = places
    with pytest.raises(InstallError, match="SKILL.md"):
        prepare(tmp_path / "missing", skills, existing=[])


def test_the_skill_command_shows_then_adds_after_a_yes(console_shell, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    folder = make(tmp_path / "release")
    answers = []

    async def no(question):
        answers.append(question)
        return False

    monkeypatch.setattr(console_shell, "_yes", no)
    console_shell.run(f"/skill add {folder}")
    assert "release-notes" in answers[0]
    assert "release-notes" not in find_skills(console_shell.root_path)

    async def yes(question):
        return True

    monkeypatch.setattr(console_shell, "_yes", yes)
    assert "Added the skill" in console_shell.run(f"/skill add {folder}")
    assert "release-notes" in find_skills(console_shell.root_path)


def test_the_skill_command_refuses_a_relative_or_missing_folder(
    console_shell,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    with pytest.raises(RuntimeError, match="SKILL.md"):
        console_shell.run("/skill add nowhere")


def test_a_skill_added_with_project_is_kept_in_the_project_folder(
    console_shell,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    folder = make(tmp_path / "release")

    async def yes(question):
        return True

    monkeypatch.setattr(console_shell, "_yes", yes)
    console_shell.run(f"/skill add {folder} --project")
    root = console_shell.root_path
    assert (root / ".anka" / "skills" / "release-notes" / "SKILL.md").is_file()
    assert not (tmp_path / "config" / "skills" / "release-notes").exists()
    # Shared with the team through Git, and it counts for this project at once.
    assert "release-notes" in find_skills(root)


def test_a_skill_added_with_project_is_refused_when_it_is_not_a_skill(
    console_shell,  # noqa: F811
    monkeypatch,
    tmp_path,
):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    with pytest.raises(RuntimeError, match="SKILL.md"):
        console_shell.run("/skill add nowhere --project")
    assert not (console_shell.root_path / ".anka" / "skills").exists()
