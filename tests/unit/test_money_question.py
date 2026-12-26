# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The question about money names the model that really runs: a helper's own, a step agent's."""

import asyncio

import pytest

from anka.agent import recipes, trust
from anka.cli import helper_console
from anka.cli import recipe as recipe_cli
from anka.workspace import config_root
from tests.unit.test_helper_run import Screen, console_shell


class Gateway:
    """Ollama models are local and free; every other model is a paid one."""

    def resolve_provider_for_model(self, model):
        return "ollama" if model.startswith("ollama/") else "openrouter"


PAID = "paid/model-x"
FREE = "ollama/gemma3:4b"
AGENT = "---\nname: {name}\ndescription: Reads the project\n{model}---\nYou read and say.\n"


@pytest.fixture
def root(tmp_path, monkeypatch):
    folder = tmp_path / "project"
    folder.mkdir()
    monkeypatch.setattr(trust, "allowed", lambda _root: True)
    return folder


def own_agent(name, model=""):
    folder = config_root() / "agents"
    folder.mkdir(parents=True, exist_ok=True)
    line = f"model: {model}\n" if model else ""
    (folder / f"{name}.md").write_text(AGENT.format(name=name, model=line), encoding="utf-8")


def test_a_goal_names_money_only_for_a_paid_model_that_runs(root):
    own_agent("plain")
    shell = console_shell(root, Gateway(), Screen(), yes=False)
    shell.gateway = Gateway()
    shell._model_name = lambda: FREE
    asyncio.run(helper_console.command(shell, "plain goal Keep the docs"))
    assert shell.asked and "USD" not in shell.asked[0]


def test_a_goal_names_money_when_the_helpers_own_model_is_paid(root):
    own_agent("paid", PAID)
    shell = console_shell(root, Gateway(), Screen(), yes=False)
    shell.gateway = Gateway()
    shell._model_name = lambda: FREE
    asyncio.run(helper_console.command(shell, "paid goal Keep the docs"))
    assert shell.asked and "USD" in shell.asked[0]


def test_a_task_names_money_when_the_helpers_own_model_is_paid(root):
    own_agent("paid", PAID)
    shell = console_shell(root, Gateway(), Screen(), yes=False)
    shell.gateway = Gateway()
    shell._model_name = lambda: FREE
    asyncio.run(helper_console.command(shell, "paid Check calc.py"))
    assert shell.asked and "USD" in shell.asked[0]


def test_a_recipe_counts_a_paid_step_agent_even_with_a_free_console_model(root):
    own_agent("paid", PAID)
    own_agent("plain")
    text = "description: Check\n\n## 1. Read\nagent: paid\n\nRead calc.py.\n"
    recipe = recipes.parse(text, "check", own=False)
    assert recipe_cli.recipe_money(Gateway(), recipe, FREE, root) is True


def test_a_recipe_of_free_agents_names_no_money(root):
    own_agent("plain")
    text = "description: Check\n\n## 1. Read\nagent: plain\n\nRead calc.py.\n"
    recipe = recipes.parse(text, "check", own=False)
    assert recipe_cli.recipe_money(Gateway(), recipe, FREE, root) is False
    assert recipe_cli.recipe_money(Gateway(), recipe, PAID, root) is True
