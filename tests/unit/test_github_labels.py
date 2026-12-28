# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The label workflow: written after a yes, checked for who may label, and never over a file of someone else."""

import asyncio
from types import SimpleNamespace

import pytest

from anka import github_labels
from anka.cli import actions, labels_console
from anka.cli.plain_words import pick


class Shell:
    def __init__(self, root, answer):
        self.root_path = root
        self.answer = answer
        self.asked = []
        self.lines = []
        self.console = SimpleNamespace(print=lambda text: self.lines.append(str(text)))

    async def _yes(self, question):
        self.asked.append(question)
        return self.answer


def test_the_workflow_starts_on_the_two_labels_and_checks_who_labels():
    yaml = pytest.importorskip("yaml")
    workflow = yaml.safe_load(github_labels.workflow_text())
    triggers = workflow.get("on", workflow.get(True))  # YAML 1.1 reads "on" as a true value.
    assert set(triggers) == {"issues", "pull_request"}
    assert triggers["issues"]["types"] == ["labeled"]
    jobs = workflow["jobs"]
    assert "github.event.label.name == 'anka'" in jobs["solve"]["if"]
    assert "github.event.label.name == 'anka-review'" in jobs["review"]["if"]
    for job in jobs.values():
        checks = [
            step for step in job["steps"] if step.get("name") == "Check that the person may label"
        ]
        assert checks and "admin|maintain|write" in checks[0]["run"]
    assert workflow["permissions"] == {"contents": "read"}  # Each job has only what it needs.
    assert jobs["review"]["permissions"]["contents"] == "read"


def test_the_workflow_passes_only_the_repository_secrets_it_names():
    text = github_labels.workflow_text()
    assert "secrets.ANTHROPIC_API_KEY" in text and "secrets.OPENROUTER_API_KEY" in text
    assert "pull_request_target" not in text and "${{ github.event.issue.body" not in text


def test_a_file_is_written_once_and_another_file_is_kept(tmp_path):
    assert github_labels.state(tmp_path) == "none"
    written = github_labels.write(tmp_path)
    assert written == tmp_path / ".github" / "workflows" / "anka.yml"
    assert github_labels.state(tmp_path) == "same"
    assert github_labels.write(tmp_path) == written
    old = github_labels.VERSION.sub("0.1.0", github_labels.workflow_text())
    written.write_text(old, encoding="utf-8")
    assert github_labels.state(tmp_path) == "older"  # Its own file of an earlier release.
    github_labels.write(tmp_path)
    assert github_labels.state(tmp_path) == "same"
    written.write_text("name: someone else\n", encoding="utf-8")
    assert github_labels.state(tmp_path) == "other"
    with pytest.raises(ValueError, match="not Anka's"):
        github_labels.write(tmp_path)
    assert written.read_text(encoding="utf-8") == "name: someone else\n"


def test_the_console_writes_only_after_a_yes(tmp_path):
    no = Shell(tmp_path, answer=False)
    asyncio.run(labels_console.command(no, "", no._yes))
    assert (
        github_labels.state(tmp_path) == "none"
        and no.asked
        and "Nothing was written" in no.lines[0]
    )

    yes = Shell(tmp_path, answer=True)
    asyncio.run(labels_console.command(yes, "", yes._yes))
    assert github_labels.state(tmp_path) == "same"
    assert "anka" in yes.asked[0] and "anka-review" in yes.asked[0]

    again = Shell(tmp_path, answer=True)
    asyncio.run(labels_console.command(again, "", again._yes))
    assert again.asked == [] and "already" in again.lines[0]


def test_the_console_refuses_arguments(tmp_path):
    with pytest.raises(RuntimeError):
        asyncio.run(labels_console.command(Shell(tmp_path, answer=True), "now", None))


@pytest.mark.parametrize("text", ["start on issues with a label", "Etiketli sorunlarla başla"])
def test_a_plain_sentence_starts_the_label_workflow(text):
    assert pick(text) == ("github_labels", "")
    assert actions.kind_of("github_labels")[0] == actions.ASK
    assert "github_labels" in actions.ASKS_OWN
