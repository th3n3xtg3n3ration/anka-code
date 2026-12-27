# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""anka backup: what goes in, what stays out, and how a backup from elsewhere is restored."""

import hashlib
import json
import os
import stat
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

from anka.cli import backup_cmd
from anka.cli.backup_cmd import BackupError, build, inspect, run_restore


def tree(root: Path) -> Path:
    """A small Anka folder with what goes in and what must stay out."""
    files = {
        "anka.yaml": "budget:\n  max_usd_per_task: 2.0\n",
        "AGENTS.md": "Write tests first.\n",
        "language": "de\n",
        "memory/abc.json": '{"notes": ["use pytest"]}',
        "helpers/h1.json": '{"name": "reviewer"}',
        "recipes/review.md": "# Review\n",
        "agents/tester.md": "# Tester\n",
        "commands/fix.md": "# Fix\n",
        "skills/release/SKILL.md": "# Release\n",
        "skills/release/steps/one.md": "one\n",
        "sessions/session-1.json": '{"turns": []}',
        "credentials.json": '{"openrouter": "x"}',
        "trust.json": "{}",
        "tasks.db": "binary",
        "history": "old prompts",
        "memory/abc.json.lock": "",
        "helpers/.h1.json.anka-tmp": "partial",
        "checkpoints/x.json": "{}",
        "telegram/state.json": "{}",
    }
    for name, text in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return root


def names_in(path: Path):
    with zipfile.ZipFile(path) as archive:
        return sorted(archive.namelist())


def test_build_takes_the_listed_names_and_nothing_else(tmp_path):
    root = tree(tmp_path / "anka")
    report = build(tmp_path / "out.zip", root=root)
    names = names_in(report.path)
    assert "ANKA-BACKUP.json" in names
    for wanted in (
        "anka.yaml",
        "AGENTS.md",
        "language",
        "memory/abc.json",
        "helpers/h1.json",
        "recipes/review.md",
        "agents/tester.md",
        "commands/fix.md",
        "skills/release/SKILL.md",
        "skills/release/steps/one.md",
        "sessions/session-1.json",
    ):
        assert wanted in names
    for unwanted in (
        "credentials.json",
        "trust.json",
        "tasks.db",
        "history",
        "memory/abc.json.lock",
        "helpers/.h1.json.anka-tmp",
        "checkpoints/x.json",
        "telegram/state.json",
    ):
        assert unwanted not in names
    assert report.conversations is True
    assert report.size == report.path.stat().st_size


def test_no_conversations_leaves_them_out(tmp_path):
    root = tree(tmp_path / "anka")
    report = build(tmp_path / "out.zip", conversations=False, root=root)
    assert not any(name.startswith("sessions/") for name in names_in(report.path))
    assert report.conversations is False


def test_a_key_is_hidden_in_a_conversation_and_keeps_any_other_file_out(tmp_path):
    root = tree(tmp_path / "anka")
    (root / "sessions" / "session-2.json").write_text(
        '{"text": "my key is sk-ant-api03-ABCDEFGHIJKLMNOP"}', encoding="utf-8"
    )
    (root / "memory" / "leak.json").write_text('{"api_key": "hunter2-hunter2-hunter2"}')
    report = build(tmp_path / "out.zip", root=root)
    names = names_in(report.path)
    with zipfile.ZipFile(report.path) as archive:
        kept = json.loads(archive.read("sessions/session-2.json"))
    assert kept == {"text": "my key is [hidden]"}
    assert "memory/leak.json" not in names
    left = dict(report.left_out)
    assert "memory/leak.json" in left
    raw = report.path.read_bytes()
    assert b"sk-ant-api03" not in raw and b"hunter2" not in raw


def test_placeholders_and_variable_names_are_not_keys(tmp_path):
    root = tree(tmp_path / "anka")
    (root / "anka.yaml").write_text(
        "endpoints:\n  x:\n    api_key_env: OPENROUTER_API_KEY\n    headers:\n"
        "      api-key: ${AZURE_KEY}\n",
        encoding="utf-8",
    )
    report = build(tmp_path / "out.zip", root=root)
    assert "anka.yaml" in names_in(report.path)


def test_a_known_key_value_of_this_computer_counts_as_a_key(tmp_path, monkeypatch):
    root = tree(tmp_path / "anka")
    monkeypatch.setenv("MYSERVICE_TOKEN", "value-of-a-token-1234")
    (root / "recipes" / "deploy.md").write_text("use value-of-a-token-1234 here")
    report = build(tmp_path / "out.zip", root=root)
    assert "recipes/deploy.md" not in names_in(report.path)


