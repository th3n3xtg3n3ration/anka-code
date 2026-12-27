# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Model choice over ACP: the config option of category model, as the protocol names it."""

import pytest

from anka.cli import acp

# ruff: noqa: F811
# The project fixture is the one of test_acp: it is taken over on purpose.
from tests.unit.test_acp import MODEL, Editor

# The project fixture of test_acp is used here as it is.
pytest_plugins = ["tests.unit.test_acp"]

LISTED = [{"id": "alpha/one"}, {"id": "beta/two"}, {"id": "not a model id!"}]


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setattr(acp, "model_entries", lambda credentials: list(LISTED))
    return LISTED


@pytest.fixture
async def editors():
    made = []

    def make(*replies):
        made.append(Editor(*replies))
        return made[-1]

    yield make
    for editor in made:
        await editor.close()


def option_of(result):
    (option,) = result["configOptions"]
    return option


async def test_a_new_session_offers_the_listed_models(project, editors, listed):
    editor = editors()
    await editor.request("initialize", protocolVersion=1, clientCapabilities={})
    created = (await editor.request("session/new", cwd=str(project), mcpServers=[]))["result"]
    option = option_of(created)
    assert option["id"] == "model" and option["category"] == "model" and option["type"] == "select"
    values = [item["value"] for item in option["options"]]
    # The bad id is not offered; the default is added when the list does not hold it.
    assert values == ["alpha/one", "beta/two", MODEL]
    assert option["currentValue"] == MODEL
    assert created["sessionId"]


async def test_no_list_means_no_option_and_the_same_answer_as_before(project, editors, monkeypatch):
    monkeypatch.setattr(acp, "model_entries", lambda credentials: [])
    editor = editors()
    await editor.request("initialize", protocolVersion=1, clientCapabilities={})
    created = (await editor.request("session/new", cwd=str(project), mcpServers=[]))["result"]
    assert "configOptions" not in created
    assert set(created) == {"sessionId", "modes"}


async def test_a_picked_model_is_used_by_the_next_prompt_without_meta(project, editors, listed):
    editor = editors()
    session = await editor.start(project)
    picked = await editor.request(
        "session/set_config_option", sessionId=session, configId="model", value="beta/two"
    )
    assert option_of(picked["result"])["currentValue"] == "beta/two"
    await editor.answer(editor.prompt(session, "say hi"))
    assert editor.gateway.requests[-1].model_name == "beta/two"


async def test_a_model_outside_the_list_and_other_settings_are_refused(project, editors, listed):
    editor = editors()
    session = await editor.start(project)
    unknown = await editor.request(
        "session/set_config_option", sessionId=session, configId="model", value="gamma/three"
    )
    assert unknown["error"]["code"] == -32602
    hostile = await editor.request(
        "session/set_config_option", sessionId=session, configId="model", value="x; rm -rf /"
    )
    assert hostile["error"]["code"] == -32602
    other = await editor.request(
        "session/set_config_option", sessionId=session, configId="mode", value="auto"
    )
    assert other["error"]["code"] == -32602
    not_text = await editor.request(
        "session/set_config_option", sessionId=session, configId="model", value=["alpha/one"]
    )
    assert not_text["error"]["code"] == -32602
    # Nothing was picked: the next prompt still uses the default.
    await editor.answer(editor.prompt(session, "say hi"))
    assert editor.gateway.requests[-1].model_name == MODEL


async def test_the_window_choice_of_a_prompt_still_wins(project, editors, listed):
    editor = editors()
    session = await editor.start(project)
    await editor.request(
        "session/set_config_option", sessionId=session, configId="model", value="beta/two"
    )
    number = editor.ask(
        "session/prompt",
        sessionId=session,
        prompt=[{"type": "text", "text": "say hi"}],
        _meta={"model": "alpha/one"},
    )
    await editor.answer(number)
    assert editor.gateway.requests[-1].model_name == "alpha/one"


async def test_the_editor_gets_what_the_schema_asks_for(project, editors, listed):
    # JetBrains and other editors read these fields; the schema names them as required.
    editor = editors()
    initialized = (await editor.request("initialize", protocolVersion=1, clientCapabilities={}))[
        "result"
    ]
    assert initialized["protocolVersion"] == 1
    assert "agentCapabilities" in initialized and "authMethods" in initialized
    created = (await editor.request("session/new", cwd=str(project), mcpServers=[]))["result"]
    assert created["sessionId"] and created["modes"]["currentModeId"]


def test_a_new_file_is_a_diff_with_no_old_text_and_an_absolute_path(tmp_path):
    from anka.execution.changes import FileChange

    events = acp.EditorEvents.__new__(acp.EditorEvents)
    events.root = tmp_path
    diff = events._diff(FileChange("new.py", None, b"x = 1\n", 0o644))
    assert diff == {
        "type": "diff",
        "path": str(tmp_path / "new.py"),
        "oldText": None,
        "newText": "x = 1\n",
    }


async def test_the_option_has_the_field_names_of_the_schema_v1(project, editors, listed):
    # agentclientprotocol/schema/v1/schema.json: SessionConfigOption (type is the discriminator),
    # SessionConfigSelectOption, SetSessionConfigOptionRequest (sessionId, configId, value).
    editor = editors()
    session = await editor.start(project)
    option = option_of(
        (
            await editor.request(
                "session/set_config_option", sessionId=session, configId="model", value="beta/two"
            )
        )["result"]
    )
    assert set(option) == {"id", "name", "category", "type", "currentValue", "options"}
    assert option["type"] == "select" and option["category"] == "model"
    assert set(option["options"][0]) == {"value", "name"}
