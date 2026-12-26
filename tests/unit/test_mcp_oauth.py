# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Signing in to MCP servers, against a local service that plays both sides."""

import base64
import hashlib
import importlib
import json
import os
import stat
import threading
import urllib.error
import urllib.request
from dataclasses import replace
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from typer.testing import CliRunner

from anka.agent import mcp_oauth
from anka.agent.mcp import McpHub
from anka.agent.mcp_oauth import OAuthError, SignIn, check_address, login, logout, token_for
from anka.cli.config.manager import McpServerConfig
from anka.workspace import config_root

SCOPE = "read"


class Service(BaseHTTPRequestHandler):
    """An MCP server under /mcp, and the sign-in service it trusts under /auth."""

    def log_message(self, *_args):
        pass

    def send(self, status, document=None, **headers):
        body = json.dumps(document).encode() if document is not None else b""
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        fake, path = self.server, urlsplit(self.path).path
        fake.seen.append((path, dict(self.headers)))
        if path == "/.well-known/oauth-protected-resource/mcp":
            self.send(200, {**fake.resource})
        elif path == "/.well-known/oauth-authorization-server/auth":
            self.send(200, {**fake.metadata})
        elif path == "/auth/authorize":
            query = {
                name: values[0] for name, values in parse_qs(urlsplit(self.path).query).items()
            }
            fake.asked = query
            answer = {"code": "code-1", "state": query["state"], "iss": fake.issuer, **fake.answer}
            answer = {name: value for name, value in answer.items() if value is not None}
            self.send(302, Location=f"{query['redirect_uri']}?{urlencode(answer)}")
        else:
            self.send(404)

    def do_POST(self):
        fake, path = self.server, urlsplit(self.path).path
        body = self.rfile.read(int(self.headers["Content-Length"]))
        fake.seen.append((path, dict(self.headers)))
        if path == "/mcp":
            self.mcp(json.loads(body))
        elif path == "/auth/register":
            fake.registered = json.loads(body)
            self.send(201, {"client_id": "made-up", **fake.registration})
        elif path == "/auth/token":
            self.token({name: values[0] for name, values in parse_qs(body.decode()).items()})
        else:
            self.send(404)

    def token(self, form):
        fake = self.server
        fake.forms.append(form)
        if fake.token_error:
            self.send(*fake.token_error)
            return
        if form["grant_type"] == "authorization_code":
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
            good = form["code"] == "code-1" and challenge == fake.asked["code_challenge"]
            good = good and form["redirect_uri"] == fake.asked["redirect_uri"]
        else:
            good = form["refresh_token"] == fake.refresh
        if not good:
            self.send(400, {"error": "invalid_grant"})
            return
        fake.count += 1
        fake.access, fake.refresh = f"access-{fake.count}", f"refresh-{fake.count}"
        tokens = {"access_token": fake.access, "refresh_token": fake.refresh}
        self.send(200, {**tokens, "token_type": "Bearer", "expires_in": fake.lifetime})

    def mcp(self, message):
        fake = self.server
        if fake.mcp_status != 200:
            self.send(fake.mcp_status, **fake.mcp_headers)
        elif self.headers.get("Authorization") not in {f"Bearer {fake.access}", "Bearer own"}:
            named = f'resource_metadata="{fake.url}/.well-known/oauth-protected-resource/mcp"'
            named = f'Basic realm="x", Bearer {named}, scope="{SCOPE}"' if fake.names else "Bearer"
            self.send(401, WWW_Authenticate=named)
        elif message.get("id") is None:
            self.send(202)
        else:
            result = {"tools": [{"name": "echo"}]} if message["method"] == "tools/list" else {}
            self.send(200, {"jsonrpc": "2.0", "id": message["id"], "result": result})


