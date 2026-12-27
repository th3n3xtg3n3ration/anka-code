# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Rules that hold at every door: the audit log, budgets and ask rules.

Who could abuse it: a broken or unsigned rules file that drops the rules quietly; a symbolic
link put in place of a rules file; an allowed_signers file that anyone can write; a folder whose
parent a user can rename; a layer's ask that a user's allow overrides; a budget raised again by a
command or a queued task; a log turned off although a rule keeps it on; a secret in a command
written to the log.
"""

from types import SimpleNamespace

import pytest

from anka.agent import trust
from anka.agent.policy import policy_from
from anka.cli.config.manager import AnkaCLIConfig, ConfigManager
from anka.cli.settings import SettingsError
from anka.cli.settings import plan as settings_plan
from anka.company import audit, rules
from anka.company.rules import Layer, Reading, Rules, RulesError

REAL_READ_FOLDER = rules.read_folder
FILES = {"computer.yaml", "company.yaml", "company.yaml.sig", "allowed_signers"}


def _info(owner=0, mode=0o100644, folder_mode=0o40755, user_owned=()):
    def info(path):
        if path.name in user_owned:
            return SimpleNamespace(st_uid=501, st_mode=mode)
        if path.name in FILES:
            return SimpleNamespace(st_uid=owner, st_mode=mode)
        return SimpleNamespace(st_uid=owner, st_mode=folder_mode)

    return info


def _folder(tmp_path, computer=None):
    folder = tmp_path / "admin"
    folder.mkdir()
    if computer is not None:
        (folder / "computer.yaml").write_text(computer, encoding="utf-8")
    return folder


# 4. Turning the audit log off always asks, and a rule keeps it on.


def test_turning_the_audit_log_off_is_always_asked_about(tmp_path):
    path = tmp_path / "anka.yaml"
    change, _before, _after = settings_plan(path, "audit", "false")
    assert change.question
    change_on, _b, _a = settings_plan(path, "audit", "true")
    assert change_on.question == ""


def test_turning_it_off_is_refused_when_a_rule_keeps_it_on(tmp_path, monkeypatch):
    path = tmp_path / "anka.yaml"
    monkeypatch.setattr(
        rules,
        "reading_for_run",
        lambda *a, **k: Reading([Layer("company", Rules(audit=True))], [], []),
    )
    with pytest.raises(SettingsError, match="keeps the audit log on"):
        settings_plan(path, "audit", "false")


def test_turning_it_off_is_refused_as_text_when_the_rules_are_broken(tmp_path, monkeypatch):
    path = tmp_path / "anka.yaml"
    monkeypatch.setattr(
        rules,
        "reading_for_run",
        lambda *a, **k: Reading([], [], ["Company rules cannot be used: x."]),
    )
    with pytest.raises(SettingsError):
        settings_plan(path, "audit", "false")


# 5. A layer's ask beats the user's allow; a lowered budget is not raised again.


def test_a_layers_ask_beats_the_users_allow():
    settings = AnkaCLIConfig.model_validate({"permissions": {"allow": ["fetch:api.example"]}})
    rules.narrow(settings, [Layer("company", Rules(ask=["fetch:api.example"]))])
    verdict = policy_from(settings).fetch("https://api.example/x")
    assert verdict.level == "ask"


def test_without_the_layer_the_users_allow_still_allows():
    settings = AnkaCLIConfig.model_validate({"permissions": {"allow": ["fetch:api.example"]}})
    assert policy_from(settings).fetch("https://api.example/x").level == "allow"


def test_a_layers_deny_beats_the_users_allow():
    settings = AnkaCLIConfig.model_validate({"permissions": {"allow": ["fetch:api.example"]}})
    rules.narrow(settings, [Layer("company", Rules(deny=["fetch:api.example"]))])
    assert policy_from(settings).fetch("https://api.example/x").level == "deny"


def test_zero_is_the_strictest_budget_for_the_user_and_the_layer():
    settings = AnkaCLIConfig.model_validate({"budget": {"max_usd_per_task": 5.0}})
    rules.narrow(settings, [Layer("company", Rules(max_usd_per_task=0))])
    assert settings.budget.max_usd_per_task == 0
    user_zero = AnkaCLIConfig.model_validate({"budget": {"max_usd_per_task": 0}})
    rules.narrow(user_zero, [Layer("company", Rules(max_usd_per_task=3))])
    assert user_zero.budget.max_usd_per_task == 0


def test_a_command_cannot_raise_the_budget_above_a_layer(monkeypatch):
    monkeypatch.setattr(
        rules,
        "reading_for_run",
        lambda *a, **k: Reading([Layer("company", Rules(max_usd_per_task=2.0))], [], []),
    )
    assert rules.cap_budget(50.0) == 2.0  # anka run --budget 50, a queued task, /budget 50
    assert rules.cap_budget(1.0) == 1.0


def test_a_broken_rules_file_makes_the_budget_check_fail_closed(monkeypatch):
    monkeypatch.setattr(rules, "reading_for_run", lambda *a, **k: Reading([], [], ["broken"]))
    with pytest.raises(RulesError):
        rules.cap_budget(50.0)


def test_the_user_budget_is_reloaded_below_the_layer_after_a_change(tmp_path, monkeypatch):
    """/budget and `anka config set` write the user's file and load settings again."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "anka.yaml").write_text("budget:\n  max_usd_per_task: 50\n", encoding="utf-8")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    monkeypatch.setattr(trust, "allowed", lambda path: True)
    monkeypatch.setattr(
        rules,
        "reading_for_run",
        lambda *a, **k: Reading([Layer("company", Rules(max_usd_per_task=2.0))], [], []),
    )
    assert (
        ConfigManager(workspace_path=tmp_path / "project").load_config().budget.max_usd_per_task
        == 2.0
    )


