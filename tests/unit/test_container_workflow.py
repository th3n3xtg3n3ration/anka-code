# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The workflow that publishes the container image: pinned, limited to tags, off for forks."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def test_the_container_workflow_is_pinned_and_limited():
    text = (ROOT / ".github" / "workflows" / "container.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    triggers = workflow[True]  # PyYAML reads the key `on` as True.
    assert set(triggers) == {"push"}
    assert triggers["push"]["tags"] == ["v*"]
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["image"]
    assert "github.repository ==" in job["if"]
    assert job["permissions"] == {"contents": "read", "packages": "write"}
    for step in job["steps"]:
        if "uses" in step:
            assert re.search(r"@[0-9a-f]{40}\b", step["uses"]), step["uses"]
    assert "pull_request" not in text and "pull_request_target" not in text