def start():
    fake = ThreadingHTTPServer(("127.0.0.1", 0), Service)
    fake.daemon_threads = True
    fake.url = f"http://127.0.0.1:{fake.server_port}"
    fake.mcp_url, fake.issuer = f"{fake.url}/mcp", f"{fake.url}/auth"
    fake.seen, fake.forms, fake.answer, fake.registration = [], [], {}, {}
    fake.asked, fake.registered, fake.token_error = None, None, None
    fake.count, fake.lifetime, fake.access, fake.refresh = 0, 3600, "none", "none"
    fake.mcp_status, fake.mcp_headers, fake.names = 200, {}, True
    fake.resource = {"resource": fake.mcp_url, "authorization_servers": [fake.issuer]}
    fake.metadata = {
        "issuer": fake.issuer,
        "authorization_endpoint": f"{fake.issuer}/authorize",
        "token_endpoint": f"{fake.issuer}/token",
        "registration_endpoint": f"{fake.issuer}/register",
        "code_challenge_methods_supported": ["S256"],
        "authorization_response_iss_parameter_supported": True,
    }
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    return fake


@pytest.fixture
def fake():
    fake = start()
    yield fake
    fake.shutdown()
    fake.server_close()


@pytest.fixture(autouse=True)
def short_wait(monkeypatch):
    monkeypatch.setattr(mcp_oauth, "SIGN_IN_SECONDS", 10)


