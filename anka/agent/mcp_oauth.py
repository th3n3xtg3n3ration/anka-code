# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Signing in to MCP servers on the network, as the MCP authorization spec describes it.

Only ``login`` opens a browser, and only ``anka mcp login`` calls it. Everything else
uses, renews, or forgets what that left behind.
https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import ipaddress
import json
import queue
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote_plus, urlencode, urlsplit

from anka import __version__
from anka.agent.mcp import PROTOCOL_VERSION, McpError, filled_in
from anka.agent.play import Say
from anka.cli.config.manager import McpServerConfig
from anka.workspace import atomic_write, config_root

ANSWER_SECONDS = 30.0
SIGN_IN_SECONDS = 300.0
# Renew a little early: a token should not run out on its way.
EARLY_SECONDS = 30.0
MAX_DOCUMENT_BYTES = 1024 * 1024
URL_CHARACTERS = re.compile(r"[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+")
TOKEN_CHARACTERS = re.compile(r"[\x21-\x7e]+")
PARAMETER = re.compile(r'([\w-]+)\s*=\s*(?:"((?:\\.|[^"\\])*)"|([^\s,"]+))')
# Answers that end a sign-in; after any other failure it may still be good.
ENDED = {"invalid_grant", "invalid_client", "unauthorized_client"}

# Renewing twice at once would use a refresh token twice, which ends the sign-in.
_LOCKS: Dict[str, threading.Lock] = {}


def _lock(server: str) -> threading.Lock:
    """Return the lock of one server; a slow sign-in service must not hold up the others."""
    return _LOCKS.setdefault(server, threading.Lock())


class OAuthError(McpError):
    """A sign-in that did not work."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would take the user's token along to another address."""

    def redirect_request(self, *_args: Any) -> None:
        return None


# Addresses ------------------------------------------------------------------


def _addresses(host: str) -> List[Any]:
    """The addresses a name resolves to; a stand-in resolver replaces this in tests."""
    import socket

    try:
        found = socket.getaddrinfo(host, None)
    except OSError:
        return []
    return [ipaddress.ip_address(item[4][0].split("%")[0]) for item in found]


def private_host(url: str) -> bool:
    """Whether the address is on the user's own network: a private or local address, or a *.local name."""
    host = (urlsplit(url).hostname or "").lower()
    if not host or host.endswith(".local") or host == "localhost":
        return bool(host)
    try:
        literal = [ipaddress.ip_address(host)]
    except ValueError:
        literal = _addresses(host)
    return bool(literal) and all(
        address.is_private or address.is_loopback or address.is_link_local for address in literal
    )


def is_loopback(url: str) -> bool:
    """Whether the address is on this computer."""
    host = urlsplit(url).hostname or ""
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_address(url: Any, what: str, *, local: bool, plain_ok: bool = False) -> str:
    """Return an address that secrets may be sent to; ``local`` also allows this computer.

    ``plain_ok`` is the user's yes for plain http on their own network; it never reaches a public one.
    """
    problem = OAuthError(Say("the address of the {what} is not valid", what=what))
    if not isinstance(url, str) or not URL_CHARACTERS.fullmatch(url):
        raise problem
    try:
        parts = urlsplit(url)
        _port = parts.port
    except ValueError as exc:
        raise problem from exc
    if not parts.hostname or "@" in parts.netloc or parts.fragment:
        raise problem
    if is_loopback(url):
        # A server elsewhere has no business with programs on this computer.
        if not local:
            raise OAuthError(Say("the {what} must not be on this computer", what=what))
        if parts.scheme in {"http", "https"}:
            return url
    if parts.scheme == "http" and plain_ok and private_host(url):
        return url
    if parts.scheme != "https":
        raise OAuthError(Say("the {what} must use https", what=what))
    return url


def _origin(url: str) -> Tuple[str, str, Optional[int]]:
    parts = urlsplit(url)
    port = parts.port or {"http": 80, "https": 443}.get(parts.scheme)
    return parts.scheme, parts.hostname or "", port


def _covers(resource: str, server: str) -> bool:
    """Whether tokens for ``resource`` are meant for this server."""
    if resource == server:
        return True
    if _origin(resource) != _origin(server) or urlsplit(resource).query:
        return False
    outer, inner = (urlsplit(url).path.rstrip("/") + "/" for url in (resource, server))
    return inner.startswith(outer)


def _well_known(url: str, name: str) -> str:
    """Put a well-known name between the host and the path."""
    parts = urlsplit(url)
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.scheme}://{parts.netloc}/.well-known/{name}{parts.path.rstrip('/')}{query}"


# What is kept ---------------------------------------------------------------


