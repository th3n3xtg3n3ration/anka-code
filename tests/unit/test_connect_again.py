# ruff: noqa: F811
# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""An old plain-http server on the user's network: refused with one plain sentence that says what to do;
"connect NAME again" asks the one question and then it works."""

from types import SimpleNamespace

import pytest

from anka.agent.mcp import McpHub
from anka.cli import mcp_console, plain_words
from anka.cli.config.manager import McpServerConfig
from tests.unit.test_mcp_http import server  # noqa: F401


async def test_an_old_plain_http_server_is_refused_with_what_to_do(tmp_path):
    hub = McpHub({"office": McpServerConfig(url="http://192.168.1.20:8123/mcp")}, tmp_path)
    problems = await hub.start()
    await hub.close()
    text = " ".join(str(p) for p in problems)
    assert "connect office again, and answer the question" in text


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("connect office again", ("mcp_add", "again office")),
        ("office yeniden bağla", ("mcp_add", "again office")),
    ],
)
def test_the_sentence_that_answers_the_question_is_routed(sentence, expected):
    assert plain_words.pick(sentence) == expected


async def test_a_public_server_is_not_connected_again_over_plain_http():
    shell = SimpleNamespace(
        cfg=SimpleNamespace(mcp_servers={"web": McpServerConfig(url="http://8.8.8.8/mcp")})
    )
    with pytest.raises(RuntimeError, match="nothing to answer"):
        await mcp_console._again(shell, "web")


async def test_a_missing_server_is_said_so():
    shell = SimpleNamespace(cfg=SimpleNamespace(mcp_servers={}))
    with pytest.raises(RuntimeError, match="No server named"):
        await mcp_console._again(shell, "nobody")


class _Hub:
    def __init__(self):
        self.added = []

    def server(self, name):
        return None

    async def drop(self, name):
        return None

    async def add(self, name, config):
        self.added.append((name, config))
        return SimpleNamespace(name=name, running=False, error="", error_shown="", tools=[])


async def test_connecting_again_keeps_one_block_for_the_name(tmp_path, monkeypatch):
    from rich.console import Console

    path = tmp_path / "anka.yaml"
    path.write_text(
        "mcp_servers:\n  office:\n    url: http://192.168.1.20:8123/mcp\n", encoding="utf-8"
    )
    hub = _Hub()
    shell = SimpleNamespace(
        cfg=SimpleNamespace(
            mcp_servers={"office": McpServerConfig(url="http://192.168.1.20:8123/mcp")}
        ),
        config_mgr=SimpleNamespace(global_config_path=path),
        mcp=hub,
        root_path=tmp_path,
        console=Console(file=open(tmp_path / "out.txt", "w", encoding="utf-8"), width=120),
        _reload_settings=lambda key: None,
    )

    async def yes(shell, question, lines):
        return True

    monkeypatch.setattr(mcp_console, "_yes", yes)
    await mcp_console._again(shell, "office")
    text = path.read_text(encoding="utf-8")
    assert text.count("office:") == 1, text
    assert "plain_home: true" in text
    assert hub.added and hub.added[0][0] == "office"
