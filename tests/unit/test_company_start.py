# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The one line at the start for a rules folder that is not trusted.

Who could abuse it: nobody gains from it; the risk is the opposite, a folder the user cannot
trust being silent. The line must appear once, in plain words, and only for an untrusted folder:
a trusted, broken folder stops work instead (see test_company_repairs).
"""

from anka.company import rules
from anka.company.rules import Reading


def test_an_untrusted_folder_gives_one_plain_line(monkeypatch):
    note = "Rules in /etc/anka are not used: the folder is not owned by the administrator."
    monkeypatch.setattr(rules, "reading_for_run", lambda *a, **k: Reading([], [note], []))
    assert rules.start_line() == note


def test_a_trusted_folder_gives_no_start_line(monkeypatch):
    monkeypatch.setattr(rules, "reading_for_run", lambda *a, **k: Reading([], [], []))
    assert rules.start_line() is None


def test_a_folder_that_is_missing_gives_no_start_line(tmp_path, monkeypatch):
    monkeypatch.setattr(rules, "machine_folder", lambda *a, **k: tmp_path / "absent")
    assert rules.start_line() is None
