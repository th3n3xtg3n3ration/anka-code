# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Slack for `anka chat`: Socket Mode (a connection the bot opens itself, so no public address is
needed), with two tokens of your own: an app token (xapp-) and a bot token (xoxb-).

Slack must get each envelope back at once, or it sends it again; a repeated event is answered once.
Only messages to the bot and mentions in channels reach the bridge; bots' own messages never do.
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional, Set
from urllib.parse import urlsplit

from anka.cli import chat_http
from anka.cli.chat_rules import GROUP, MAX_TEXT, PRIVATE, clean
from anka.cli.chat_team import Attachment, ChatError, Link, Message, Reconnect
from anka.cli.language import t
from anka.cli.ws_lite import SocketClosed, WebSocket

API = "https://slack.com/api"
APP_SERVICE = "slack_app"
BOT_SERVICE = "slack_bot"
APP_TOKEN = re.compile(r"xapp-[A-Za-z0-9-]{10,200}")
BOT_TOKEN = re.compile(r"xoxb-[A-Za-z0-9-]{10,200}")
MENTION = re.compile(r"<@[A-Za-z0-9_]+>")
SEEN_KEEP = 500


def valid_tokens(app_token: str, bot_token: str) -> bool:
    return bool(APP_TOKEN.fullmatch(app_token) and BOT_TOKEN.fullmatch(bot_token))


