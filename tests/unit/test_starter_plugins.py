# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The example plugins that ship with Anka show at once, and install only after the user's yes."""

import json

import pytest

from anka.agent import plugin_catalog
from anka.agent import plugins as agent_plugins
from anka.cli import language
from anka.cli import plugins as install


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    language.load()


def test_three_example_plugins_are_listed_at_once():
    found, problems = plugin_catalog.entries()
    names = {entry.name for entry in found}
    assert {"plain-commit", "test-first", "read-only-review"} <= names
    for entry in found:
        assert (plugin_catalog.BUNDLED.parent / entry.name).is_dir(), entry.name
    assert not [p for p in problems if "plain-commit" in p]


def test_a_bundled_example_installs_only_after_its_content_is_proposed(tmp_path):
    proposal = install.prepare_add(str(plugin_catalog.BUNDLED.parent / "test-first"))
    assert "skills/test-first/SKILL.md" in proposal.files or any(
        path.endswith("SKILL.md") for path in proposal.files
    )
    assert not (
        agent_plugins.plugins_root() / "test-first"
    ).exists()  # Nothing is written before the yes.


def test_a_user_list_cannot_use_the_bundled_source(tmp_path):
    user_list = tmp_path / "mine.json"
    user_list.write_text(
        json.dumps(
            {
                "plugins": [
                    {"name": "plain-commit", "source": "bundled:plain-commit"},
                    {"name": "other", "source": "owner/repo"},
                ]
            }
        ),
        encoding="utf-8",
    )
    plugin_catalog.add(user_list)
    found, problems = plugin_catalog.entries()
    mine = [entry for entry in found if entry.catalog == str(user_list.resolve())]
    assert [entry.name for entry in mine] == ["other"]
    assert any("bundled source" in problem for problem in problems)