# 6. Secrets in the audit line: the vault value and the environment key.


def test_a_saved_vault_value_is_hidden_in_the_audit_line(tmp_path, monkeypatch):
    from anka.agent.events import AgentEvents
    from anka.agent.tools import Toolbox, ToolOutcome

    home = tmp_path / "home"
    home.mkdir()
    (home / "anka.yaml").write_text("audit: true\n", encoding="utf-8")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    monkeypatch.setattr(rules, "machine_folder", lambda *a, **k: tmp_path / "none")
    monkeypatch.setattr(trust, "allowed", lambda path: True)
    saved = "VaultedValue-9f8e7d6c5b4a"
    project = tmp_path / "project"
    project.mkdir()
    box = Toolbox(project, AgentEvents())
    box._known_values = lambda: [saved]
    box._record_call(
        {"name": "run_command", "arguments": {"command": f"curl -H x {saved}"}}, ToolOutcome("ok")
    )
    text = (audit.folder(home) / "log.jsonl").read_text(encoding="utf-8")
    assert saved not in text


def test_a_key_from_the_environment_inside_a_command_is_hidden(tmp_path, monkeypatch):
    from anka.agent.events import AgentEvents
    from anka.agent.tools import Toolbox, ToolOutcome

    home = tmp_path / "home"
    home.mkdir()
    (home / "anka.yaml").write_text("audit: true\n", encoding="utf-8")
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    monkeypatch.setattr(rules, "machine_folder", lambda *a, **k: tmp_path / "none")
    monkeypatch.setattr(trust, "allowed", lambda path: True)
    value = "envkey-" + "Q7w8E9r0T1y2U3i4O5p6"
    monkeypatch.setenv("ANKA_TEST_SERVICE_TOKEN", value)
    project = tmp_path / "project"
    project.mkdir()
    box = Toolbox(project, AgentEvents())
    box._record_call(
        {"name": "run_command", "arguments": {"command": f"echo {value}"}}, ToolOutcome("ok")
    )
    text = (audit.folder(home) / "log.jsonl").read_text(encoding="utf-8")
    assert value not in text and "[hidden]" in text