@dataclass
class SignIn:
    """What one sign-in left behind. It is only ever used for ``server``."""

    server: str
    issuer: str
    resource: str
    token_endpoint: str
    client_id: str
    client_secret: str = field(default="", repr=False)
    # How the client proves itself: none, client_secret_basic, or client_secret_post.
    client_auth: str = "none"
    # The client comes from the user's settings, so it belongs to this issuer only.
    own_client: bool = False
    access_token: str = field(default="", repr=False)
    refresh_token: str = field(default="", repr=False)
    expires_at: Optional[float] = None
    scope: str = ""
    # What the server asked for later; the next sign-in includes it.
    missing_scope: str = ""


def _path(server: str) -> Path:
    # One file each, so that two running Ankas do not overwrite each other's sign-ins.
    return config_root() / "mcp-sign-ins" / f"{hashlib.sha256(server.encode()).hexdigest()}.json"


def _load(server: str) -> Optional[SignIn]:
    try:
        saved = SignIn(**json.loads(_path(server).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None
    return saved if saved.server == server else None


def _save(sign_in: SignIn) -> None:
    path = _path(sign_in.server)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # The file is made by mkstemp: nobody else can read it at any moment.
    atomic_write(path, json.dumps(asdict(sign_in), indent=2).encode("utf-8"))


def logout(server: str) -> bool:
    """Forget the sign-in for this address."""
    with _lock(server):
        try:
            _path(server).unlink()
        except FileNotFoundError:
            return False
    return True


# Using it -------------------------------------------------------------------


def token_for(server: str, refused: str = "") -> str:
    """Return the token for this address, renewed when needed; empty without one.

    ``refused`` is a token the server no longer accepts.
    """
    with _lock(server):
        saved = _load(server)
        if saved is None:
            return ""
        check_address(server, "server", local=True)
        fresh = saved.expires_at is None or time.time() < saved.expires_at - EARLY_SECONDS
        if fresh and saved.access_token != refused:
            return saved.access_token
        if not saved.refresh_token:
            return ""
        form = {"grant_type": "refresh_token", "refresh_token": saved.refresh_token}
        status, answer = _ask_for_token(saved, form)
        if status == 200:
            renewed = _with_tokens(saved, answer)
            now = _load(server)
            if now is None or now.refresh_token != saved.refresh_token:
                # Signed out or in again meanwhile, in another process.
                return now.access_token if now is not None else ""
            _save(renewed)
            return renewed.access_token
        # Another Anka may have used the refresh token first.
        now = _load(server)
        if now is None or now.access_token not in {saved.access_token, refused}:
            return now.access_token if now is not None else ""
        if answer.get("error") not in ENDED:
            raise OAuthError(
                Say(
                    "the sign-in could not be renewed (HTTP {status}); try again later",
                    status=status,
                )
            )
        _save(replace(now, access_token="", refresh_token="", expires_at=0.0))
        return ""


def remember_missing_scope(server: str, scope: str) -> None:
    """Keep what the server wants beyond the last sign-in."""
    with _lock(server):
        saved = _load(server)
        if saved is not None:
            _save(replace(saved, missing_scope=_joined(saved.missing_scope, scope)))


def challenge(headers: Any) -> Dict[str, str]:
    """Read the Bearer part of WWW-Authenticate."""
    found: Dict[str, str] = {}
    for value in headers.get_all("WWW-Authenticate") or []:
        start = re.search(r"(?:^|,)\s*Bearer\s+", value, re.IGNORECASE)
        for name, quoted, plain in PARAMETER.findall(value[start.end() :] if start else ""):
            found.setdefault(name.lower(), re.sub(r"\\(.)", r"\1", quoted) or plain)
    return found


# Requests -------------------------------------------------------------------


def _open(request: urllib.request.Request) -> Tuple[int, Any, bytes]:
    """Send one request, without following redirects; return status, headers, and body."""
    handlers: List[Any] = [NoRedirect()]
    if is_loopback(request.full_url):
        # Plain http is fine on this computer, but not on the way to a proxy.
        handlers.append(urllib.request.ProxyHandler({}))
    host = urlsplit(request.full_url).netloc
    try:
        try:
            opener = urllib.request.build_opener(*handlers)
            response = opener.open(request, timeout=ANSWER_SECONDS)
        except urllib.error.HTTPError as exc:
            response = exc  # A refusal has headers and a body, too.
        with response:
            endless = response.headers.get_content_type() == "text/event-stream"
            body = b"" if endless else response.read(MAX_DOCUMENT_BYTES)
            return response.status, response.headers, body
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise OAuthError(
            Say("{host} cannot be reached: {reason}", host=host, reason=getattr(exc, "reason", exc))
        ) from exc


def _document(
    url: str, data: Optional[bytes] = None, headers: Optional[Dict[str, str]] = None
) -> Tuple[int, Dict[str, Any]]:
    """Ask for a JSON object; anything else counts as empty."""
    headers = {"User-Agent": "Anka", "Accept": "application/json", **(headers or {})}
    status, _headers, body = _open(urllib.request.Request(url, data=data, headers=headers))
    try:
        document = json.loads(body)
    except ValueError:
        document = None
    return status, document if isinstance(document, dict) else {}


def _ask_for_token(sign_in: SignIn, form: Dict[str, str]) -> Tuple[int, Dict[str, Any]]:
    url = check_address(sign_in.token_endpoint, "token endpoint", local=is_loopback(sign_in.server))
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    form = {**form, "resource": sign_in.resource}
    if sign_in.client_auth == "client_secret_basic":
        pair = f"{quote_plus(sign_in.client_id)}:{quote_plus(sign_in.client_secret)}"
        headers["Authorization"] = f"Basic {base64.b64encode(pair.encode()).decode()}"
    else:
        form["client_id"] = sign_in.client_id
        if sign_in.client_auth == "client_secret_post":
            form["client_secret"] = sign_in.client_secret
    return _document(url, urlencode(form).encode(), headers)


def _with_tokens(sign_in: SignIn, answer: Dict[str, Any]) -> SignIn:
    token, renewal = answer.get("access_token"), answer.get("refresh_token")
    if not isinstance(token, str) or not TOKEN_CHARACTERS.fullmatch(token):
        raise OAuthError(Say("the sign-in service sent no usable token"))
    if str(answer.get("token_type")).lower() != "bearer":
        raise OAuthError(Say("the sign-in service sent a kind of token Anka does not know"))
    try:
        lifetime = float(answer["expires_in"])
    except (KeyError, TypeError, ValueError):
        expires_at = None
    else:
        expires_at = time.time() + lifetime
    return replace(
        sign_in,
        access_token=token,
        refresh_token=renewal if isinstance(renewal, str) and renewal else sign_in.refresh_token,
        expires_at=expires_at,
        scope=str(answer.get("scope") or sign_in.scope),
    )


def _reason(answer: Dict[str, Any]) -> str:
    """Name an error by its code only: longer texts could repeat a secret."""
    code = answer.get("error")
    return f": {code}" if isinstance(code, str) and re.fullmatch(r"\w{1,60}", code) else ""


def _joined(*scopes: str) -> str:
    return " ".join(dict.fromkeys(word for scope in scopes for word in scope.split()))


def _words(value: Any) -> List[str]:
    return [word for word in value if isinstance(word, str)] if isinstance(value, list) else []


# Signing in -----------------------------------------------------------------


def login(config: McpServerConfig, show: Callable[[str], None], page: str) -> None:
    """Let the user sign in with the browser, and keep the result for this address.

    ``show`` brings the user to an address; ``page`` is what the browser says afterwards.
    """
    server = check_address(config.url, "server", local=True, plain_ok=config.plain_home)
    local = is_loopback(server)
    headers = {name: filled_in(value) for name, value in config.headers.items()}
    if any(name.lower() == "authorization" for name in headers):
        raise OAuthError(Say("anka.yaml already sets an Authorization header for this server"))
    if config.issuer and config.resource:
        # Both named in anka.yaml: the server's own notes, which may be missing, are not read.
        wanted = {}
        issuer = check_address(config.issuer, "sign-in service", local=local)
        resource = {"resource": _named_resource(config, server, local)}
    else:
        wanted = _probe(server, headers)
        resource = _resource_metadata(server, wanted.get("resource_metadata"), local)
        if config.resource:
            resource = {**resource, "resource": _named_resource(config, server, local)}
        listed = _words(resource.get("authorization_servers"))
        if config.issuer:
            if config.issuer not in listed:
                raise OAuthError(Say("the server does not name the sign-in service in anka.yaml"))
            issuer = check_address(config.issuer, "sign-in service", local=local)
        else:
            issuer = check_address(next(iter(listed), None), "sign-in service", local=local)
    service = _service_metadata(issuer, local)
    known = _load(server)
    if config.client_id and known and known.own_client and known.issuer != issuer:
        # The client from the settings, and its secret, belong to the former service.
        raise OAuthError(
            Say(
                "the server now names another sign-in service ({host}); if that is right, sign out first",
                host=urlsplit(issuer).netloc,
            )
        )

    scope = wanted.get("scope") or " ".join(_words(resource.get("scopes_supported")))
    if known is not None and known.issuer == issuer:
        scope = _joined(scope, known.scope, known.missing_scope)
    if scope and "offline_access" in _words(service.get("scopes_supported")):
        scope = _joined(scope, "offline_access")

    callback = _callback(page, config.redirect_port)
    threading.Thread(target=callback.serve_forever, daemon=True).start()
    try:
        redirect = f"http://127.0.0.1:{callback.server_port}/callback"
        sign_in = SignIn(
            server=server,
            issuer=issuer,
            resource=resource["resource"],
            token_endpoint=service["token_endpoint"],
            scope=scope,
            **_client(config, service, redirect, scope),
        )
        verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
        digest = hashlib.sha256(verifier.encode()).digest()
        query = {
            "response_type": "code",
            "client_id": sign_in.client_id,
            "redirect_uri": redirect,
            "state": state,
            "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
            "code_challenge_method": "S256",
            "resource": sign_in.resource,
            **({"scope": scope} if scope else {}),
        }
        address = service["authorization_endpoint"]
        show(f"{address}{'&' if urlsplit(address).query else '?'}{urlencode(query)}")
        code = _code(callback.wait(), state, issuer, service)
    finally:
        callback.shutdown()
        callback.server_close()

    form = {"grant_type": "authorization_code", "code": code, "code_verifier": verifier}
    status, answer = _ask_for_token(sign_in, {**form, "redirect_uri": redirect})
    if status != 200:
        raise OAuthError(
            Say(
                "the sign-in was refused (HTTP {status}){reason}",
                status=status,
                reason=_reason(answer),
            )
        )
    with _lock(server):
        _save(_with_tokens(sign_in, answer))


def _named_resource(config: McpServerConfig, server: str, local: bool) -> str:
    """The resource named in anka.yaml; it must cover this server, or the token would go astray."""
    named = check_address(config.resource, "resource", local=local)
    if not _covers(named, server):
        raise OAuthError(Say("the resource in anka.yaml does not cover this server"))
    return named


def _callback(page: str, port: int) -> "_Callback":
    try:
        return _Callback(page, port)
    except OSError as exc:
        raise OAuthError(
            Say("port {port} is in use; set another redirect_port in anka.yaml", port=port)
        ) from exc


def _probe(server: str, headers: Dict[str, str]) -> Dict[str, str]:
    """Knock without a token: the refusal says where to sign in, and for what."""
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "anka-code", "version": __version__},
        },
    }
    request = urllib.request.Request(
        server,
        data=json.dumps(message).encode(),
        headers={
            "User-Agent": "Anka",
            **headers,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
    )
    status, answer_headers, _body = _open(request)
    return challenge(answer_headers) if status == 401 else {}


def _resource_metadata(server: str, named: Optional[str], local: bool) -> Dict[str, Any]:
    """Find out which sign-in service the server trusts."""
    name = "oauth-protected-resource"
    parts = urlsplit(server)
    root = f"{parts.scheme}://{parts.netloc}/.well-known/{name}"
    for url in [named] if named else dict.fromkeys([_well_known(server, name), root]):
        status, document = _document(check_address(url, "server's metadata", local=local))
        if status != 200 or not document:
            continue
        resource = check_address(document.get("resource"), "resource", local=local)
        if not _covers(resource, server):
            raise OAuthError(Say("the server's metadata describes another server"))
        return document
    raise OAuthError(Say("this server offers no sign-in; it may need a header in anka.yaml"))


def _service_metadata(issuer: str, local: bool) -> Dict[str, Any]:
    """Read the addresses of the sign-in service, and check that they are its own."""
    if urlsplit(issuer).query:
        raise OAuthError(Say("the address of the sign-in service is not valid"))
    candidates = [
        _well_known(issuer, "oauth-authorization-server"),
        _well_known(issuer, "openid-configuration"),
        f"{issuer.rstrip('/')}/.well-known/openid-configuration",
    ]
    for url in dict.fromkeys(candidates):
        status, document = _document(url)
        if status != 200 or not document:
            continue
        if document.get("issuer") != issuer:
            raise OAuthError(Say("the sign-in service's metadata belongs to another service"))
        if "S256" not in _words(document.get("code_challenge_methods_supported")):
            raise OAuthError(Say("the sign-in service does not support PKCE with S256"))
        for name in ("authorization_endpoint", "token_endpoint"):
            check_address(document.get(name), name.replace("_", " "), local=local)
        if document.get("registration_endpoint"):
            check_address(document["registration_endpoint"], "registration endpoint", local=local)
        return document
    raise OAuthError(Say("{host} does not describe how to sign in", host=urlsplit(issuer).netloc))


def _client(
    config: McpServerConfig, service: Dict[str, Any], redirect: str, scope: str
) -> Dict[str, Any]:
    """Take the client from the settings, or register one where that is offered."""
    if config.client_id:
        secret = filled_in(config.client_secret)
        # Without a list, the standard says that Basic is what works.
        ways = _words(service.get("token_endpoint_auth_methods_supported"))
        post = "client_secret_post" in ways and "client_secret_basic" not in ways
        return {
            "client_id": config.client_id,
            "client_secret": secret,
            "client_auth": f"client_secret_{'post' if post else 'basic'}" if secret else "none",
            "own_client": True,
        }
    if not service.get("registration_endpoint"):
        raise OAuthError(
            Say(
                "the sign-in service does not register programs by itself; register Anka there "
                "and set client_id for this server in anka.yaml"
            )
        )
    # A new one each time: many services only accept the exact port they were told.
    request = {
        "client_name": "Anka Code",
        "application_type": "native",
        "redirect_uris": [redirect],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        **({"scope": scope} if scope else {}),
    }
    status, answer = _document(
        service["registration_endpoint"],
        json.dumps(request).encode(),
        {"Content-Type": "application/json"},
    )
    client_id, given = answer.get("client_id"), answer.get("client_secret")
    if status not in {200, 201} or not isinstance(client_id, str) or not client_id:
        raise OAuthError(
            Say(
                "Anka could not be registered (HTTP {status}){reason}",
                status=status,
                reason=_reason(answer),
            )
        )
    # Some services insist on a secret, although a program cannot keep one.
    secret = given if isinstance(given, str) else ""
    way = answer.get("token_endpoint_auth_method") or "client_secret_basic"
    if secret and way not in {"none", "client_secret_basic", "client_secret_post"}:
        raise OAuthError(Say("the sign-in service wants a kind of proof Anka does not know"))
    return {
        "client_id": client_id,
        "client_secret": secret,
        "client_auth": way if secret else "none",
    }


def _code(query: str, state: str, issuer: str, service: Dict[str, Any]) -> str:
    """Check who answered before anything in the answer is used or shown."""
    answer = parse_qs(query, keep_blank_values=True)
    if any(len(values) != 1 for values in answer.values()):
        raise OAuthError(Say("the answer to the sign-in is not valid"))
    given = {name: values[0] for name, values in answer.items()}
    if not secrets.compare_digest(given.get("state", "").encode(), state.encode()):
        raise OAuthError(Say("the answer does not belong to this sign-in (wrong state)"))
    must_name_itself = service.get("authorization_response_iss_parameter_supported") is True
    if given.get("iss") != issuer and ("iss" in given or must_name_itself):
        raise OAuthError(Say("the answer comes from another sign-in service (wrong iss)"))
    if "error" in given:
        raise OAuthError(Say("the sign-in was refused{reason}", reason=_reason(given)))
    if not given.get("code"):
        raise OAuthError(Say("the answer to the sign-in is not valid"))
    return given["code"]


class _Callback(ThreadingHTTPServer):
    """Waits on this computer for the browser to come back."""

    daemon_threads = True
    # On Windows, another program could otherwise listen on the same port.
    allow_reuse_address = False

    def __init__(self, page: str, port: int = 0, path: str = "/callback") -> None:
        self.page = page.encode("utf-8")
        # Another sign-in may name its own path, which holds a secret answer.
        self.path = path
        self.answers: queue.Queue[str] = queue.Queue()
        super().__init__(("127.0.0.1", port), _CallbackHandler)

    def handle_error(self, *_args: Any) -> None:
        pass  # A browser that hangs up is nothing to print a traceback for.

    def wait(self) -> str:
        end = time.monotonic() + SIGN_IN_SECONDS
        while time.monotonic() < end:
            try:
                # In short steps, because Ctrl+C cannot interrupt this wait on Windows.
                return self.answers.get(timeout=0.5)
            except queue.Empty:
                continue
        raise OAuthError(
            Say("nobody signed in within {minutes} minutes", minutes=f"{SIGN_IN_SECONDS / 60:.0f}")
        )


class _CallbackHandler(BaseHTTPRequestHandler):
    server: _Callback
    timeout = 10

    def log_message(self, *_args: Any) -> None:
        pass  # It would print the code.

    def do_GET(self) -> None:
        parts = urlsplit(self.path)
        found = parts.path == self.server.path
        self.send_response(200 if found else 404)
        body = self.server.page if found else b""
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        if found:
            self.server.answers.put(parts.query)
