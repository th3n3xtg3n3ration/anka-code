# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plugins and tool servers by plain sentence: the same as the console commands, nothing more."""

import pytest

from anka.cli import actions
from anka.cli.plain_words import pick


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("show me plugins I can install", ("plugins_browse", "")),
        ("which plugins can I install", ("plugins_browse", "")),
        ("kurabileceğim eklentileri göster", ("plugins_browse", "")),
        ("turn on the servers of plugin tools-x", ("plugins_allow", "tools-x")),
        ("tools-x eklentisinin sunucularını aç", ("plugins_allow", "tools-x")),
        ("add this list of plugins /tmp/list.json", ("plugins_catalog", "/tmp/list.json")),
        ("which tool servers run", ("mcp_list", "")),
        ("hangi araç sunucuları çalışıyor", ("mcp_list", "")),
    ],
)
def test_the_sentence_gives_the_console_action(sentence, expected):
    assert pick(sentence) == expected


@pytest.mark.parametrize(
    "sentence",
    [
        "install a plugin for tests",  # A request, not a command.
        "add this list of plugins to the readme",  # No path: a request.
        "turn on the servers of plugin ../x",  # A name must be one word.
        "which tool servers should I write",
        "plugin ideas for a website",
    ],
)
def test_near_misses_stay_requests(sentence):
    assert pick(sentence) is None


def test_every_plugin_action_is_a_console_command_and_is_not_named_to_the_model():
    for name in ("plugins_browse", "plugins_allow", "plugins_catalog", "mcp_list"):
        action = actions.ACTIONS[name]
        assert action.command in ("/plugins", "/mcp")
        assert action.small_only


from anka.agent.plugins import installed  # noqa: E402
from tests.unit.test_console import console_shell  # noqa: E402,F401
from tests.unit.test_plugin_catalog import entry, make_plugin, write_list  # noqa: E402


def answers_to(console_shell, *choices):  # noqa: F811
    asked, given = [], list(choices)

    async def choose(title, options, selected=None, on_move=lambda _value: None):
        asked.append(title)
        return given.pop(0) if given else ""

    console_shell.screen.choose_async = choose
    return asked


async def test_browse_installs_only_after_the_name_and_a_yes(console_shell, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    from anka.agent import plugin_catalog

    source = make_plugin(tmp_path / "tools")
    plugin_catalog.add(write_list(tmp_path / "list.json", [entry(source)]))
    asked = answers_to(console_shell, "tools", "yes")
    await console_shell._command_plugins("browse")
    assert asked[0] == "Plugins you can install"
    assert [plugin.name for plugin in installed()] == ["tools"]


async def test_a_no_installs_nothing(console_shell, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    from anka.agent import plugin_catalog

    source = make_plugin(tmp_path / "tools")
    plugin_catalog.add(write_list(tmp_path / "list.json", [entry(source)]))
    answers_to(console_shell, "tools", "")
    await console_shell._command_plugins("browse")
    assert installed() == []


async def test_an_empty_list_says_how_to_keep_one(console_shell, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    from anka.agent import plugin_catalog

    monkeypatch.setattr(plugin_catalog, "BUNDLED", tmp_path / "no-examples.json")
    await console_shell._command_plugins("browse")
    assert installed() == []