def browse(address):
    """What the browser does: follow the service back to Anka."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(address, timeout=10) as page:
        assert page.read() == b"Go back"


def sign_in(fake, show=browse, **settings):
    login(McpServerConfig(url=fake.mcp_url, **settings), show, "Go back")


def hub_for(fake, tmp_path, **headers):
    return McpHub({"web": McpServerConfig(url=fake.mcp_url, headers=headers)}, tmp_path)


async def test_signing_in_and_using_it(fake, tmp_path):
    hub = hub_for(fake, tmp_path)
    [problem] = await hub.start()
    assert "`anka mcp login web`" in problem and fake.asked is None
    await hub.close()

    sign_in(fake)
    asked, [form] = fake.asked, fake.forms
    assert asked["resource"] == form["resource"] == fake.mcp_url
    assert asked["code_challenge_method"] == "S256" and asked["scope"] == SCOPE
    assert asked["client_id"] == form["client_id"] == "made-up"
    assert fake.registered["redirect_uris"] == [asked["redirect_uri"]]
    assert urlsplit(asked["redirect_uri"]).hostname == "127.0.0.1"
    assert fake.registered["application_type"] == "native"

    hub = hub_for(fake, tmp_path)
    assert await hub.start() == [] and hub.find("mcp__web__echo") is not None
    await hub.close()
    assert logout(fake.mcp_url) and not logout(fake.mcp_url)
    assert token_for(fake.mcp_url) == ""


def test_what_is_kept_is_private_and_not_shown(fake):
    sign_in(fake)
    [path] = (config_root() / "mcp-sign-ins").iterdir()
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    shown = repr(mcp_oauth._load(fake.mcp_url))
    assert "access-1" not in shown and "refresh-1" not in shown and "made-up" in shown


def test_the_well_known_address_is_found_without_a_hint(fake):
    fake.names = False
    fake.resource["scopes_supported"] = ["a", "b"]
    fake.metadata["scopes_supported"] = ["a", "b", "offline_access"]
    sign_in(fake)
    assert fake.asked["scope"] == "a b offline_access"


@pytest.mark.parametrize(
    "answer, reason",
    [
        ({"state": "other"}, "wrong state"),
        ({"state": None}, "wrong state"),
        ({"iss": "https://evil.example"}, "wrong iss"),
        ({"iss": None}, "wrong iss"),
        ({"iss": "https://evil.example", "error": "access_denied"}, "wrong iss"),
        ({"code": None, "error": "access_denied"}, "refused: access_denied"),
        ({"code": None, "error": "<b>secret text</b>"}, "refused$"),
        ({"code": None}, "not valid"),
    ],
)
def test_a_wrong_answer_ends_the_sign_in(fake, answer, reason):
    fake.answer = answer
    with pytest.raises(OAuthError, match=reason):
        sign_in(fake)
    assert fake.forms == [] and token_for(fake.mcp_url) == ""


def test_a_service_may_leave_out_its_name(fake):
    fake.metadata["authorization_response_iss_parameter_supported"] = False
    fake.answer = {"iss": None}
    sign_in(fake)
    fake.answer = {"iss": "https://evil.example"}
    with pytest.raises(OAuthError, match="wrong iss"):
        sign_in(fake)


def test_a_refused_code_repeats_nothing_secret(fake):
    fake.token_error = (400, {"error": "invalid_grant", "error_description": "code-1 is bad"})
    with pytest.raises(OAuthError, match="invalid_grant") as caught:
        sign_in(fake)
    assert "code-1" not in str(caught.value) and token_for(fake.mcp_url) == ""


def test_nobody_signs_in(fake, monkeypatch):
    monkeypatch.setattr(mcp_oauth, "SIGN_IN_SECONDS", 0.1)
    with pytest.raises(OAuthError, match="nobody signed in"):
        sign_in(fake, show=lambda _address: None)


@pytest.mark.parametrize(
    "part, change, reason",
    [
        ("resource", {"resource": "https://other.example/mcp"}, "another server"),
        ("resource", {"resource": None}, "not valid"),
        ("resource", {"authorization_servers": []}, "not valid"),
        ("resource", {"authorization_servers": ["http://other.example"]}, "https"),
        ("metadata", {"issuer": "https://other.example"}, "another service"),
        ("metadata", {"token_endpoint": "http://other.example/token"}, "https"),
        ("metadata", {"authorization_endpoint": "file:///etc/passwd"}, "not valid"),
        ("metadata", {"authorization_endpoint": "javascript:alert(1)"}, "not valid"),
        ("metadata", {"registration_endpoint": "http://other.example/r"}, "https"),
        ("metadata", {"code_challenge_methods_supported": ["plain"]}, "PKCE"),
        ("metadata", {"code_challenge_methods_supported": None}, "PKCE"),
        ("metadata", {"registration_endpoint": None}, "client_id"),
    ],
)
def test_metadata_that_points_elsewhere_is_refused(fake, part, change, reason):
    getattr(fake, part).update(change)
    with pytest.raises(OAuthError, match=reason):
        sign_in(fake)
    assert fake.asked is None and fake.forms == []


def test_a_wider_resource_covers_the_server_but_not_its_neighbor(fake):
    fake.resource["resource"] = fake.url
    sign_in(fake)
    assert fake.asked["resource"] == fake.url
    assert not mcp_oauth._covers("https://a.example/mc", "https://a.example/mcp")
    assert not mcp_oauth._covers("https://a.example:8443", "https://a.example/mcp")
    assert mcp_oauth._covers("https://a.example:443/", "https://a.example/mcp")


def test_addresses_need_https_except_on_this_computer():
    for good in (
        "https://a.example/x",
        "http://127.0.0.1:80/",
        "http://localhost",
        "http://[::1]:1",
    ):
        assert check_address(good, "server", local=True) == good
    for wrong in (
        "http://a.example",
        "http://127.0.0.1.a.example",
        "http://localhost@a.example",
        "https://a.example\\@b.example",
        "https://a.example/#x",
        "https://a.example:port",
        "https://a.example/\nx",
        "ftp://localhost",
        "https://",
        None,
    ):
        with pytest.raises(OAuthError):
            check_address(wrong, "server", local=True)
    with pytest.raises(OAuthError, match="on this computer"):
        check_address("http://127.0.0.1:1/token", "token endpoint", local=False)
    with pytest.raises(OAuthError, match="https"):
        login(McpServerConfig(url="http://a.example/mcp"), browse, "")


async def test_a_token_is_renewed_when_it_runs_out(fake, tmp_path):
    fake.lifetime = 0
    sign_in(fake)
    fake.lifetime = 3600
    hub = hub_for(fake, tmp_path)
    assert await hub.start() == []
    await hub.close()
    renewal = fake.forms[1]
    assert (renewal["grant_type"], renewal["refresh_token"]) == ("refresh_token", "refresh-1")
    assert renewal["resource"] == fake.mcp_url and len(fake.forms) == 2
    assert token_for(fake.mcp_url) == "access-2"


async def test_a_withdrawn_token_is_renewed_once(fake, tmp_path):
    sign_in(fake)
    fake.access = "withdrawn"
    hub = hub_for(fake, tmp_path)
    assert await hub.start() == []
    await hub.close()
    assert [form["grant_type"] for form in fake.forms] == ["authorization_code", "refresh_token"]


async def test_a_refused_renewal_asks_for_a_new_sign_in(fake, tmp_path):
    sign_in(fake)
    fake.access = fake.refresh = "withdrawn"
    for _ in range(2):
        hub = hub_for(fake, tmp_path)
        [problem] = await hub.start()
        assert "anka mcp login web" in problem and "access-1" not in problem
        await hub.close()
    assert len(fake.forms) == 2  # A refresh token that was refused is not tried again.


def test_a_service_that_is_down_does_not_end_the_sign_in(fake):
    fake.lifetime = 0
    sign_in(fake)
    fake.token_error = (503,)
    with pytest.raises(OAuthError, match="HTTP 503"):
        token_for(fake.mcp_url)
    fake.token_error = None
    fake.lifetime = 3600
    assert token_for(fake.mcp_url) == "access-2"


def test_threads_renew_together(fake):
    fake.lifetime = 0
    sign_in(fake)
    fake.lifetime = 3600
    found = []
    threads = [
        threading.Thread(target=lambda: found.append(token_for(fake.mcp_url))) for _ in range(5)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert found == ["access-2"] * 5 and len(fake.forms) == 2


async def test_a_token_stays_with_its_server(fake, tmp_path):
    sign_in(fake)
    other = start()
    try:
        hub = hub_for(other, tmp_path)  # The same name, but another address.
        assert len(await hub.start()) == 1
        await hub.close()
        fake.mcp_status, fake.mcp_headers = 307, {"Location": other.mcp_url}
        seen = len(other.seen)
        hub = hub_for(fake, tmp_path)
        [problem] = await hub.start()
        assert "HTTP 307" in problem and len(other.seen) == seen
        await hub.close()
        assert all("Authorization" not in headers for _path, headers in other.seen)
    finally:
        other.shutdown()
        other.server_close()
    # The sign-in service itself never sees the token either.
    assert all("Authorization" not in headers for path, headers in fake.seen if path != "/mcp")
    # A file that was moved to another address is not used for it.
    kept = mcp_oauth._path(fake.mcp_url).read_bytes()
    mcp_oauth._path("https://a.example/mcp").write_bytes(kept)
    assert token_for("https://a.example/mcp") == ""


def test_a_redirected_token_request_is_not_followed(fake):
    other = start()
    try:
        fake.metadata["token_endpoint"] = f"{fake.url}/moved"
        normal = Service.do_POST

        def moved(self):
            if self.path == "/moved":
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send(307, Location=f"{other.issuer}/token")
            else:
                normal(self)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(Service, "do_POST", moved)
            with pytest.raises(OAuthError, match="HTTP 307"):
                sign_in(fake)
        assert other.seen == []
    finally:
        other.shutdown()
        other.server_close()


async def test_the_users_own_header_wins(fake, tmp_path):
    sign_in(fake)
    hub = hub_for(fake, tmp_path, authorization="Bearer own")
    seen = len(fake.seen)
    assert await hub.start() == []
    await hub.close()
    sent = [headers for _path, headers in fake.seen[seen:]]
    assert sent and {headers["Authorization"] for headers in sent} == {"Bearer own"}
    with pytest.raises(OAuthError, match="already sets"):
        sign_in(fake, headers={"Authorization": "Bearer own"})


async def test_missing_rights_are_asked_for_next_time(fake, tmp_path):
    sign_in(fake)
    fake.mcp_status = 403
    fake.mcp_headers = {"WWW_Authenticate": 'Bearer error="insufficient_scope", scope="write"'}
    hub = hub_for(fake, tmp_path)
    [problem] = await hub.start()
    assert "more rights" in problem and "anka mcp login web" in problem
    await hub.close()
    fake.mcp_status = 200
    sign_in(fake)
    assert fake.asked["scope"] == "read write"


def test_a_client_from_the_settings(fake, monkeypatch):
    monkeypatch.setenv("MCP_SECRET", "s:1")
    client = {"client_id": "mine", "client_secret": "${MCP_SECRET}"}
    sign_in(fake, **client)
    assert fake.registered is None and fake.asked["client_id"] == "mine"
    path, headers = fake.seen[-1]
    assert path == "/auth/token"
    assert base64.b64decode(headers["Authorization"].split()[1]) == b"mine:s%3A1"
    fake.metadata["token_endpoint_auth_methods_supported"] = ["client_secret_post"]
    sign_in(fake, **client)
    assert (fake.forms[-1]["client_id"], fake.forms[-1]["client_secret"]) == ("mine", "s:1")
    # The secret must not go to a service that takes the place of the first one.
    known = mcp_oauth._load(fake.mcp_url)
    known.issuer = "https://former.example"
    mcp_oauth._save(known)
    with pytest.raises(OAuthError, match="another sign-in service"):
        sign_in(fake, **client)


def test_registered_clients_may_get_a_secret(fake):
    fake.registration = {"client_secret": "s", "token_endpoint_auth_method": "client_secret_post"}
    sign_in(fake)
    assert fake.forms[0]["client_secret"] == "s"


def test_the_challenge_is_read():
    headers = Message()
    headers["WWW-Authenticate"] = 'Basic realm="a"'
    headers["WWW-Authenticate"] = r'bearer realm="a \"b\", c", scope=x, error="y z"'
    assert mcp_oauth.challenge(headers) == {"realm": 'a "b", c', "scope": "x", "error": "y z"}


def test_the_callback_answers_nothing_else():
    callback = mcp_oauth._Callback("Go back")
    threading.Thread(target=callback.serve_forever, daemon=True).start()
    try:
        assert callback.server_address[0] == "127.0.0.1"
        with pytest.raises(urllib.error.HTTPError):
            browse(f"http://127.0.0.1:{callback.server_port}/favicon.ico")
        assert callback.answers.empty()
    finally:
        callback.shutdown()
        callback.server_close()


def test_the_commands(fake, monkeypatch):
    # The package has a function of this name, too.
    main = importlib.import_module("anka.cli.main")
    config_root().mkdir(parents=True, exist_ok=True)
    text = f"mcp_servers:\n  web:\n    url: {fake.mcp_url}\n  local:\n    command: x\n"
    (config_root() / "anka.yaml").write_text(text, encoding="utf-8")
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url: opened.append(url) or browse(url))
    monkeypatch.setattr(main, "login", lambda config, show, _page: login(config, show, "Go back"))

    def run(*words):
        return CliRunner().invoke(main.app, ["mcp", *words])

    refused = run("login", "web")
    assert refused.exit_code != 0 and opened == []  # Nobody is at the terminal.
    monkeypatch.setattr(main, "_at_terminal", lambda: True)
    for name in ("local", "unknown"):
        assert run("login", name).exit_code != 0
    done = run("login", "web")
    assert done.exit_code == 0, done.output
    assert "Signed in to web" in done.output and len(opened) == 1
    for secret in ("access-1", "refresh-1", "code-1"):
        assert secret not in done.output
    assert "Signed out of web" in run("logout", "web").output
    assert "You were not signed in" in run("logout", "web").output
    fake.answer = {"state": "other"}
    failed = run("login", "web")
    assert failed.exit_code == 1 and "wrong state" in failed.output


def test_damaged_files_count_as_signed_out(fake):
    sign_in(fake)
    path = mcp_oauth._path(fake.mcp_url)
    for content in ("", "[]", '{"server": 1}'):
        path.write_text(content, encoding="utf-8")
        assert token_for(fake.mcp_url) == ""
    assert SignIn("s", "i", "r", "t", "c").client_auth == "none"


@pytest.mark.parametrize("again", [False, True])
def test_a_renewal_does_not_undo_what_another_process_did(fake, monkeypatch, again):
    fake.lifetime = 0
    sign_in(fake)
    original = mcp_oauth._ask_for_token

    def meanwhile(saved, form):
        answer = original(saved, form)
        if again:
            mcp_oauth._save(replace(saved, access_token="newer", refresh_token="newer"))
        else:
            mcp_oauth._path(saved.server).unlink()
        return answer

    monkeypatch.setattr(mcp_oauth, "_ask_for_token", meanwhile)
    assert token_for(fake.mcp_url) == ("newer" if again else "")
    kept = mcp_oauth._load(fake.mcp_url)
    assert (kept.refresh_token == "newer") if again else kept is None


def test_one_server_does_not_wait_for_another():
    assert mcp_oauth._lock("https://a.example") is mcp_oauth._lock("https://a.example")
    assert mcp_oauth._lock("https://a.example") is not mcp_oauth._lock("https://b.example")