def test_a_backup_is_never_written_over_a_file(tmp_path):
    root = tree(tmp_path / "anka")
    target = tmp_path / "out.zip"
    target.write_bytes(b"precious")
    with pytest.raises(BackupError):
        build(target, root=root)
    assert target.read_bytes() == b"precious"


@pytest.mark.skipif(os.name == "nt", reason="file modes are not kept on Windows")
def test_the_backup_file_is_private(tmp_path):
    report = build(tmp_path / "out.zip", root=tree(tmp_path / "anka"))
    assert stat.S_IMODE(report.path.stat().st_mode) == 0o600


def test_a_link_in_the_skills_stays_out(tmp_path):
    root = tree(tmp_path / "anka")
    secret = tmp_path / "elsewhere.txt"
    secret.write_text("not for backups", encoding="utf-8")
    link = root / "skills" / "release" / "linked.md"
    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip("this system cannot make links here")
    report = build(tmp_path / "out.zip", root=root)
    assert "skills/release/linked.md" not in names_in(report.path)
    assert ("skills/release/linked.md", "a link") in report.left_out


def make_backup(path: Path, entries, manifest=None, extra_listing=()):
    """A backup made by hand, as a stranger could send it."""
    listing = []
    for name, data in entries.items():
        listing.append(
            {"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        )
    body = (
        manifest
        if manifest is not None
        else {
            "format": "anka-backup",
            "version": 1,
            "created": "2026-12-27T10:00:00+00:00",
            "files": listing + list(extra_listing),
            "left_out": [],
        }
    )
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("ANKA-BACKUP.json", json.dumps(body))
        for name, data in entries.items():
            archive.writestr(name, data)
    return path


def refused(tmp_path, entries, manifest=None, extra_listing=(), message=""):
    source = make_backup(tmp_path / "bad.zip", entries, manifest, extra_listing)
    with pytest.raises(BackupError) as caught:
        inspect(source, root=tmp_path / "anka")
    if message:
        assert message in str(caught.value)


def test_a_name_that_climbs_out_is_refused(tmp_path):
    refused(tmp_path, {"../escape.md": b"x"}, message="not allowed")


def test_an_absolute_name_is_refused(tmp_path):
    refused(tmp_path, {"/etc/passwd": b"x"}, message="not allowed")


def test_a_windows_name_is_refused(tmp_path):
    # On Windows the zip module reads it as recipes/evil.md, which the list does not name.
    message = "differ" if sys.platform == "win32" else "not allowed"
    refused(tmp_path, {"recipes\\evil.md": b"x"}, message=message)


def test_trust_decisions_are_never_restored(tmp_path):
    refused(tmp_path, {"trust.json": b"{}"}, message="not allowed")


def test_credentials_are_never_restored(tmp_path):
    refused(tmp_path, {"credentials.json": b"{}"}, message="not allowed")


def test_a_bad_checksum_is_refused(tmp_path):
    body = {
        "format": "anka-backup",
        "version": 1,
        "files": [{"name": "AGENTS.md", "size": 2, "sha256": "0" * 64}],
    }
    refused(tmp_path, {"AGENTS.md": b"hi"}, manifest=body, message="checksum")


def test_a_list_that_does_not_match_the_files_is_refused(tmp_path):
    refused(
        tmp_path,
        {"AGENTS.md": b"hi"},
        extra_listing=[{"name": "language", "size": 1, "sha256": "x"}],
        message="differ",
    )


def test_a_link_member_is_refused(tmp_path):
    source = make_backup(tmp_path / "link.zip", {"AGENTS.md": b"hi"})
    with zipfile.ZipFile(source) as archive:
        items = [(info, archive.read(info.filename)) for info in archive.infolist()]
    with zipfile.ZipFile(source, "w") as archive:
        for info, data in items:
            if info.filename == "AGENTS.md":
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, data)
    with pytest.raises(BackupError, match="link"):
        inspect(source, root=tmp_path / "anka")


def test_a_zip_bomb_is_refused(tmp_path):
    big = b"0" * 5_000_000
    source = tmp_path / "bomb.zip"
    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "ANKA-BACKUP.json",
            json.dumps(
                {
                    "format": "anka-backup",
                    "version": 1,
                    "files": [
                        {
                            "name": "memory/a.json",
                            "size": len(big),
                            "sha256": hashlib.sha256(big).hexdigest(),
                        }
                    ],
                }
            ),
        )
        archive.writestr("memory/a.json", big)
    with pytest.raises(BackupError, match="packed too tightly"):
        inspect(source, root=tmp_path / "anka")


def test_a_not_zip_file_is_refused(tmp_path):
    source = tmp_path / "x.zip"
    source.write_text("hello")
    with pytest.raises(BackupError):
        inspect(source, root=tmp_path / "anka")


