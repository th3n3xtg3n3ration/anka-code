# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The sign-in settings of anka.yaml: issuer, resource and redirect port, against the stand-in."""

import socket

import pytest
from pydantic import ValidationError

from anka.agent import mcp_oauth
from anka.agent.mcp_oauth import OAuthError, login
from anka.cli.config.manager import McpServerConfig
from tests.unit.test_mcp_oauth import browse, start

OTHER = "https://other.example/auth"


@pytest.fixture
def fake():
    service = start()
    yield service
    service.shutdown()
    service.server_close()


@pytest.fixture(autouse=True)
def short_wait(monkeypatch):
    monkeypatch.setattr(mcp_oauth, "SIGN_IN_SECONDS", 10)


def sign_in(fake, **settings):
    login(McpServerConfig(url=fake.mcp_url, **settings), browse, "Go back")


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_both_named_skips_the_servers_own_notes(fake, monkeypatch):
    def no_notes(*_args):
        raise AssertionError("the server's own notes must not be read")

    monkeypatch.setattr(mcp_oauth, "_resource_metadata", no_notes)
    monkeypatch.setattr(mcp_oauth, "_probe", no_notes)
    sign_in(fake, issuer=fake.issuer, resource=fake.mcp_url)
    assert fake.asked["resource"] == fake.mcp_url and fake.forms[-1]["resource"] == fake.mcp_url


def test_the_issuer_must_be_one_the_server_names(fake):
    fake.resource["authorization_servers"] = [OTHER]
    with pytest.raises(OAuthError, match="does not name the sign-in service"):
        sign_in(fake, issuer=fake.issuer)
    assert fake.asked is None and fake.forms == []


def test_the_named_issuer_is_taken_from_a_list_of_several(fake):
    fake.resource["authorization_servers"] = [OTHER, fake.issuer]
    sign_in(fake, issuer=fake.issuer)
    assert fake.forms[-1]["client_id"] == "made-up"
    assert fake.registered is not None


@pytest.mark.parametrize("both", [False, True])
def test_a_resource_that_does_not_cover_the_server_is_refused(fake, both):
    settings = {"resource": "https://other.example/mcp"}
    if both:
        settings["issuer"] = fake.issuer
    with pytest.raises(OAuthError, match="does not cover"):
        sign_in(fake, **settings)
    assert fake.asked is None and fake.forms == []


def test_a_wider_resource_named_in_settings_is_used(fake):
    fake.resource["resource"] = fake.url
    sign_in(fake, resource=fake.url)
    assert fake.asked["resource"] == fake.url


@pytest.mark.parametrize("issuer", ["http://other.example/auth"])
def test_an_issuer_off_https_is_refused_before_anything_is_sent(fake, issuer):
    with pytest.raises(OAuthError, match="must use https"):
        sign_in(fake, issuer=issuer, resource=fake.mcp_url)
    assert fake.asked is None and fake.seen == []


def test_a_fixed_redirect_port_is_the_one_the_service_is_told(fake):
    port = free_port()
    sign_in(fake, redirect_port=port)
    assert fake.asked["redirect_uri"] == f"http://127.0.0.1:{port}/callback"
    assert fake.registered["redirect_uris"] == [f"http://127.0.0.1:{port}/callback"]


def test_a_busy_redirect_port_is_named_and_nothing_is_sent(fake):
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen(1)
        with pytest.raises(OAuthError, match="port .* is in use"):
            sign_in(fake, redirect_port=busy.getsockname()[1])
    assert fake.asked is None


@pytest.mark.parametrize(
    "settings",
    [
        {"redirect_port": 80},
        {"redirect_port": 70000},
        {"redirect_port": -1},
        {"issuer": "ftp://a.example"},
        {"resource": "javascript:alert(1)"},
    ],
)
def test_bad_sign_in_settings_do_not_load(settings):
    with pytest.raises(ValidationError):
        McpServerConfig(url="https://a.example/mcp", **settings)


def test_the_defaults_keep_the_old_sign_in():
    config = McpServerConfig(url="https://a.example/mcp")
    assert (config.issuer, config.resource, config.redirect_port) == ("", "", 0)
