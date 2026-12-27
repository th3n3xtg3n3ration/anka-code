# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A login to a saved place, in full access: its own rule, for that host only; all else asked."""

from __future__ import annotations

import pytest

from anka.execution import places


@pytest.fixture()
def saved(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(places, "load_places", lambda: {"gpu": places.Place("gpu", "gpu.local")})


@pytest.mark.parametrize(
    "command, host",
    [
        ("ssh gpu.local", "gpu.local"),
        ("ssh gpu.local uptime", "gpu.local"),
        ("ssh me@gpu.local nvidia-smi", "me@gpu.local"),
        ("ssh -p 22 gpu.local", ""),  # options are asked as before
        ("ssh gpu.local uptime; rm -rf x", ""),  # a chain may run anything else
        ("ssh gpu.local $(whoami)", ""),
        ("scp gpu.local:a b", ""),
        ("ssh", ""),
        ("ssh -- gpu.local", ""),
        ("ssh 'gpu.local", ""),  # broken quoting is not a login
    ],
)
def test_only_a_plain_ssh_names_a_host(command, host):
    assert places.login_host(command) == host


def test_the_rule_names_the_saved_host_in_full_access(saved):
    assert places.login_rule("ssh gpu.local uptime", "full") == "full:ssh gpu.local *"
    assert places.login_rule("ssh gpu.local", "full") == "full:ssh gpu.local *"


def test_the_rule_is_the_same_for_every_command_to_that_host(saved):
    first = places.login_rule("ssh gpu.local uptime", "full")
    second = places.login_rule("ssh gpu.local df -h", "full")
    assert first == second != ""


def test_no_rule_for_an_unsaved_host_or_outside_full_access(saved):
    assert places.login_rule("ssh other.local uptime", "full") == ""
    assert places.login_rule("ssh gpu.local uptime", "write") == ""
    assert places.login_rule("ssh gpu.local uptime", "net") == ""
    assert places.login_rule("ls -la", "full") == ""


def test_a_damaged_places_file_gives_no_rule(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "places.json").write_text("{not json", encoding="utf-8")
    assert places.login_rule("ssh gpu.local uptime", "full") == ""
