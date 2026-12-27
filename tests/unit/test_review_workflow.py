# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The pull request review in GitHub Actions: the documented workflow and the action's review step."""

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SECTION = "### Reviewing pull requests in GitHub Actions"


def example_text():
    text = (ROOT / "docs" / "usage.md").read_text(encoding="utf-8")
    block = re.search(r"```yaml\n(.*?)```", text[text.index(SECTION) :], re.S)
    return block.group(1)


def example():
    return yaml.safe_load(example_text())


def action():
    return yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))


def steps_of(workflow):
    for job in workflow["jobs"].values():
        yield from job.get("steps", [])


def triggers(workflow):
    # PyYAML reads the key `on` as a boolean True.
    return workflow.get("on", workflow.get(True))


def test_the_example_parses_and_only_reads_pull_requests_from_their_base():
    workflow = example()
    assert set(triggers(workflow)) == {"pull_request"}
    assert "pull_request_target" not in example_text()
    assert "pull_request_target" not in "".join(
        path.read_text(encoding="utf-8") for path in (ROOT / ".github" / "workflows").iterdir()
    )
    checkouts = [s for s in steps_of(workflow) if "actions/checkout" in str(s.get("uses", ""))]
    assert len(checkouts) == 1
    assert checkouts[0]["with"]["ref"] == "${{ github.event.pull_request.base.sha }}"


def test_no_step_checks_out_or_refers_to_the_pull_request_head():
    for step in steps_of(example()):
        text = yaml.safe_dump(step)
        assert "head.sha" not in text and "head.ref" not in text and "pull/" not in text


def test_the_workflow_asks_for_least_permissions():
    workflow = example()
    assert workflow["permissions"] == {"contents": "read", "pull-requests": "write"}
    for job in workflow["jobs"].values():
        assert "contents: write" not in yaml.safe_dump(job)


def test_forks_are_skipped_and_told_so_and_the_review_only_runs_for_same_repository_pulls():
    jobs = example()["jobs"]
    assert "head.repo.full_name == github.repository" in jobs["review"]["if"]
    assert "head.repo.full_name != github.repository" in jobs["fork"]["if"]
    assert jobs["fork"]["permissions"] == {}
    assert "::notice::" in jobs["fork"]["steps"][0]["run"]


def test_runs_of_one_pull_request_cancel_the_older_one():
    workflow = example()
    assert workflow["concurrency"]["cancel-in-progress"] is True
    assert "github.event.pull_request.number" in workflow["concurrency"]["group"]


def test_the_anka_step_uses_the_pull_request_number_and_the_budget():
    step = example()["jobs"]["review"]["steps"][-1]
    assert step["with"]["pull-request"] == "${{ github.event.pull_request.number }}"
    assert step["with"]["budget"] == "2"
    assert step["env"] == {"OPENROUTER_API_KEY": "${{ secrets.OPENROUTER_API_KEY }}"}


def test_third_party_actions_are_pinned_as_the_repository_pins_them():
    tests = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    for step in steps_of(example()):
        uses = str(step.get("uses", ""))
        if uses.startswith("actions/"):
            assert f"uses: {uses}" in tests, uses
        elif uses:
            assert re.fullmatch(r"[\w.-]+/[\w.-]+@v\d+\.\d+\.\d+", uses), uses


def test_no_run_line_takes_a_github_expression_in_the_workflow_or_the_action():
    runs = [str(step.get("run", "")) for step in steps_of(example())]
    runs += [str(step.get("run", "")) for step in action()["runs"]["steps"]]
    for run in runs:
        assert "${{" not in run


def test_the_issue_step_is_unchanged_and_the_review_step_is_separate():
    steps = {step["name"]: step for step in action()["runs"]["steps"]}
    assert steps["Solve the issue"]["if"] == "inputs.pull-request == ''"
    review = steps["Review the pull request"]
    assert review["if"] == "inputs.pull-request != ''"
    assert set(review["env"]) == {"PULL_REQUEST", "MODEL", "BUDGET", "OPTIONS", "GH_TOKEN"}


def test_the_action_does_not_run_the_pull_request_or_read_its_title_or_branch():
    text = (ROOT / "action.yml").read_text(encoding="utf-8")
    assert "github.event.pull_request.title" not in text
    assert "head_ref" not in text and "head.ref" not in text


@pytest.mark.skipif(os.name == "nt", reason="the step runs under bash")
def test_the_review_step_stops_clearly_without_a_key_and_passes_values_as_arguments(tmp_path):
    steps = {step["name"]: step for step in action()["runs"]["steps"]}
    script = steps["Review the pull request"]["run"]
    anka = tmp_path / "anka" / "bin"
    anka.mkdir(parents=True)
    log = tmp_path / "args.txt"
    stub = anka / "anka"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{log.as_posix()}"\n', encoding="utf-8")
    stub.chmod(0o755)
    base = {
        "PATH": os.environ["PATH"],
        "RUNNER_TEMP": tmp_path.as_posix(),
        "PULL_REQUEST": "7",
        "MODEL": "openrouter/free",
        "BUDGET": "2",
        "OPTIONS": "",
        "GH_TOKEN": "",
    }
    missing = subprocess.run(
        ["bash", "-c", script], env=base, capture_output=True, text=True, check=False
    )
    assert missing.returncode == 1
    assert "::error::No model key is set" in missing.stdout
    assert not log.exists()

    keyed = dict(base, OPENROUTER_API_KEY="not-a-real-key")
    done = subprocess.run(["bash", "-c", script], env=keyed, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert log.read_text(encoding="utf-8").split() == [
        "review",
        "--pr",
        "7",
        "--model",
        "openrouter/free",
        "--budget",
        "2",
        "--comment",
    ]


LABEL_SECTION = "To review only the pull requests that get a label"


def label_example():
    text = (ROOT / "docs" / "usage.md").read_text(encoding="utf-8")
    block = re.search(r"```yaml\n(.*?)```", text[text.index(LABEL_SECTION) :], re.S)
    return yaml.safe_load(block.group(1))


def test_a_label_starts_the_review_once_and_only_for_the_named_label():
    workflow = label_example()
    assert triggers(workflow) == {"pull_request": {"types": ["labeled"]}}
    condition = workflow["jobs"]["review"]["if"]
    assert "github.event.label.name == 'anka-review'" in condition
    assert "head.repo.full_name == github.repository" in condition


def test_the_label_workflow_reads_the_base_and_never_uses_the_target_trigger():
    workflow = label_example()
    text = yaml.safe_dump(workflow)
    assert "pull_request_target" not in text
    checkouts = [s for s in steps_of(workflow) if "actions/checkout" in str(s.get("uses", ""))]
    assert checkouts[0]["with"]["ref"] == "${{ github.event.pull_request.base.sha }}"
    assert "head.sha" not in text and "head.ref" not in text
    assert workflow["permissions"] == {"contents": "read", "pull-requests": "write"}
