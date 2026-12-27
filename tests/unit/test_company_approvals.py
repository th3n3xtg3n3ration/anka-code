# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Changes in an approval folder wait for a signed yes of a listed person, for this exact digest.

Who could abuse it: a person who is not listed, a yes made for other content, a yes copied to
another digest, a project file that removes or loosens a company rule, a link where the file
should be, a path that leaves the project, and a push that happens before the yes.
"""

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from anka.company import approvals, rules
from anka.company.approvals import ApprovalError
from anka.company.rules import FolderRule

PERSON = "ana@company.example"


def _tool():
    tool = shutil.which("ssh-keygen")
    if not tool:
        pytest.skip("ssh-keygen is not on this computer")
    return tool


@pytest.fixture
def keys(tmp_path):
    """Two real keys: ``ana`` is listed in allowed_signers, ``stranger`` is not."""
    tool = _tool()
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
    """A system folder with a computer rule for ``payments``, trusted as far as the tests need."""
    folder = tmp_path / "system"
    folder.mkdir()
    (folder / "allowed_signers").write_bytes((keys / "allowed_signers").read_bytes())
    (folder / "computer.yaml").write_text(
        f"approve:\n  - folder: payments\n    people: [{PERSON}]\n", encoding="utf-8"
    )
    # The owner and mode checks need root; the tests make their own folder, so they are skipped.
    monkeypatch.setattr(rules, "machine_folder", lambda platform=None: folder)
    monkeypatch.setattr(rules, "folder_problem", lambda *args, **kwargs: None)
    monkeypatch.setattr(rules, "file_problem", lambda *args, **kwargs: None)
    rules._CACHE.clear()
    return folder


@pytest.fixture
def project(tmp_path, system):
    root = tmp_path / "project"
    (root / "payments").mkdir(parents=True)
    (root / "other").mkdir()
    (root / "payments" / "pay.py").write_text("PRICE = 1\n", encoding="utf-8")
    (root / "other" / "notes.txt").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-qm",
            "base",
        ],
        check=True,
        capture_output=True,
    )
    return root


def _sign(keys, name, digest):
    """A yes made by the key ``name`` for ``digest``, as `anka approve` makes it."""
    data = keys / f"{name}-digest.txt"
    data.write_bytes(digest.encode("ascii"))
    subprocess.run(
        [_tool(), "-Y", "sign", "-f", str(keys / name), "-n", "anka-company", str(data)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return Path(str(data) + ".sig")


# --- the rules themselves -------------------------------------------------------------------


@pytest.mark.parametrize("folder", ["../etc", "/etc", "payments/../../x", "C:payments"])
def test_a_folder_rule_stays_inside_the_project(folder):
    with pytest.raises(ValidationError):
        FolderRule(folder=folder, people=[PERSON])


def test_a_folder_rule_needs_a_person_and_a_plain_name():
    with pytest.raises(ValidationError):
        FolderRule(folder="payments", people=[])
    with pytest.raises(ValidationError):
        FolderRule(folder="payments", people=["ana; rm -rf"])


def test_a_windows_style_folder_is_read_as_a_project_folder():
    assert FolderRule(folder="payments\\api/", people=[PERSON]).folder == "payments/api"
    assert FolderRule(folder="./", people=[PERSON]).folder == "."


def test_the_project_file_adds_a_folder_and_a_company_rule_stays(project, system):
    (project / ".anka").mkdir()
    (project / ".anka" / "approvals.yml").write_text(
        f"approve:\n  - folder: other\n    people: [{PERSON}]\n", encoding="utf-8"
    )
    names = [rule.folder for rule in approvals.folders_for(project)]
    assert names == ["payments", "other"]  # The project's file only adds; the computer's stays.


def test_the_project_file_cannot_set_anything_but_folders(project, system):
    (project / ".anka").mkdir()
    (project / ".anka" / "approvals.yml").write_text("approve: []\ndeny: []\n", encoding="utf-8")
    with pytest.raises(ApprovalError):
        approvals.folders_for(project)  # A broken file refuses the change, it is not skipped.


def test_a_link_in_place_of_the_project_file_is_refused(project, system, tmp_path):
    (project / ".anka").mkdir()
    target = tmp_path / "elsewhere.yml"
    target.write_text(f"approve:\n  - folder: other\n    people: [{PERSON}]\n", encoding="utf-8")
    (project / ".anka" / "approvals.yml").symlink_to(target)
    with pytest.raises(ApprovalError, match="link"):
        approvals.folders_for(project)


def test_an_untrusted_company_file_refuses_the_change(project, system):
    (system / "computer.yaml").write_text("deny: [write:*]\nbogus: 1\n", encoding="utf-8")
    rules._CACHE.clear()
    with pytest.raises(ApprovalError):
        approvals.folders_for(project)


# --- the digest and the gate ---------------------------------------------------------------


def test_a_change_outside_the_folders_needs_no_yes(project):
    gate = approvals.check(project, ["other/notes.txt"])
    assert gate.ok and gate.digest == ""


def test_a_change_in_a_folder_is_refused_and_shows_the_digest(project):
    with pytest.raises(ApprovalError) as found:
        approvals.require(project, ["payments/pay.py"])
    text = str(found.value)
    assert "payments" in text and PERSON in text and "payments/pay.py" in text
    assert "anka approve " in text


def test_a_listed_person_yes_lets_the_change_through(project, keys):
    gate = approvals.check(project, ["payments/pay.py"])
    stored = approvals.sign(project, gate.digest, keys / "ana")
    assert stored.is_file() and stored.parent == project / approvals.STORE
    approvals.require(project, ["payments/pay.py"])  # Does not raise.


def test_a_key_that_is_not_listed_cannot_approve(project, keys):
    gate = approvals.check(project, ["payments/pay.py"])
    with pytest.raises(ApprovalError, match="not listed"):
        approvals.sign(project, gate.digest, keys / "stranger")
    assert approvals.approvals_for(project, gate.digest) == []


def test_a_changed_file_needs_a_new_yes(project, keys):
    first = approvals.check(project, ["payments/pay.py"]).digest
    approvals.sign(project, first, keys / "ana")
    (project / "payments" / "pay.py").write_text("PRICE = 2\n", encoding="utf-8")
    with pytest.raises(ApprovalError):
        approvals.require(project, ["payments/pay.py"])
    assert approvals.check(project, ["payments/pay.py"]).digest != first


def test_a_yes_for_other_content_is_not_taken_over(project, keys):
    """A yes copied under the digest of a new change does not verify."""
    old = approvals.check(project, ["payments/pay.py"]).digest
    approvals.sign(project, old, keys / "ana")
    (project / "payments" / "pay.py").write_text("PRICE = 2\n", encoding="utf-8")
    new = approvals.check(project, ["payments/pay.py"]).digest
    store = project / approvals.STORE
    for sig in approvals.approvals_for(project, old):
        shutil.copy(sig, store / sig.name.replace(old, new, 1))
    with pytest.raises(ApprovalError):
        approvals.require(project, ["payments/pay.py"])


def test_the_digest_counts_names_and_content_in_order(project):
    one = approvals.change_digest(project, ["other/notes.txt", "payments/pay.py"])
    two = approvals.change_digest(project, ["payments/pay.py", "other/notes.txt"])
    assert one == two
    renamed = approvals.change_digest(project, ["other/notes.txt"])
    assert renamed != one


def test_a_removed_file_still_counts_by_its_name(project):
    gone = approvals.change_digest(project, ["payments/gone.py"])
    assert gone != approvals.change_digest(project, ["payments/other.py"])


def test_a_link_in_the_change_is_hashed_not_followed(project, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("x", encoding="utf-8")
    (project / "payments" / "link.py").symlink_to(secret)
    approvals.change_digest(project, ["payments/link.py"])  # Hashed by its target text.


def test_a_path_that_leaves_the_project_is_refused(project, tmp_path):
    with pytest.raises(ApprovalError):
        approvals.change_digest(project, ["../secret.txt"])


def test_a_yes_that_does_not_verify_is_not_kept(project, keys, monkeypatch):
    gate = approvals.check(project, ["payments/pay.py"])
    made = keys / "fake.sig"
    made.write_text("not a signature", encoding="utf-8")
    monkeypatch.setattr(approvals, "_tool", lambda: _tool())
    # Only a real signature by a listed person counts.
    signers = rules.machine_folder() / rules.SIGNERS_FILE
    assert not approvals._verified_by(gate.digest, made, signers, [PERSON])


def test_a_yes_for_one_digest_does_not_pass_for_another(project, keys):
    gate = approvals.check(project, ["payments/pay.py"])
    sig = _sign(keys, "ana", "f" * 64)  # Signed over some other digest.
    store = project / approvals.STORE
    store.mkdir(parents=True)
    shutil.copy(sig, store / f"{gate.digest}-bad.sig")
    with pytest.raises(ApprovalError):
        approvals.require(project, ["payments/pay.py"])


def test_a_missing_signers_file_refuses_the_change(project, system):
    (system / "allowed_signers").unlink()
    with pytest.raises(ApprovalError, match="allowed_signers"):
        approvals.require(project, ["payments/pay.py"])


def test_a_stored_yes_is_written_whole_or_not_at_all(project, keys, monkeypatch):
    gate = approvals.check(project, ["payments/pay.py"])

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(approvals, "atomic_write", broken)
    with pytest.raises(OSError):
        approvals.sign(project, gate.digest, keys / "ana")
    assert approvals.approvals_for(project, gate.digest) == []


def test_sign_refuses_a_digest_that_is_not_one(project, keys):
    with pytest.raises(ApprovalError):
        approvals.sign(project, "not-a-digest", keys / "ana")


# --- the doors: the pull request is not opened, and the command --------------------------


def test_a_pull_request_is_not_pushed_before_the_yes(project, monkeypatch):
    from anka import github

    calls = []
    monkeypatch.setattr(github, "_run", lambda *args, **kwargs: calls.append(args) or "")
    issue = SimpleNamespace(number=3, title="pay", body="")
    with pytest.raises(github.GitHubError, match="need a yes"):
        github.open_pull_request(
            project, issue, ["payments/pay.py"], "text", "tests", "main", approvals_root=project
        )
    assert calls == []  # Nothing was committed, pushed or opened.


def test_the_command_signs_and_says_where(project, keys, monkeypatch):
    from anka.cli.main import app

    gate = approvals.check(project, ["payments/pay.py"])
    monkeypatch.chdir(project)
    result = CliRunner().invoke(app, ["approve", gate.digest, "--key", str(keys / "ana"), "--yes"])
    assert result.exit_code == 0, result.output
    assert "Approved" in result.output
    approvals.require(project, ["payments/pay.py"])


def test_the_command_refuses_a_key_that_is_not_listed(project, keys, monkeypatch):
    from anka.cli.main import app

    gate = approvals.check(project, ["payments/pay.py"])
    monkeypatch.chdir(project)
    result = CliRunner().invoke(
        app, ["approve", gate.digest, "--key", str(keys / "stranger"), "--yes"]
    )
    assert result.exit_code == 1
    assert "not listed" in result.output


def test_the_plain_sentence_asks_with_the_digest_and_key():
    from anka.cli import actions
    from anka.cli.plain_words import pick

    digest = "a" * 64
    assert pick(f"approve change {digest} with key ~/keys/ana") == (
        "approve",
        f"{digest} ~/keys/ana",
    )
    assert pick(f"şu {digest} değişikliği ~/keys/ana anahtarıyla onayla") == (
        "approve",
        f"{digest} ~/keys/ana",
    )
    assert actions.ACTIONS["approve"].kind == actions.ASK
    # A near miss is a normal request: no digest, or a key that is no path.
    assert pick("approve change my cart with key sauce") is None
    assert pick(f"approve change {digest} with key hello") is None


def test_the_console_words_refuse_what_the_command_refuses(project, keys):
    from anka.company import console

    gate = approvals.check(project, ["payments/pay.py"])
    with pytest.raises(RuntimeError):
        console.approve(project, f"{gate.digest}")  # The key file is missing.
    with pytest.raises(RuntimeError, match="not listed"):
        console.approve(project, f"{gate.digest} {keys / 'stranger'} --yes")
    lines = console.approve(project, f"{gate.digest} {keys / 'ana'} --yes")
    assert "Approved" in lines[0]
    approvals.require(project, ["payments/pay.py"])