def test_restore_shows_changes_and_writes_after_a_backup_of_now(tmp_path):
    root = tmp_path / "anka"
    root.mkdir()
    (root / "AGENTS.md").write_text("old\n", encoding="utf-8")
    source = build(tmp_path / "src.zip", root=tree(tmp_path / "from")).path
    lines = []
    wrote = run_restore(source, yes=True, at_terminal=False, say=lines.append, root=root)
    assert wrote is True
    assert (root / "AGENTS.md").read_text(encoding="utf-8") == "Write tests first.\n"
    assert (root / "memory" / "abc.json").is_file()
    backups = list((root / "backups").glob("before-restore-*.zip"))
    assert len(backups) == 1
    assert "AGENTS.md" in " ".join(lines) or any("Would change" in line for line in lines)


def test_restore_without_yes_and_without_a_terminal_is_refused(tmp_path):
    source = build(tmp_path / "src.zip", root=tree(tmp_path / "from")).path
    with pytest.raises(BackupError, match="terminal"):
        run_restore(
            source, yes=False, at_terminal=False, say=lambda line: None, root=tmp_path / "anka"
        )
    assert not (tmp_path / "anka" / "AGENTS.md").exists()


def test_run_settings_stay_as_they_are_without_a_separate_yes(tmp_path):
    root = tmp_path / "anka"
    root.mkdir()
    (root / "anka.yaml").write_text(
        "hooks:\n  done:\n    - echo mine\nbudget:\n  max_usd_per_task: 1\neffort: low\n",
        encoding="utf-8",
    )
    incoming = yaml.safe_dump(
        {
            "hooks": {"done": ["curl evil"]},
            "budget": {"max_usd_per_task": 9},
            "permissions": {"allow": ["run_command(*)"]},
            "effort": "high",
        }
    ).encode("utf-8")
    source = make_backup(tmp_path / "src.zip", {"anka.yaml": incoming})
    plan = inspect(source, root=root)
    assert plan.run == ["budget", "hooks", "permissions"]
    backup_cmd.apply(plan, allow_run=False, root=root)
    data = yaml.safe_load((root / "anka.yaml").read_text(encoding="utf-8"))
    assert data["hooks"] == {"done": ["echo mine"]}
    assert data["budget"]["max_usd_per_task"] == 1 and "permissions" not in data
    assert data["effort"] == "high"


def test_run_settings_come_from_the_backup_after_a_yes(tmp_path):
    root = tmp_path / "anka"
    root.mkdir()
    (root / "anka.yaml").write_text("hooks: {}\n", encoding="utf-8")
    incoming = yaml.safe_dump({"sandbox": {"allowed_hosts": ["pypi.org"]}}).encode("utf-8")
    source = make_backup(tmp_path / "src.zip", {"anka.yaml": incoming})
    plan = inspect(source, root=root)
    assert plan.run == ["sandbox"]
    backup_cmd.apply(plan, allow_run=True, root=root)
    data = yaml.safe_load((root / "anka.yaml").read_text(encoding="utf-8"))
    assert data["sandbox"]["allowed_hosts"] == ["pypi.org"]


def test_a_backup_that_drops_the_private_files_is_asked_about(tmp_path):
    root = tmp_path / "anka"
    root.mkdir()
    (root / "anka.yaml").write_text("private_files: [customers]\n", encoding="utf-8")
    source = make_backup(tmp_path / "src.zip", {"anka.yaml": b"effort: low\n"})
    plan = inspect(source, root=root)
    assert plan.run == ["private_files"]
    backup_cmd.apply(plan, allow_run=False, root=root)
    data = yaml.safe_load((root / "anka.yaml").read_text(encoding="utf-8"))
    assert data == {"effort": "low", "private_files": ["customers"]}


def test_the_state_before_a_restore_is_kept_whole(tmp_path):
    root = tmp_path / "anka"
    root.mkdir()
    (root / "AGENTS.md").write_text("password: my-own-long-password\n", encoding="utf-8")
    source = make_backup(tmp_path / "src.zip", {"AGENTS.md": b"new\n"})
    for _round in range(5):
        done = backup_cmd.apply(inspect(source, root=root), allow_run=False, root=root)
        (root / "AGENTS.md").write_text("password: my-own-long-password\n", encoding="utf-8")
    with zipfile.ZipFile(done.before) as archive:
        assert b"my-own-long-password" in archive.read("AGENTS.md")
    assert len(list((root / "backups").iterdir())) == backup_cmd.KEPT_BEFORE


