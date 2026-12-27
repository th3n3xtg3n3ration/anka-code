# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Microsoft Teams, as far as it works from the user's own computer without a public address.

- News and results: a Workflows webhook of the user's team (Power Automate: "When a Teams webhook
  request is received"). Anka only POSTs an Adaptive Card to it. The link is a secret: it is kept by
  CredentialManager, only https to Microsoft's workflow hosts is used, redirects are refused, and a
  message never carries the link.
- Starting work from Teams needs Teams to reach Anka. Teams calls an outgoing webhook at a public
  address, so it works only through a tunnel of the user's own, into the web call door
  (`/teams`, see webcall.py). Each call is checked with Teams' HMAC (SHA-256 over the raw body,
  keyed with the base64-decoded security token, in `Authorization: HMAC ...`) before anything is
  read. Without a tunnel nothing can start work from Teams; docs/limits.md says so.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from anka.cli.chat_rules import MAX_TEXT, clean
from anka.cli.credentials import CredentialManager
from anka.cli.language import t

SERVICE = "teams_news"  # The Workflows link: a secret.
OUTGOING_SERVICE = "teams_outgoing"  # The HMAC security token of the outgoing webhook: a secret.
WORKFLOW_HOSTS = ("logic.azure.com", "powerautomate.com", "powerplatform.com")
TIMEOUT_SECONDS = 15.0
MAX_CARD_BYTES = 28 * 1024  # Teams refuses a card above 28 KB.
MAX_CARD_TEXT = 3000
MAX_CALL = 16 * 1024


class TeamsError(Exception):
    """A reason in words for the terminal; it never holds the link or a token."""

    def __init__(self, text: str = "", status: int = 0, not_sent: bool = False) -> None:
        super().__init__(text)
        self.status = status
        self.not_sent = not_sent


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str):
        return None  # A redirect is an error: the link is never followed to another place.


def valid_link(url: str) -> bool:
    """https, to a Microsoft workflow host, with no user name, no odd port and a path."""
    try:
        parts = urllib.parse.urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username or parts.password or not parts.path:
        return False
    if port not in (None, 443):
        return False
    return any(host == h or host.endswith("." + h) for h in WORKFLOW_HOSTS)


def card(text: str) -> Dict[str, Any]:
    """One plain Adaptive Card with one text block, as Workflows posts it."""
    body = clean_text(text)[:MAX_CARD_TEXT]
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": {
                    "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                    "type": "AdaptiveCard",
                    "version": "1.4",
                    "body": [{"type": "TextBlock", "text": body, "wrap": True}],
                },
            }
        ],
    }


def clean_text(text: str) -> str:
    """The text of a card: printable characters only; Markdown is allowed, HTML is not."""
    return "".join(ch if ch in "\n\t" or ch.isprintable() else " " for ch in str(text))


