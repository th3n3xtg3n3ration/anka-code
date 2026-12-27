# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The known smart home, mail and document servers: a sentence connects them, an address is asked for."""

from pathlib import Path

import pytest

from anka.agent import mcp_known
from anka.cli import mcp_console, plain_words


def test_the_smart_home_takes_the_users_own_address_and_the_makers_path(tmp_path: Path):
    draft = mcp_console.parse("homeassistant http://homeassistant.local:8123", tmp_path)
    assert draft.name == "homeassistant"
    assert draft.url == "http://homeassistant.local:8123/api/mcp"
    assert not draft.reads  # Every action asks: no tool of it runs without a yes.


def test_the_smart_home_keeps_an_address_that_already_has_the_path(tmp_path: Path):
    draft = mcp_console.parse("homeassistant https://ha.example.net/api/mcp", tmp_path)
    assert draft.url == "https://ha.example.net/api/mcp"


@pytest.mark.parametrize("text", ["homeassistant", "homeassistant ~/ha", "homeassistant a b"])
def test_the_smart_home_without_one_web_address_is_refused(tmp_path: Path, text: str):
    with pytest.raises(RuntimeError):
        mcp_console.parse(text, tmp_path)


def test_mail_and_documents_are_the_makers_own_addresses(tmp_path: Path):
    assert mcp_console.parse("gmail", tmp_path).url == "https://gmailmcp.googleapis.com/mcp/v1"
    assert mcp_console.parse("gdrive", tmp_path).url == "https://drivemcp.googleapis.com/mcp/v1"


def test_every_known_entry_names_its_maker():
    for entry in mcp_known.KNOWN:
        assert entry.maker, entry.name


@pytest.mark.parametrize(
    "sentence, expected",
    [
        ("connect my smart home", ("mcp_add", "homeassistant")),
        (
            "connect my smart home http://homeassistant.local:8123",
            ("mcp_add", "homeassistant http://homeassistant.local:8123"),
        ),
        ("akıllı evimi bağla", ("mcp_add", "homeassistant")),
        ("connect my mail", ("mcp_add", "gmail")),
        ("e-postamı bağla", ("mcp_add", "gmail")),
        ("connect my documents", ("mcp_add", "gdrive")),
    ],
)
def test_plain_sentences_connect_the_known_servers(sentence, expected):
    assert plain_words.pick(sentence) == expected


@pytest.mark.parametrize("sentence", ["check my add-ons", "eklentilerimi denetle"])
def test_plain_sentences_check_the_add_ons_after_a_yes(sentence):
    assert plain_words.pick(sentence) == ("packages", "")
