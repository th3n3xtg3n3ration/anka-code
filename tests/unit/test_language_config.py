# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A language written in anka.yaml is used, as the language command's choice is."""

from anka.cli import language


def test_the_language_of_anka_yaml_is_used(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("ANKA_LANG", raising=False)
    monkeypatch.setattr(language.sys, "platform", "linux")
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "anka.yaml").write_text("language: tr\n", encoding="utf-8")
    language.load()
    assert language.current() == "tr"
    assert language.saved_choice()


def test_a_language_file_comes_before_anka_yaml(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    (tmp_path / "anka.yaml").write_text("language: tr\n", encoding="utf-8")
    (tmp_path / "language").write_text("de\n", encoding="utf-8")
    language.load()
    assert language.current() == "de"


def test_an_unknown_language_in_anka_yaml_is_ignored(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(language.sys, "platform", "linux")
    (tmp_path / "anka.yaml").write_text("language: auto\n", encoding="utf-8")
    assert language._config_language() == ""


def test_the_one_and_many_notice_says_what_happened(monkeypatch):
    from anka.agent.checks import behaviour_notice
    from anka.execution.behaviour import Difference

    monkeypatch.setattr(language._Current, "code", "en")
    one = behaviour_notice([Difference("total([(10, 2)])", "number", "11.8", "23.6", "cart.py")])
    assert one.startswith("New result for 1 kind of call: ")