class SlackLink(Link):
    app = "slack"

    def __init__(
        self,
        app_token: str,
        bot_token: str,
        base: str = API,
        local_test: bool = False,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if base != API and not (local_test and base.startswith("http://127.0.0.1:")):
            raise ValueError(t("the address of the Slack API is fixed"))
        self._app_token = app_token
        self._bot_token = bot_token
        self._base = base
        self._local = local_test
        self._sleep = sleep
        self._send = chat_http.opener(local_test)
        self._bot_id = ""
        self._seen: Set[str] = set()

    def _api(self, method: str, token: str, body: Dict[str, Any]) -> Dict[str, Any]:
        status, data = chat_http.call(
            self._send,
            f"{self._base}/{method}",
            "POST",
            {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"},
            body,
        )
        if status != 200 or data.get("ok") is not True:
            reason = clean(data.get("error") if isinstance(data, dict) else "", 60) or str(status)
            # A channel-level refusal will not get better: the message is dropped, not sent again.
            gone = reason in ("channel_not_found", "not_in_channel", "is_archived", "msg_too_long")
            raise ChatError(t("Slack refused: {reason}", reason=reason), 400 if gone else status)
        return data

    def check(self) -> str:
        found = self._api("auth.test", self._bot_token, {})
        self._bot_id = str(found.get("user_id") or "")
        self._open_url()  # The app token is checked too: it must open a connection.
        return self._bot_id

    def send(self, conversation: str, text: str, thread: str = "") -> None:
        body: Dict[str, Any] = {
            "channel": conversation,
            "text": text[:MAX_TEXT],
            "unfurl_links": False,
        }
        if thread:
            body["thread_ts"] = thread
        self._api("chat.postMessage", self._bot_token, body)

    def send_file(self, who: str, name: str, data: bytes, comment: str = "") -> None:
        """Opens the chat with the person, uploads the bytes, and shares the file there."""
        opened = self._api("conversations.open", self._bot_token, {"users": who})
        channel = str((opened.get("channel") or {}).get("id") or "")
        if not channel:
            raise ChatError(t("Slack did not open a chat with this person"))
        form = urllib.parse.urlencode({"filename": name, "length": len(data)}).encode("ascii")
        status, got = chat_http.call(
            self._send,
            f"{self._base}/files.getUploadURLExternal",
            "POST",
            {
                "Authorization": f"Bearer {self._bot_token}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            form,
        )
        if status != 200 or not isinstance(got, dict) or got.get("ok") is not True:
            raise ChatError(t("Slack refused the upload"))
        upload = str(got.get("upload_url") or "")
        if not self._own(upload):
            raise ChatError(t("Slack gave an address that is not Slack's"))
        status = chat_http.call_raw(
            self._send, upload, "POST", {"Content-Type": "application/octet-stream"}, data
        )
        if status != 200:
            raise ChatError(t("Slack refused the upload"))
        self._api(
            "files.completeUploadExternal",
            self._bot_token,
            {
                "files": [{"id": got.get("file_id"), "title": name}],
                "channel_id": channel,
                "initial_comment": comment[:MAX_TEXT],
            },
        )

    def _own(self, url: str) -> bool:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme == "https" and (host == "slack.com" or host.endswith(".slack.com")):
            return True
        return self._local and parts.scheme == "http" and host == "127.0.0.1"

    def _open_url(self) -> str:
        url = str(self._api("apps.connections.open", self._app_token, {}).get("url") or "")
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "wss" or not (host == "slack.com" or host.endswith(".slack.com")):
            if not (self._local and parts.scheme == "ws" and host == "127.0.0.1"):
                raise ChatError(t("Slack gave an address that is not Slack's"))
        return url

    def listen(self, handler: Callable[[Message], None], should_stop: Callable[[], bool]) -> None:
        wait = Reconnect(self.app, self.notice)
        while not should_stop():
            try:
                ws = WebSocket.connect(self._open_url(), local_test=self._local)
            except (ChatError, SocketClosed, OSError):
                self._sleep(wait.lost())
                continue
            wait.opened()
            try:
                while not should_stop():
                    raw = ws.recv(timeout=5.0)
                    if raw is not None:
                        self._frame(raw, ws, handler)
            except (SocketClosed, OSError, ValueError):
                pass  # The loop opens a new connection.
            finally:
                ws.close()
            self._sleep(wait.lost())

    def fetch(self, attachment: Attachment) -> bytes:
        """The bytes of a file in Slack, with the bot's token, from Slack's own hosts only."""
        from urllib.parse import urlsplit

        from anka.cli.chat_http import opener
        from anka.cli.chat_team import INBOUND_READ

        parts = urlsplit(attachment.url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" and not (self._local and parts.scheme == "http"):
            raise ChatError(t("A file address is not Slack's own, so it is not fetched."))
        if not (host == "slack.com" or host.endswith(".slack.com")):
            raise ChatError(t("A file address is not Slack's own, so it is not fetched."))
        request = urllib.request.Request(
            attachment.url, headers={"Authorization": f"Bearer {self._bot_token}"}
        )
        try:
            with opener(self._local).open(request, timeout=30) as reply:
                return reply.read(INBOUND_READ + 1)
        except (OSError, ValueError):
            raise ChatError(t("The file could not be fetched.")) from None

    def _frame(self, raw: str, ws: WebSocket, handler: Callable[[Message], None]) -> None:
        try:
            data = json.loads(raw)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        if data.get("type") == "disconnect":
            raise SocketClosed(t("Slack asks for a new connection"))
        envelope = data.get("envelope_id")
        if isinstance(envelope, str):
            ws.send_text(
                json.dumps({"envelope_id": envelope})
            )  # Acknowledged before anything else.
        if data.get("type") != "events_api":
            return
        event = (data.get("payload") or {}).get("event")
        msg = self.message_of(event)
        if msg is None:
            return
        # A channel mention can come as a message and as an app mention: one time-stamp, one answer.
        key = f"{msg.conversation}:{event.get('ts')}"
        if key in self._seen:
            return
        self._seen.add(key)
        if len(self._seen) > SEEN_KEEP:
            self._seen.clear()
        handler(msg)

    def message_of(self, event: Any) -> Optional[Message]:
        if not isinstance(event, dict) or event.get("type") not in ("message", "app_mention"):
            return None
        if event.get("subtype") or event.get("bot_id"):
            return None  # Edits, joins and bots' own posts are not work.
        user = str(event.get("user") or "")
        channel = str(event.get("channel") or "")
        ts = str(event.get("ts") or "")
        if not user or not channel or user == self._bot_id:
            return None
        text = str(event.get("text") or "")
        mention = event.get("type") == "app_mention" or bool(
            self._bot_id and f"<@{self._bot_id}>" in text
        )
        place = PRIVATE if event.get("channel_type") == "im" else GROUP
        files = tuple(
            clean(item.get("name"), 120)
            for item in event.get("files") or []
            if isinstance(item, dict)
        )
        attachments = tuple(
            Attachment(
                clean(item.get("name"), 120),
                str(item.get("url_private_download") or item.get("url_private") or ""),
                int(item.get("size") or 0),
                clean(item.get("mimetype"), 60),
            )
            for item in event.get("files") or []
            if isinstance(item, dict)
            and (item.get("url_private_download") or item.get("url_private"))
        )
        return Message(
            "slack",
            place,
            channel,
            user,
            "",
            MENTION.sub("", text).strip(),
            mention,
            ts if place == GROUP else "",
            files,
            attachments=attachments,
        )