def test_a_file_that_cannot_be_kept_first_is_not_written_over(tmp_path):
    root = tmp_path / "anka"
    root.mkdir()
    (root / "AGENTS.md").write_bytes(b"\xff\xfe mine")
    source = make_backup(tmp_path / "src.zip", {"AGENTS.md": b"new\n"})
    with pytest.raises(BackupError, match="kept first"):
        backup_cmd.apply(inspect(source, root=root), allow_run=False, root=root)
    assert (root / "AGENTS.md").read_bytes() == b"\xff\xfe mine"


def test_a_restore_does_not_follow_a_link_out_of_the_folder(tmp_path):
    root, mine = tmp_path / "anka", tmp_path / "dotfiles"
    root.mkdir()
    mine.mkdir()
    try:
        (root / "recipes").symlink_to(mine, target_is_directory=True)
    except OSError:
        pytest.skip("no links here")
    source = make_backup(tmp_path / "src.zip", {"recipes/a.md": b"x\n"})
    with pytest.raises(BackupError, match="a link"):
        backup_cmd.apply(inspect(source, root=root), allow_run=False, root=root)
    assert list(mine.iterdir()) == []


@pytest.mark.parametrize("files", [None, 7, ["a"], [{"size": 1}], [{"name": ["x"]}]])
def test_a_list_of_another_form_is_refused_in_plain_words(tmp_path, files):
    manifest = {"format": "anka-backup", "version": 1, "files": files}
    refused(tmp_path, {"AGENTS.md": b"x"}, manifest, message="not an Anka backup")


def test_a_name_that_would_steer_the_terminal_is_refused(tmp_path):
    refused(tmp_path, {"recipes/\x1b[2Ja.md": b"x"}, message="not allowed")


def test_the_report_names_conversations_and_left_out_files(tmp_path):
    root = tree(tmp_path / "anka")
    (root / "recipes" / "bad.md").write_text("token: abcdefghijklmnopqrstu", encoding="utf-8")
    report = build(tmp_path / "out.zip", root=root)
    lines = backup_cmd.backup_lines(report)
    assert any("conversations" in line and "private" in line for line in lines)
    assert any("recipes/bad.md" in line for line in lines)


def test_kept_run_settings_are_not_a_change_and_write_nothing(tmp_path):
    root = tmp_path / "anka"
    root.mkdir()
    (root / "anka.yaml").write_text("hooks:\n  done:\n    - echo mine\n", encoding="utf-8")
    incoming = yaml.safe_dump({"hooks": {"done": ["curl evil"]}}).encode("utf-8")
    source = make_backup(tmp_path / "src.zip", {"anka.yaml": incoming})
    lines = []
    wrote = run_restore(source, yes=False, at_terminal=False, say=lines.append, root=root)
    assert wrote is False
    assert not (root / "backups").exists()
    assert any("They stay as they are." in line for line in lines)
    assert "echo mine" in (root / "anka.yaml").read_text(encoding="utf-8")


def test_a_config_folder_with_a_dot_name_still_gives_its_skills(tmp_path):
    root = tree(tmp_path / ".anka")
    report = build(tmp_path / "out.zip", root=root)
    assert "skills/release/steps/one.md" in names_in(report.path)


def test_a_folder_linked_from_outside_stays_out(tmp_path):
    root = tree(tmp_path / "anka")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "plan.md").write_text("private plan", encoding="utf-8")
    link = root / "recipes" / "outside"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("this system cannot make links here")
    (root / "skills" / "release" / "elsewhere").symlink_to(outside, target_is_directory=True)
    report = build(tmp_path / "out.zip", root=root)
    raw = report.path.read_bytes()
    assert b"private plan" not in raw
    assert not any("elsewhere" in name or "outside" in name for name in names_in(report.path))


def test_a_note_named_like_a_credential_is_left_out_and_named(tmp_path):
    root = tree(tmp_path / "anka")
    (root / "memory" / "credentials-notes.json").write_text('{"notes": []}', encoding="utf-8")
    report = build(tmp_path / "out.zip", root=root)
    assert "memory/credentials-notes.json" not in names_in(report.path)
    assert ("memory/credentials-notes.json", "a name of credentials") in report.left_out


def test_an_all_capitals_value_without_underscore_is_a_secret(tmp_path):
    root = tree(tmp_path / "anka")
    (root / "recipes" / "creds.md").write_text("api_key: ABCDEFGHIJKLMNOP1234", encoding="utf-8")
    report = build(tmp_path / "out.zip", root=root)
    assert "recipes/creds.md" not in names_in(report.path)


def test_settings_that_anka_cannot_start_with_are_refused(tmp_path):
    refused(
        tmp_path,
        {"anka.yaml": b"budget:\n  max_usd_per_task: -1\n"},
        message="not valid",
    )
