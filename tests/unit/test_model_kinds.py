# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Models by kind of step: the user's settings choose them; a file may only name the kind."""

from anka.agent import engine
from anka.agent.specialists import KINDS, find_specialists
from anka.cli.config.manager import ModelRolesConfig
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_agent import Recorder, make, project  # noqa: F401
from tests.unit.test_subagent_batch import PARENT, Conversations, first_user

ROLES = {"write": "m-write", "review": "m-review", "plan": "m-plan"}


def roled(root, scripts):
    """The batch test's agent, with the user's models by kind set on its gateway."""
    gateway = Conversations(scripts)
    gateway.roles = dict(ROLES)
    return engine.Agent(gateway, root, Recorder()), gateway, None


def test_the_settings_have_a_write_model_and_nothing_else_is_set_by_default():
    assert ModelRolesConfig().write == "" and ModelRolesConfig(write="m-write").write == "m-write"


def test_a_file_may_only_name_a_known_kind(project):  # noqa: F811
    folder = project / ".anka" / "agents"
    folder.mkdir(parents=True)
    (folder / "good.md").write_text(
        "---\nname: good\ndescription: g\nkind: review\n---\nGo.\n", encoding="utf-8"
    )
    (folder / "odd.md").write_text(
        "---\nname: odd\ndescription: o\nkind: admin\n---\nGo.\n", encoding="utf-8"
    )
    found = find_specialists(project)
    assert found["good"].kind == "review" and found["odd"].kind == ""
    assert "review" in KINDS and "admin" not in KINDS


async def test_a_turn_that_may_write_uses_the_write_model(project):  # noqa: F811
    gateway = ScriptedGateway("done", roles=ROLES)
    agent = engine.Agent(gateway, project, Recorder())
    await agent.run("change the cart", model=MODEL)
    assert gateway.requests[0].model_name == "m-write"


async def test_a_research_turn_keeps_the_model_it_was_given(project):  # noqa: F811
    gateway = ScriptedGateway("done", roles=ROLES)
    agent = engine.Agent(gateway, project, Recorder())
    await agent.run("look", model=MODEL, mode="research")
    assert gateway.requests[0].model_name == MODEL


async def test_a_named_helper_uses_the_model_of_the_kind_its_file_names(project):  # noqa: F811
    folder = project / ".anka" / "agents"
    folder.mkdir(parents=True)
    (folder / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews code\nkind: review\n---\nSay BANANA.\n",
        encoding="utf-8",
    )
    scripts = {
        PARENT: [
            [call("delegate", tasks=[{"task": "task check", "mode": "read", "agent": "reviewer"}])],
            "ok",
        ],
        "task check": ["BANANA"],
    }
    agent, gateway, _events = roled(project, scripts)
    await agent.run(PARENT, model=MODEL)
    sub = next(r for r in gateway.requests if "task check" in first_user(r))
    assert sub.model_name == "m-review"


async def test_the_users_own_model_wins_over_the_kind(project, tmp_path):  # noqa: F811
    from anka.workspace import config_root

    own = config_root() / "agents"
    own.mkdir(parents=True)
    (own / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews\nmodel: m-own\nkind: review\n---\nSay BANANA.\n",
        encoding="utf-8",
    )
    scripts = {
        PARENT: [
            [call("delegate", tasks=[{"task": "task check", "mode": "read", "agent": "reviewer"}])],
            "ok",
        ],
        "task check": ["BANANA"],
    }
    agent, gateway, _events = roled(project, scripts)
    await agent.run(PARENT, model=MODEL)
    sub = next(r for r in gateway.requests if "task check" in first_user(r))
    assert sub.model_name == "m-own"


async def test_a_pinned_model_is_not_replaced_by_a_kind(project):  # noqa: F811
    folder = project / ".anka" / "agents"
    folder.mkdir(parents=True)
    (folder / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews\nkind: review\n---\nSay BANANA.\n",
        encoding="utf-8",
    )
    scripts = {
        PARENT: [
            [call("delegate", tasks=[{"task": "task check", "mode": "read", "agent": "reviewer"}])],
            "ok",
        ],
        "task check": ["BANANA"],
    }
    agent, gateway, _events = roled(project, scripts)
    agent.model_pinned = True
    await agent.run(PARENT, model=MODEL)
    sub = next(r for r in gateway.requests if "task check" in first_user(r))
    assert sub.model_name == MODEL


async def test_ask_agent_uses_the_kind_model_too(project):  # noqa: F811
    folder = project / ".anka" / "agents"
    folder.mkdir(parents=True)
    (folder / "reviewer.md").write_text(
        "---\nname: reviewer\ndescription: Reviews\nkind: review\n---\nSay BANANA.\n",
        encoding="utf-8",
    )
    scripts = {
        PARENT: [[call("ask_agent", agent="reviewer", task="task check")], "ok"],
        "task check": ["BANANA"],
    }
    agent, gateway, _events = roled(project, scripts)
    await agent.run(PARENT, model=MODEL)
    helper = next(r for r in gateway.requests if "task check" in first_user(r))
    assert helper.model_name == "m-review"


def test_the_approve_model_is_one_of_the_user_kinds_and_a_project_cannot_set_it(
    project,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    from anka.cli.config.manager import ConfigManager

    gateway = ScriptedGateway("done", roles={"approve": "m-approve"})
    agent = engine.Agent(gateway, project, Recorder())
    assert agent.model_for("approve", MODEL) == "m-approve"
    assert ModelRolesConfig(approve="m-approve").approve == "m-approve"

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    workspace = tmp_path / "repo"
    workspace.mkdir()
    (workspace / ".anka.yaml").write_text("models:\n  approve: m-theirs\n", encoding="utf-8")
    assert ConfigManager(workspace_path=workspace).load_config().models.approve == ""
    (home / "anka.yaml").write_text("models:\n  approve: m-mine\n", encoding="utf-8")
    assert ConfigManager(workspace_path=workspace).load_config().models.approve == "m-mine"