def post_card(url: str, text: str) -> None:
    """POSTs one card to a Workflows link. Raises TeamsError in words without the link."""
    if not valid_link(url):
        raise TeamsError(t("This is not a Teams workflow link. Nothing was sent."))
    data = json.dumps(card(text), ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_CARD_BYTES:
        raise TeamsError(t("The message is too long for Teams."))
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
            response.read(1024)
            if response.status // 100 != 2:
                raise TeamsError(
                    t("Teams did not take the message (status {status}).", status=response.status),
                    response.status,
                )
    except urllib.error.HTTPError as exc:
        raise TeamsError(
            t("Teams did not take the message (status {status}).", status=exc.code), exc.code
        ) from None
    except (urllib.error.URLError, OSError) as exc:
        from anka.cli.chat_outbox import never_connected

        raise TeamsError(
            t("Teams could not be reached; the message is kept and sent again."),
            not_sent=never_connected(exc),
        ) from None


def hmac_ok(authorization: Optional[str], body: bytes, token_b64: str) -> bool:
    """Teams' HMAC check: SHA-256 over the raw body with the decoded security token, compared in
    constant time with the value after `HMAC ` in the Authorization header."""
    scheme, _, given = (authorization or "").partition(" ")
    if scheme != "HMAC" or not given.strip():
        return False
    try:
        key = base64.b64decode(token_b64, validate=True)
    except (ValueError, TypeError):
        return False
    expected = base64.b64encode(hmac.new(key, body, hashlib.sha256).digest()).decode("ascii")
    return hmac.compare_digest(expected.encode("ascii"), given.strip().encode("utf-8"))


def outgoing_token() -> str:
    return CredentialManager().get_key(OUTGOING_SERVICE) or ""


def handle_call(
    headers: Mapping[str, str],
    body: bytes,
    reply: Any,
    token: Optional[str] = None,
) -> Tuple[int, Dict[str, Any]]:
    """One Teams outgoing-webhook call. `reply(text)` gives the answer text (the shared rules decide
    it). Returns (status, JSON for Teams). Nothing is read before the HMAC check."""
    key = outgoing_token() if token is None else token
    if not key:
        return 401, {"error": "Teams is not connected for incoming calls"}
    if len(body) > MAX_CALL:
        return 413, {"error": "the call is too large"}
    if not hmac_ok(headers.get("Authorization", ""), body, key):
        return 401, {"error": "the signature does not match"}
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 400, {"error": "the call is not valid JSON"}
    if not isinstance(data, dict) or data.get("type") != "message":
        return 200, {"type": "message", "text": ""}
    answer = reply(data)
    return 200, {"type": "message", "text": (answer or "")[:MAX_TEXT]}


class TeamsLink:
    """What news needs from Teams: the one Workflows link, kept by CredentialManager."""

    app = "teams"

    def __init__(self, url: str) -> None:
        self._url = url

    def send(self, conversation: str, text: str, thread: str = "") -> None:
        post_card(self._url, text)


def workflow_link() -> str:
    return CredentialManager().get_key(SERVICE) or ""


def setup_teams(echo, secret, ask, workspace) -> int:
    """Asks for the Workflows link (news), the owner's Teams id, and optionally the outgoing
    token (for work from Teams through a tunnel). Saved only when all given values are right."""
    from anka.cli import chat_team

    link = secret(t("Workflow link from Teams (https://...)"))
    if not valid_link(link):
        echo(t("This is not a Teams workflow link. Nothing was saved."))
        return 1
    # The owner's id is no secret: it is asked in view. Empty means news only.
    owner = ask(
        t("Your Teams user id (aadObjectId), for work from Teams; empty for news only")
    ).strip()
    token = secret(t("Outgoing webhook security token, through a tunnel; empty for none"))
    if token and not owner:  # A token with nobody to act for would accept calls from no one.
        echo(t("A token needs your Teams user id. Nothing was saved."))
        return 1
    if token:
        try:
            if len(base64.b64decode(token, validate=True)) == 0:
                raise ValueError
        except (ValueError, TypeError):
            echo(
                t("This is not the security token of a Teams outgoing webhook. Nothing was saved.")
            )
            return 1
    keys = CredentialManager()
    keys.set_key(SERVICE, link)
    if token:
        keys.set_key(OUTGOING_SERVICE, token)
    state = chat_team.load_state("teams")
    state.update(owner=owner, dm="workflow", workspace=str(workspace))
    chat_team.save_state("teams", state)
    echo(t("Teams is connected. News of finished work goes to the channel of the workflow."))
    if not owner:
        echo(t("Work from Teams is off: no Teams user id was given."))
    elif not token:
        echo(t("Work from Teams is off: no outgoing webhook token was given; news only."))
    return 0


def run_news(workspace: Path, should_stop: Callable[[], bool]) -> None:
    """News of finished work to the workflow, until stopped; the same outbox as the chat apps."""
    from anka.cli.chat_team import make_outbox, news_loop

    url = workflow_link()
    if not url:
        return
    outbox = make_outbox()
    outbox.recover("teams")
    news_loop("teams", workspace, TeamsLink(url), outbox, should_stop)


def teams_reply(data: Dict[str, Any]) -> str:
    """The reply to one Teams call, through the shared chat rules. Teams calls come only from
    public channels where the webhook is @mentioned; everything is a group message here."""
    from anka.cli import chat_team
    from anka.cli.chat_rules import GROUP, Held, held_path
    from anka.cli.telegram import Desk

    state = chat_team.load_state("teams")
    workspace = Path(state.get("workspace") or ".")
    sender = data.get("from") if isinstance(data.get("from"), dict) else {}
    # Only the Teams user id counts; a sender without one is nobody, and gets no answer.
    who = str(sender.get("aadObjectId") or "")[:80]
    if not who:
        return ""
    conversation = data.get("conversation") if isinstance(data.get("conversation"), dict) else {}
    text = re.sub(r"<at>.*?</at>", "", str(data.get("text") or "")).strip()
    bridge = chat_team.Bridge(
        "teams",
        workspace,
        state["owner"],
        state["members"],
        Held(held_path()),
        Desk(workspace, announce=lambda _: None, app="Teams"),
    )
    msg = chat_team.Message(
        "teams",
        GROUP,
        str(conversation.get("id") or ""),
        who,
        clean(sender.get("name"), 60),
        text,
        mention=True,
    )
    return bridge.handle(msg) or ""
