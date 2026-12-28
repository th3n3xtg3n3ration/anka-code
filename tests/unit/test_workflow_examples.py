# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The label workflows in docs/examples are valid YAML and start on the label they name."""

from pathlib import Path

import yaml

EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "examples"


def load(name):
    data = yaml.safe_load((EXAMPLES / name).read_text(encoding="utf-8"))
    # YAML 1.1 reads the key `on` as True.
    data["on"] = data.get("on", data.get(True))
    return data


def test_the_review_starts_on_the_anka_review_label_only():
    data = load("anka-review-on-label.yml")
    assert data["on"] == {"pull_request": {"types": ["labeled"]}}
    job = data["jobs"]["review"]
    assert "github.event.label.name == 'anka-review'" in job["if"]
    # It only reads and comments: no write to contents, and nothing approved or merged.
    assert data["permissions"] == {"contents": "read", "pull-requests": "write"}
    assert "merge" not in str(data).lower()


def test_the_issue_work_starts_on_the_anka_label_only():
    data = load("anka-issue-on-label.yml")
    assert data["on"] == {"issues": {"types": ["labeled"]}}
    assert "github.event.label.name == 'anka'" in data["jobs"]["solve"]["if"]
