# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka sync --settings`: only the harmless settings meet, each shown first; never keys or budgets."""

import json

import pytest
import yaml

from anka.cli import sync_settings


@pytest.fixture
def base(tmp_path):
    folder = tmp_path / "computer"
    folder.mkdir()
    (folder / "anka.yaml").write_text(
        yaml.safe_dump(
            {
                "effort": "high",
                "budget": {"max_usd_per_task": 2},
                "endpoints": {"openai": {"url": "https://api.example.com/v1"}},
            }
        ),
        encoding="utf-8",
    )
    return folder


def test_only_the_harmless_scalar_settings_are_read(base):
    assert sync_settings.local_values(base / "anka.yaml") == {"effort": "high"}


def test_a_remote_setting_that_is_not_harmless_is_never_taken(base):
    remote = {"effort": "low", "budget.max_usd_per_task": 500, "endpoints.openai.api_key": "x"}
    shown, taken = sync_settings.plan(sync_settings.local_values(base / "anka.yaml"), remote)
    assert taken == {"effort": "low"}
    assert not any("budget" in line or "api_key" in line for line in shown)
    assert "endpoints.openai.api_key" not in taken


def test_each_difference_is_shown_before_it_is_taken(base, tmp_path):
    folder = tmp_path / "shared"
    folder.mkdir()
    sync_settings.keep(folder, {"effort": "low"})
    lines, applied = sync_settings.run(str(folder), False, base, accept_unknown=True)
    assert any("effort" in line and "high" in line and "low" in line for line in lines)
    assert applied is False
    assert yaml.safe_load((base / "anka.yaml").read_text(encoding="utf-8"))["effort"] == "high"


def test_with_a_yes_the_harmless_setting_is_taken_and_the_rest_is_kept(base, tmp_path):
    folder = tmp_path / "shared"
    folder.mkdir()
    sync_settings.keep(folder, {"effort": "low"})
    sync_settings.run(str(folder), True, base, accept_unknown=True)
    data = yaml.safe_load((base / "anka.yaml").read_text(encoding="utf-8"))
    assert data["effort"] == "low"
    assert data["budget"] == {"max_usd_per_task": 2}
    assert data["endpoints"]["openai"]["url"] == "https://api.example.com/v1"


def test_a_folder_without_settings_gets_this_computers_harmless_ones(base, tmp_path):
    folder = tmp_path / "shared"
    folder.mkdir()
    sync_settings.run(str(folder), True, base, accept_unknown=True)
    kept = json.loads((folder / "settings" / "harmless.json").read_text(encoding="utf-8"))
    assert kept == {"effort": "high"}
