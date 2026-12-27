# ruff: noqa: F811
# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Plain http only for an address on the user's own network, after one question, and only for Home Assistant."""

import pytest

from anka.agent import mcp_oauth
from anka.agent.mcp import McpHub
from anka.agent.mcp_oauth import OAuthError, check_address, private_host
from anka.cli import mcp_console
from anka.cli.config.manager import McpServerConfig
from tests.unit.test_mcp_http import server  # noqa: F401


@pytest.fixture
def resolver(monkeypatch):
    """A stand-in resolver: names listed here resolve to the addresses given, nothing else is asked."""
    table = {}

    def fake(host):
        return [__import__("ipaddress").ip_address(a) for a in table.get(host, [])]

    monkeypatch.setattr(mcp_oauth, "_addresses", fake)
    return table


def test_a_local_name_and_a_private_address_are_the_users_network(resolver):
    assert private_host("http://homeassistant.local:8123/api/mcp")
    assert private_host("http://192.168.1.20:8123/api/mcp")
    assert private_host("http://127.0.0.1:8123/api/mcp")


def test_a_public_address_is_not_the_users_network(resolver):
    assert not private_host("http://8.8.8.8:8123/api/mcp")
    assert not private_host("https://example.com/mcp")


def test_a_name_counts_only_when_every_address_it_resolves_to_is_private(resolver):
    resolver["ha.lan.test"] = ["10.0.0.5"]
    resolver["mixed.test"] = ["10.0.0.5", "8.8.8.8"]
    assert private_host("http://ha.lan.test:8123/api/mcp")
    assert not private_host("http://mixed.test:8123/api/mcp")


def test_plain_http_is_allowed_only_with_the_users_yes(resolver):
    url = "http://192.168.1.20:8123/api/mcp"
    assert check_address(url, "server", local=True, plain_ok=True) == url
    with pytest.raises(OAuthError):
        check_address(url, "server", local=True)  # No yes, no plain http.
    with pytest.raises(OAuthError):
        check_address("http://8.8.8.8/mcp", "server", local=True, plain_ok=True)


def test_home_assistant_takes_a_plain_private_address_and_the_question_says_so(resolver):
    draft = mcp_console.parse("homeassistant http://homeassistant.local:8123", None)
    assert draft.url == "http://homeassistant.local:8123/api/mcp" and draft.plain_home
    assert draft.settings()["plain_home"] is True
    lines = " ".join(mcp_console._shown(draft, None))
    assert "not encrypted" in lines


def test_a_public_address_is_refused_even_when_written_as_plain_http(resolver):
    with pytest.raises(RuntimeError, match="own network"):
        mcp_console.parse("homeassistant http://8.8.8.8:8123", None)


def test_the_https_address_needs_no_plain_yes(resolver):
    draft = mcp_console.parse("homeassistant https://ha.example.org", None)
    assert not draft.plain_home


async def test_a_plain_http_server_that_was_not_allowed_is_not_reached(tmp_path):
    hub = McpHub({"ha": McpServerConfig(url="http://192.168.1.20:8123/mcp")}, tmp_path)
    problems = await hub.start()
    assert problems and "plain http" in " ".join(str(p) for p in problems)
    await hub.close()


async def test_a_local_stand_in_server_is_reached_with_the_bearer_and_no_redirect(
    server, tmp_path, monkeypatch
):
    monkeypatch.setenv("HA_TOKEN", "t9")
    config = McpServerConfig(
        url=server.url, headers={"Authorization": "Bearer ${HA_TOKEN}"}, plain_home=True
    )
    hub = McpHub({"ha": config}, tmp_path)
    assert await hub.start() == []
    await hub.close()
    assert all(headers["Authorization"] == "Bearer t9" for _method, headers in server.seen)


async def test_a_file_that_says_plain_home_for_a_public_address_is_still_refused(
    tmp_path, monkeypatch
):
    """The setting alone is no yes: where the address leads is looked at again when connecting."""
    from ipaddress import ip_address

    monkeypatch.setattr(mcp_oauth, "_addresses", lambda host: [ip_address("8.8.8.8")])
    config = McpServerConfig(url="http://home.example/api/mcp", plain_home=True)
    hub = McpHub({"ha": config}, tmp_path)
    problems = await hub.start()
    await hub.close()
    assert "plain http" in " ".join(str(problem) for problem in problems)
