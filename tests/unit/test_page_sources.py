# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""An answer's page keeps the files it was made from; a change to one of them is seen again."""

import hashlib
import subprocess
from pathlib import Path

import pytest

from anka.agent import Agent, AgentEvents, answer_page
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, ScriptedGateway, call

PAGE = "```anka-page\n<button>Count</button>\n```"


class Quiet(AgentEvents):
    async def approve(self, request):
        raise AssertionError("nothing here needs a yes")


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
    (root / "other.py").write_text("x = 1\n", encoding="utf-8")
    (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    return root


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def answer_of(agent):
    return next(m for m in reversed(agent.messages) if m.role is MessageRole.ASSISTANT)


async def test_a_page_keeps_the_fingerprint_of_the_file_it_read(project):
    gateway = ScriptedGateway(call("read_file", path="cart.py"), f"Here.\n{PAGE}")
    agent = Agent(gateway, project, Quiet())
    await agent.run("make a small page of the total", model=MODEL)
    assert answer_of(agent).metadata["sources"] == {"cart.py": fingerprint(project / "cart.py")}


async def test_a_file_the_turn_did_not_read_is_not_kept(project):
    gateway = ScriptedGateway(call("read_file", path="cart.py"), f"Here.\n{PAGE}")
    agent = Agent(gateway, project, Quiet())
    await agent.run("make a small page", model=MODEL)
    assert "other.py" not in answer_of(agent).metadata["sources"]


async def test_a_secret_file_is_never_kept(project):
    gateway = ScriptedGateway(call("read_file", path=".env"), f"Here.\n{PAGE}")
    agent = Agent(gateway, project, Quiet())
    await agent.run("make a small page", model=MODEL)
    assert (
        "sources" not in answer_of(agent).metadata
        or ".env" not in answer_of(agent).metadata["sources"]
    )


async def test_an_answer_without_a_page_keeps_no_sources(project):
    gateway = ScriptedGateway(call("read_file", path="cart.py"), "It returns 0.")
    agent = Agent(gateway, project, Quiet())
    await agent.run("what does total do?", model=MODEL)
    assert "sources" not in answer_of(agent).metadata


def test_a_changed_file_is_seen_and_an_unchanged_one_is_not(project):
    sources = {
        "cart.py": fingerprint(project / "cart.py"),
        "other.py": fingerprint(project / "other.py"),
    }
    assert answer_page.changed_since(project, sources) == []
    (project / "cart.py").write_text("def total(items):\n    return sum(items)\n", encoding="utf-8")
    assert answer_page.changed_since(project, sources) == ["cart.py"]


def test_a_deleted_file_counts_as_changed_and_paths_outside_the_project_never_do_anything(project):
    sources = {"gone.py": "0" * 64, "../outside.py": "0" * 64, "/etc/hosts": "0" * 64}
    assert answer_page.changed_since(project, sources) == ["gone.py", "../outside.py", "/etc/hosts"]


def test_the_page_key_is_the_same_for_the_same_page():
    assert answer_page.page_key("<b>x</b>") == answer_page.page_key("<b>x</b>")
    assert len(answer_page.page_key("<b>x</b>")) == 16


def test_draw_the_page_again_is_said_in_english_and_turkish():
    from anka.cli import plain_words

    assert plain_words.pick("draw the page again") == ("page", "again")
    assert plain_words.pick("sayfayı yeniden çiz") == ("page", "again")
    assert plain_words.pick("show the page again") == ("page", "")
