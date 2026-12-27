# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Signing in to OpenRouter in the browser, against a stand-in that plays the browser and the service.

No real sign-in happens: the transport to openrouter.ai is replaced, and the browser's visit
to the localhost address is made here, on a real socket.
"""

import base64
import hashlib
import json
import threading
import urllib.request
from urllib.parse import parse_qs, urlsplit

import pytest

from anka.agent import mcp_oauth
from anka.agent.mcp_oauth import OAuthError
from anka.cli.credentials import CredentialManager
from anka.cli.plain_words import pick
from anka.gateway import cloud_sign_in, openrouter_sign_in

KEY = "sk-or-v1-test-0123456789abcdef"


class Transport:
    """Stands in for the HTTPS calls to openrouter.ai; records what was sent."""

    def __init__(self, status=200, answer=None):
        self.status = status
        self.answer = {"key": KEY} if answer is None else answer
        self.calls = []

    def __call__(self, request):
        self.calls.append(request)
        body = json.dumps(self.answer).encode("utf-8")
        return self.status, {}, body


def _visit_later(show_seen, query):
    """The browser: it opens the address, OpenRouter answers, and the answer arrives at localhost."""

    def visit():
        callback = show_seen["callback"]
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            opener.open(f"{callback}?{query}", timeout=5).read()
        except OSError:
            pass  # A wrong state gets a 404 here; the test checks what happened instead.

    thread = threading.Thread(target=visit, daemon=True)
    thread.start()
    return thread


def _run(monkeypatch, transport, query, store_into, *, path_override=None, timeout=10.0):
    monkeypatch.setattr(openrouter_sign_in, "_open", transport)
    monkeypatch.setattr(mcp_oauth, "SIGN_IN_SECONDS", timeout)
    seen = {}

    def show(address):
        seen["address"] = address
        parts = parse_qs(urlsplit(address).query)
        callback = parts["callback_url"][0]
        if path_override is not None:
            callback = callback.rsplit("/", 1)[0] + "/" + path_override
        seen["callback"] = callback
        _visit_later(seen, query)

    openrouter_sign_in.sign_in(show, "done", store_into.append, port=0)
    return seen


def test_address_uses_pkce_s256_and_the_providers_own_host():
    attempt = openrouter_sign_in.new_attempt()
    address = openrouter_sign_in.authorization_address("http://localhost:9/callback/x", "c1")
    parts = urlsplit(address)
    assert parts.scheme == "https" and parts.hostname == "openrouter.ai"
    query = parse_qs(parts.query)
    assert query["code_challenge_method"] == ["S256"]
    assert query["code_challenge"] == ["c1"]
    assert query["callback_url"] == ["http://localhost:9/callback/x"]
    # The challenge is the S256 digest of a verifier, with no padding.
    digest = hashlib.sha256(attempt["verifier"].encode()).digest()
    assert attempt["challenge"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert "=" not in attempt["challenge"]


def test_a_sign_in_stores_the_key_and_sends_the_code_with_the_verifier(monkeypatch):
    transport = Transport()
    stored = []
    seen = _run(monkeypatch, transport, "code=one-time-code", stored)

    assert stored == [KEY]
    assert len(transport.calls) == 1
    request = transport.calls[0]
    assert request.full_url == "https://openrouter.ai/api/v1/auth/keys"
    assert request.get_method() == "POST"
    body = json.loads(request.data)
    assert body["code"] == "one-time-code"
    assert body["code_challenge_method"] == "S256"
    # The verifier sent now is the one whose challenge the browser was shown.
    shown = parse_qs(urlsplit(seen["address"]).query)["code_challenge"][0]
    digest = hashlib.sha256(body["code_verifier"].encode()).digest()
    assert base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == shown
    # The key is never part of an address.
    assert KEY not in seen["address"] and KEY not in seen["callback"]


def test_a_wrong_state_is_not_answered_and_the_sign_in_times_out(monkeypatch):
    transport = Transport()
    stored = []
    with pytest.raises(OAuthError, match="nobody signed in"):
        _run(monkeypatch, transport, "code=forged", stored, path_override="other", timeout=1.0)
    assert stored == [] and transport.calls == []


def test_a_refusal_from_the_browser_stops_before_any_exchange(monkeypatch):
    transport = Transport()
    stored = []
    with pytest.raises(OAuthError, match="refused"):
        _run(monkeypatch, transport, "error=access_denied", stored)
    assert stored == [] and transport.calls == []


def test_a_refused_exchange_names_only_its_code_and_stores_nothing(monkeypatch):
    transport = Transport(status=401, answer={"error": "invalid_code", "key": KEY})
    stored = []
    with pytest.raises(OAuthError) as found:
        _run(monkeypatch, transport, "code=expired", stored)
    assert stored == []
    assert "HTTP 401" in str(found.value) and "invalid_code" in str(found.value)
    assert KEY not in str(found.value)


def test_a_key_that_is_not_a_key_is_refused(monkeypatch):
    transport = Transport(answer={"key": "bad key with spaces"})
    stored = []
    with pytest.raises(OAuthError):
        _run(monkeypatch, transport, "code=one", stored)
    assert stored == []


def test_no_exchange_goes_to_another_host(monkeypatch):
    transport = Transport()
    monkeypatch.setattr(openrouter_sign_in, "_open", transport)
    monkeypatch.setattr(openrouter_sign_in, "EXCHANGE_URL", "https://evil.example/api/keys")
    with pytest.raises(OAuthError, match="not OpenRouter"):
        openrouter_sign_in.exchange("code", "verifier")
    assert transport.calls == []


def test_the_key_goes_into_the_store_and_is_not_printed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", "keyring.backends.null.Keyring")
    manager = CredentialManager(config_dir=tmp_path)
    monkeypatch.setattr(openrouter_sign_in, "_open", Transport())
    monkeypatch.setattr(mcp_oauth, "SIGN_IN_SECONDS", 10.0)

    def show(address):
        assert "callback_url" in address
        callback = parse_qs(urlsplit(address).query)["callback_url"][0]
        threading.Thread(
            target=lambda: (
                urllib.request.build_opener(urllib.request.ProxyHandler({}))
                .open(f"{callback}?code=c", timeout=5)
                .read()
            ),
            daemon=True,
        ).start()

    openrouter_sign_in.sign_in(show, "done", openrouter_sign_in.key_store(manager))
    assert manager.get_key("openrouter") == KEY
    out, err = capsys.readouterr()
    assert KEY not in out + err


def test_plain_sentences_find_the_providers():
    assert pick("sign in to OpenRouter") == ("sign_in_openrouter", "")
    assert pick("log in to openrouter") == ("sign_in_openrouter", "")
    assert pick("OpenRouter'a giriş yap") == ("sign_in_openrouter", "")
    assert pick("sign in to Google Cloud") == ("cloud_help_vertex", "")
    assert pick("Google Cloud'a giriş yap") == ("cloud_help_vertex", "")
    assert pick("sign in to AWS") == ("cloud_help_bedrock", "")
    assert pick("AWS'e giriş yap") == ("cloud_help_bedrock", "")
    # A web site with a dot is still a web sign-in, not a provider.
    assert pick("sign in to openrouter.ai")[0] == "sign_in"


def test_cloud_text_names_commands_and_no_secret():
    text = cloud_sign_in.text("bedrock")
    assert "aws sso login" in text and "export-credentials" in text
    assert "YOUR_PROFILE" in text
    assert "GOOGLE" not in text
    vertex = cloud_sign_in.text("vertex")
    assert "gcloud auth login" in vertex and "GOOGLE_CLOUD_ACCESS_TOKEN" in vertex


def test_the_browser_sign_in_needs_a_terminal(monkeypatch):
    from typer.testing import CliRunner

    from anka.cli.main import app

    result = CliRunner().invoke(app, ["login", "--browser", "--provider", "openrouter"])
    assert result.exit_code != 0
    assert "terminal" in result.output
