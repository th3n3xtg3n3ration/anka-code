# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What a yes covers: renames, deletions, modes, links, the base, the project, and the folder names.

Written before the code for each point: a yes covers exactly one change, on one base, in one
project; a rename or deletion in a guarded folder needs the yes; a mode change is a change; a link
is hashed by its target text and never followed; folder names match without case and accents; and
the person sees the guarded diff, with secrets hidden, before they sign.
"""

import os
import shutil
import subprocess
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from anka.company import approvals, rules
from anka.company.approvals import ApprovalError

PERSON = "ana@company.example"


def _need(name):
    if not shutil.which(name):
        pytest.skip(f"{name} is not on this computer")
    return shutil.which(name)


def _git(cwd, *args):
    return subprocess.run(
        [_need("git"), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        timeout=60,
    )


@pytest.fixture
def keys(tmp_path):
    tool = _need("ssh-keygen")
    folder = tmp_path / "keys"
    folder.mkdir()
    for name in ("ana", "stranger"):
        subprocess.run(
            [tool, "-t", "ed25519", "-N", "", "-q", "-f", str(folder / name)],
            check=True,
            capture_output=True,
            timeout=60,
        )
    public = (folder / "ana.pub").read_text(encoding="utf-8").strip()
    (folder / "allowed_signers").write_text(f"{PERSON} {public}\n", encoding="utf-8")
    return folder


@pytest.fixture
def system(tmp_path, keys, monkeypatch):
    folder = tmp_path / "system"
    folder.mkdir()
    (folder / "allowed_signers").write_bytes((keys / "allowed_signers").read_bytes())
    (folder / "computer.yaml").write_text(
        f"approve:\n  - folder: payments\n    people: [{PERSON}]\n", encoding="utf-8"
    )
    monkeypatch.setattr(rules, "machine_folder", lambda platform=None: folder)
    monkeypatch.setattr(rules, "folder_problem", lambda *a, **k: None)
    monkeypatch.setattr(rules, "file_problem", lambda *a, **k: None)
    rules._CACHE.clear()
    return folder


@pytest.fixture
def repo(tmp_path, system):
    """A git project with a base commit: payments/pay.py and other/notes.txt."""
    root = tmp_path / "project"
    (root / "payments").mkdir(parents=True)
    (root / "other").mkdir()
    (root / "payments" / "pay.py").write_text("PRICE = 1\n", encoding="utf-8")
    (root / "other" / "notes.txt").write_text("hello\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    return root


def _sign(keys, digest):
    data = keys / "digest.txt"
    data.write_bytes(digest.encode("ascii"))
    subprocess.run(
        [
            _need("ssh-keygen"),
            "-Y",
            "sign",
            "-f",
            str(keys / "ana"),
            "-n",
            "anka-company",
            str(data),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return Path(str(data) + ".sig")


def _store(root, digest, sig):
    store = root / approvals.STORE
    store.mkdir(parents=True, exist_ok=True)
    shutil.copy(sig, store / f"{digest}-x.sig")


# --- 5: renames, deletions, modes -----------------------------------------------------------


def test_a_renamed_file_in_a_guarded_folder_needs_the_yes(repo):
    _git(repo, "mv", "payments/pay.py", "payments/pay2.py")
    with pytest.raises(ApprovalError, match="need a yes"):
        approvals.require(repo, [])  # The change is found from git, not from the list given.


def test_a_file_moved_out_of_a_guarded_folder_needs_the_yes(repo):
    _git(repo, "mv", "payments/pay.py", "other/pay.py")
    with pytest.raises(ApprovalError, match="need a yes"):
        approvals.require(repo, ["other/pay.py"])


def test_a_deleted_file_in_a_guarded_folder_needs_the_yes(repo):
    _git(repo, "rm", "-q", "payments/pay.py")
    with pytest.raises(ApprovalError, match="need a yes"):
        approvals.require(repo, [])


@pytest.mark.skipif(os.name == "nt", reason="Windows has no executable bit to change")
def test_a_yes_for_a_content_does_not_cover_a_changed_mode(repo, keys):
    (repo / "payments" / "pay.py").write_text("PRICE = 2\n", encoding="utf-8")
    digest = approvals.check(repo, ["payments/pay.py"]).digest
    _store(repo, digest, _sign(keys, digest))
    approvals.require(repo, ["payments/pay.py"])  # The signed content passes.
    os.chmod(repo / "payments" / "pay.py", 0o755)
    with pytest.raises(ApprovalError):
        approvals.require(repo, ["payments/pay.py"])
    assert approvals.check(repo, ["payments/pay.py"]).digest != digest


# --- 5/c: links are hashed by their target text, never followed ------------------------------


def test_a_changed_link_is_hashed_and_not_refused(repo, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("x", encoding="utf-8")
    link = repo / "payments" / "link.py"
    link.symlink_to(outside)
    digest = approvals.change_digest(repo, ["payments/link.py"])
    link.unlink()
    link.symlink_to(tmp_path / "elsewhere.txt")  # A different target, which is not read.
    assert approvals.change_digest(repo, ["payments/link.py"]) != digest


def test_a_link_to_a_missing_target_is_not_followed(repo, tmp_path):
    link = repo / "payments" / "dangling.py"
    link.symlink_to(tmp_path / "does-not-exist")
    approvals.change_digest(repo, ["payments/dangling.py"])  # Does not raise.


# --- a: the digest holds the base, the project and the new content ------------------------


def test_the_same_new_content_on_another_base_is_another_change(repo):
    (repo / "payments" / "pay.py").write_text("PRICE = 2\n", encoding="utf-8")
    first = approvals.change_digest(repo, ["payments/pay.py"])
    _git(repo, "checkout", "-q", "--", "payments/pay.py")
    (repo / "payments" / "pay.py").write_text("PRICE = 5\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "other base")
    (repo / "payments" / "pay.py").write_text("PRICE = 2\n", encoding="utf-8")
    assert approvals.change_digest(repo, ["payments/pay.py"]) != first


def test_the_same_change_in_another_repository_is_another_change(repo, tmp_path):
    (repo / "payments" / "pay.py").write_text("PRICE = 2\n", encoding="utf-8")
    first = approvals.change_digest(repo, ["payments/pay.py"])
    _git(repo, "remote", "add", "origin", "https://github.com/acme/pay.git")
    with_remote = approvals.change_digest(repo, ["payments/pay.py"])
    assert with_remote != first
    _git(repo, "remote", "set-url", "origin", "https://github.com/other/pay.git")
    assert approvals.change_digest(repo, ["payments/pay.py"]) != with_remote


def test_a_yes_for_one_project_does_not_serve_another(repo, keys, tmp_path):
    (repo / "payments" / "pay.py").write_text("PRICE = 2\n", encoding="utf-8")
    digest = approvals.check(repo, ["payments/pay.py"]).digest
    _store(repo, digest, _sign(keys, digest))
    other = tmp_path / "project-copy"
    shutil.copytree(repo, other)
    _git(other, "remote", "add", "origin", "https://github.com/acme/pay.git")
    with pytest.raises(ApprovalError):
        approvals.require(other, ["payments/pay.py"])


# --- b: folder names match without case and accents -------------------------------------


@pytest.mark.parametrize(
    "folder,path",
    [
        ("Billing", "billing/x.py"),
        ("billing", "BILLING/x.py"),
        ("café", unicodedata.normalize("NFD", "café") + "/x.py"),
        (unicodedata.normalize("NFD", "café"), "café/x.py"),
    ],
)
def test_folder_names_match_without_case_or_accents(folder, path):
    assert approvals._covers(folder, path)


def test_a_folder_name_does_not_match_a_longer_one():
    assert not approvals._covers("pay", "payments/x.py")


# --- d: the person sees the guarded diff before the yes ---------------------------------------


def test_a_refusal_keeps_the_guarded_diff_with_secrets_hidden(repo):
    (repo / "payments" / "pay.py").write_text(
        "PRICE = 3\nAPI = 'token=9f8e7d6c5b4a3f2e1d0c9b8a'\n", encoding="utf-8"
    )
    with pytest.raises(ApprovalError):
        approvals.require(repo, ["payments/pay.py"])
    shown = approvals.review(repo, approvals.check(repo, ["payments/pay.py"]).digest)
    assert "PRICE = 3" in shown
    assert "9f8e7d6c5b4a3f2e1d0c9b8a" not in shown
    assert "[hidden]" in shown


def test_the_command_asks_once_and_signs_only_on_a_yes(repo, keys, monkeypatch):
    from anka.cli.main import app

    (repo / "payments" / "pay.py").write_text("PRICE = 4\n", encoding="utf-8")
    digest = approvals.check(repo, ["payments/pay.py"]).digest
    try:
        approvals.require(repo, ["payments/pay.py"])
    except ApprovalError:
        pass
    monkeypatch.chdir(repo)
    runner = CliRunner()
    no = runner.invoke(app, ["approve", digest, "--key", str(keys / "ana")], input="n\n")
    assert no.exit_code != 0 and approvals.approvals_for(repo, digest) == []
    yes = runner.invoke(app, ["approve", digest, "--key", str(keys / "ana")], input="y\n")
    assert yes.exit_code == 0 and approvals.approvals_for(repo, digest)


def test_the_command_with_yes_does_not_ask(repo, keys, monkeypatch):
    from anka.cli.main import app

    (repo / "payments" / "pay.py").write_text("PRICE = 6\n", encoding="utf-8")
    digest = approvals.check(repo, ["payments/pay.py"]).digest
    try:
        approvals.require(repo, ["payments/pay.py"])
    except ApprovalError:
        pass
    monkeypatch.chdir(repo)
    done = CliRunner().invoke(app, ["approve", digest, "--key", str(keys / "ana"), "--yes"])
    assert done.exit_code == 0 and approvals.approvals_for(repo, digest)


def test_the_console_shows_the_diff_and_signs_only_with_yes(repo, keys):
    from anka.company import console

    (repo / "payments" / "pay.py").write_text("PRICE = 7\n", encoding="utf-8")
    digest = approvals.check(repo, ["payments/pay.py"]).digest
    try:
        approvals.require(repo, ["payments/pay.py"])
    except ApprovalError:
        pass
    lines = console.approve(repo, f"{digest} {keys / 'ana'}")
    assert approvals.approvals_for(repo, digest) == []  # Without --yes nothing is signed.
    assert any("PRICE = 7" in line for line in lines)
    done = console.approve(repo, f"{digest} {keys / 'ana'} --yes")
    assert "Approved" in done[-1] and approvals.approvals_for(repo, digest)


def test_a_page_of_a_guarded_folder_is_not_pushed_before_the_yes(repo):
    from anka.execution import publish

    (repo / "payments" / "pay.py").write_text("PRICE = 8\n", encoding="utf-8")
    (repo / "index.html").write_text("<p>page</p>\n", encoding="utf-8")
    site = publish.survey(repo)
    calls = []

    def runner(argv, **kwargs):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    with pytest.raises(publish.PublishError, match="need a yes"):
        publish.publish(site, "acme/site", True, site.digest, runner, approvals_root=repo)
    assert not [argv for argv in calls if "push" in argv]


def test_a_page_outside_the_guarded_folders_is_published_without_a_yes(repo):
    from anka.execution import publish

    (repo / "other" / "index.html").write_text("<p>page</p>\n", encoding="utf-8")
    site = publish.survey(repo / "other")
    calls = []

    def runner(argv, **kwargs):
        calls.append(argv)
        listed = "\n".join(name for name, _data in site.files).encode()
        out = listed if argv[1:2] == ["ls-files"] else b""
        return subprocess.CompletedProcess(argv, 0, out, b"")

    try:
        publish.publish(site, "acme/site", True, site.digest, runner, approvals_root=repo)
    except publish.PublishError as exc:
        assert "need a yes" not in str(exc)
    assert [argv for argv in calls if "push" in argv]


def test_a_windows_path_keeps_its_backslashes_and_quotes_keep_a_space(monkeypatch):
    from anka.company import console
    from anka.execution import validation

    assert console._words("use '/srv/team files'") == ["use", "/srv/team files"]
    monkeypatch.setattr(validation, "os", SimpleNamespace(name="nt"))
    assert console._words(r'use "C:\Team files\anka"') == ["use", r"C:\Team files\anka"]
    assert console._words(r"use C:\team") == ["use", r"C:\team"]
