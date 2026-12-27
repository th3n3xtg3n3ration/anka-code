# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules of the computer and the company: they only narrow, and a file nobody trusts is not used.

Who could abuse it: a user who writes the rules folder (the owner and mode checks refuse it),
a company file changed after it was signed, a file signed by someone not in allowed_signers, a
computer without ssh-keygen (the company file is refused, not read unchecked), a typo in a key
(refused rather than ignored), a layer that tries to add an allow rule, and a project file that
tries to loosen a limit.
"""

import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from anka.company import rules
from anka.company.rules import Layer, Rules


def _fake(folder_mode=0o40755, file_mode=0o100644, owner=0):
    """A stand-in for os.stat that reports the owner and mode it is given."""

    files = {"computer.yaml", "company.yaml", "company.yaml.sig", "allowed_signers"}

    def info(path):
        mode = file_mode if path.name in files else folder_mode
        return SimpleNamespace(st_uid=owner, st_mode=mode)

    return info


def _settings(**overrides):
    from anka.cli.config.manager import AnkaCLIConfig

    return AnkaCLIConfig.model_validate(overrides)


def _tool():
    tool = shutil.which("ssh-keygen")
    if not tool:
        pytest.skip("ssh-keygen is not on this computer")
    return tool


def _sign(tool, key, file):
    """Sign ``file`` with ``key`` in the namespace anka-company; the signature is file.sig."""
    subprocess.run(
        [tool, "-Y", "sign", "-f", str(key), "-n", "anka-company", str(file)],
        check=True,
        capture_output=True,
        timeout=60,
    )


@pytest.fixture
def keys(tmp_path):
    """Two real ed25519 keys made for the test. Only ``trusted`` is in allowed_signers."""
    tool = _tool()
    folder = tmp_path / "keys"
    folder.mkdir()
    for name in ("trusted", "stranger"):
        subprocess.run(
            [tool, "-t", "ed25519", "-N", "", "-q", "-f", str(folder / name)],
            check=True,
            capture_output=True,
            timeout=60,
        )
    public = (folder / "trusted.pub").read_text(encoding="utf-8").strip()
    (folder / "allowed_signers").write_text(f"admin@company.example {public}\n", encoding="utf-8")
    return folder


@pytest.fixture
def admin(tmp_path, keys):
    """The rules folder an administrator would make, with allowed_signers copied in."""
    folder = tmp_path / "admin"
    folder.mkdir()
    (folder / "allowed_signers").write_bytes((keys / "allowed_signers").read_bytes())
    return folder


# --- what a layer may say -------------------------------------------------------------------


def test_a_layer_refuses_an_allow_rule():
    with pytest.raises(ValidationError):
        Rules.model_validate({"allow": ["write:*"]})  # A layer never adds an allow rule.


def test_a_layer_refuses_a_typo_instead_of_ignoring_it():
    with pytest.raises(ValidationError):
        Rules.model_validate({"max_usd_per_tsk": 1})


def test_narrow_adds_deny_and_ask_and_keeps_the_users_allow():
    settings = _settings(permissions={"allow": ["read:*"], "deny": ["write:a"], "ask": []})
    layer = Layer("company", Rules(deny=["fetch:evil.example"], ask=["write:deploy*"]))
    rules.narrow(settings, [layer])
    assert settings.permissions.deny == ["write:a", "fetch:evil.example"]
    assert settings.permissions.ask == ["write:deploy*"]
    assert settings.permissions.allow == ["read:*"]


def test_narrow_lowers_the_budget_and_never_raises_it():
    settings = _settings(budget={"max_usd_per_task": 2.0})
    rules.narrow(settings, [Layer("company", Rules(max_usd_per_task=5.0))])
    assert settings.budget.max_usd_per_task == 2.0
    rules.narrow(settings, [Layer("computer", Rules(max_usd_per_task=0.5))])
    assert settings.budget.max_usd_per_task == 0.5


def test_narrow_turns_the_audit_log_on_and_no_layer_turns_it_off():
    settings = _settings(audit=False)
    rules.narrow(settings, [Layer("computer", Rules(audit=True))])
    assert settings.audit is True
    rules.narrow(settings, [Layer("company", Rules(audit=False))])
    assert settings.audit is True


def test_with_no_layers_the_settings_are_unchanged():
    settings = _settings(permissions={"deny": ["write:a"]}, budget={"max_usd_per_task": 3.0})
    before = settings.model_dump()
    assert rules.narrow(settings, []).model_dump() == before


# --- which folder and owner are trusted -----------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX owner check")
def test_a_folder_owned_by_the_user_is_refused_by_the_real_check(tmp_path):
    """The real os.stat: a test folder belongs to the tester, never to the administrator."""
    assert rules.folder_problem(tmp_path).endswith("is not owned by the administrator")


def test_a_folder_writable_by_others_is_refused():
    problem = rules.folder_problem(rules.Path("/x"), "linux", _fake(folder_mode=0o40777))
    assert problem.endswith("can be written by other users")


def test_a_folder_written_by_its_group_is_refused():
    assert rules.folder_problem(rules.Path("/x"), "linux", _fake(folder_mode=0o40775))


def test_a_root_owned_folder_is_trusted():
    assert rules.folder_problem(rules.Path("/x"), "linux", _fake()) is None


def test_windows_never_trusts_the_folder_and_says_so():
    problem = rules.folder_problem(rules.Path("C:/x"), "win32", _fake())
    assert problem and "Windows" in problem


def test_the_machine_folder_is_per_system():
    assert rules.machine_folder("linux").as_posix() == "/etc/anka"
    assert rules.machine_folder("darwin").as_posix().endswith("Application Support/Anka")
    stand_in = lambda: "C:/ProgramData"  # noqa: E731 - the system's answer, not the environment's
    assert rules.machine_folder("win32", program_data=stand_in).name == "Anka"


def test_a_missing_folder_gives_no_layers_and_no_fuss(tmp_path):
    assert rules.read_layers(tmp_path / "absent", "linux", _fake()) == ([], [])


def test_an_untrusted_folder_is_said_and_its_files_are_not_read(tmp_path):
    (tmp_path / "computer.yaml").write_text("deny: ['fetch:evil.example']\n", encoding="utf-8")
    layers, notes = rules.read_layers(tmp_path, "linux", _fake(folder_mode=0o40777))
    assert layers == [] and "are not used" in notes[0]


# --- the files in the folder ------------------------------------------------------------------


def test_a_computer_file_written_by_others_is_refused(tmp_path):
    (tmp_path / "computer.yaml").write_text("deny: ['write:a']\n", encoding="utf-8")
    layers, notes = rules.read_layers(tmp_path, "linux", _fake(file_mode=0o100666))
    assert layers == []
    assert any("computer.yaml can be written by other users" in note for note in notes)


def test_a_computer_file_that_is_not_valid_is_refused_and_said(tmp_path):
    (tmp_path / "computer.yaml").write_text("deny: 5\nnope: 1\n", encoding="utf-8")
    reading = rules.read_folder(tmp_path, "linux", _fake())
    assert (
        reading.layers == []
        and reading.errors
        and "Computer rules cannot be used" in reading.errors[0]
    )


def test_a_good_computer_file_is_one_layer(tmp_path):
    (tmp_path / "computer.yaml").write_text("deny: ['fetch:evil.example']\n", encoding="utf-8")
    layers, notes = rules.read_layers(tmp_path, "linux", _fake())
    assert notes == [] and layers[0].source == "computer"
    assert layers[0].rules.deny == ["fetch:evil.example"]


def test_a_company_file_without_its_signature_is_refused(admin):
    (admin / "company.yaml").write_text("max_usd_per_task: 1\n", encoding="utf-8")
    layers, notes = rules.read_layers(admin, "linux", _fake())
    assert layers == [] and "signature file is missing" in notes[0]


def test_a_company_file_signed_by_a_listed_key_is_used(admin, keys):
    tool = _tool()
    (admin / "company.yaml").write_text("max_usd_per_task: 1\n", encoding="utf-8")
    _sign(tool, keys / "trusted", admin / "company.yaml")
    layers, notes = rules.read_layers(admin, "linux", _fake())
    assert notes == []
    assert [layer.source for layer in layers] == ["company"]
    assert layers[0].rules.max_usd_per_task == 1


def test_a_company_file_changed_after_signing_is_refused(admin, keys):
    tool = _tool()
    (admin / "company.yaml").write_text("max_usd_per_task: 1\n", encoding="utf-8")
    _sign(tool, keys / "trusted", admin / "company.yaml")
    (admin / "company.yaml").write_text("max_usd_per_task: 500\n", encoding="utf-8")  # Changed.
    layers, notes = rules.read_layers(admin, "linux", _fake())
    assert layers == []
    assert any("no key in allowed_signers signed this file" in note for note in notes)


def test_a_company_file_signed_by_an_unlisted_key_is_refused(admin, keys):
    tool = _tool()
    (admin / "company.yaml").write_text("max_usd_per_task: 1\n", encoding="utf-8")
    _sign(tool, keys / "stranger", admin / "company.yaml")
    layers, notes = rules.read_layers(admin, "linux", _fake())
    assert layers == [] and any("no key in allowed_signers" in note for note in notes)


def test_without_ssh_keygen_the_company_file_is_refused_not_read(tmp_path):
    problem = rules.signature_problem(
        b"x", tmp_path / "x.sig", tmp_path / "allowed_signers", which=lambda name: None
    )
    assert problem == "ssh-keygen is not installed, so the signed company file cannot be checked"


def test_the_signature_check_starts_no_shell_and_names_the_namespace(tmp_path):
    seen = []
    signers = tmp_path / "allowed_signers"
    signers.write_text("admin one-key\n", encoding="utf-8")

    def runner(args, **kwargs):
        seen.append((args, kwargs))
        return SimpleNamespace(returncode=1)

    problem = rules.signature_problem(
        b"data",
        tmp_path / "x.sig",
        signers,
        which=lambda name: "/usr/bin/ssh-keygen",
        runner=runner,
    )
    assert problem == "no key in allowed_signers signed this file"
    args, kwargs = seen[0]
    assert args[:2] == ["/usr/bin/ssh-keygen", "-Y"] and "anka-company" in args
    assert not kwargs.get("shell") and kwargs["input"] == b"data"


def test_a_company_file_that_is_not_a_map_of_rules_is_refused(admin, keys):
    tool = _tool()
    (admin / "company.yaml").write_text("- just\n- a list\n", encoding="utf-8")
    _sign(tool, keys / "trusted", admin / "company.yaml")
    layers, notes = rules.read_layers(admin, "linux", _fake())
    assert layers == [] and notes


# --- the user's configuration meets the layers -----------------------------------------------


def test_a_computer_rule_reaches_the_settings_every_door_loads(tmp_path, monkeypatch):
    """One door for the test: the loaded settings carry the computer's deny to the policy."""
    from anka.agent.policy import policy_from
    from anka.cli.config.manager import ConfigManager

    folder = tmp_path / "rules"
    folder.mkdir()
    (folder / "computer.yaml").write_text("deny: ['fetch:evil.example']\n", encoding="utf-8")
    real = rules.read_folder
    monkeypatch.setattr(rules, "machine_folder", lambda *args, **kwargs: folder)
    # The test folder belongs to the tester; the stand-in reports the administrator's owner.
    monkeypatch.setattr(rules, "read_folder", lambda path, *a, **k: real(path, "linux", _fake()))
    settings = ConfigManager(workspace_path=tmp_path / "project").load_config()
    assert "fetch:evil.example" in settings.permissions.deny
    policy_from(settings)  # The rule is valid for the policy, so nothing is refused at load.
