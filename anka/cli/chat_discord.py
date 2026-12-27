# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Discord for `anka chat`: the gateway (a connection the bot opens itself) with one bot token of your own.

The bot needs the Message Content intent, switched on in the Discord developer page. Only messages
in a private chat and mentions in a server reach the bridge; bots' own messages never do.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from typing import Any, Callable, Dict, Optional, Set
from urllib.parse import urlsplit

from anka.cli import chat_http
from anka.cli.chat_rules import GROUP, PRIVATE, clean
from anka.cli.chat_team import Attachment, ChatError, Link, Message, Reconnect
from anka.cli.language import t
from anka.cli.ws_lite import SocketClosed, WebSocket

API = "https://discord.com/api/v10"
SERVICE = "discord"
TOKEN = re.compile(r"[A-Za-z0-9_.\-]{20,200}")
MENTION = re.compile(r"<@!?[0-9]+>")
MAX_CONTENT = 2000
INTENTS = (1 << 0) | (1 << 9) | (1 << 12) | (1 << 15)  # guilds, server messages, DMs, content
SEEN_KEEP = 500
STOP_SECONDS = 1.0


def valid_token(token: str) -> bool:
    return bool(TOKEN.fullmatch(token))


class DiscordLink(Link):
    app = "discord"

    def __init__(
        self,
        token: str,
        base: str = API,
        local_test: bool = False,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if base != API and not (local_test and base.startswith("http://127.0.0.1:")):
            raise ValueError(t("the address of the Discord API is fixed"))
        self._token = token
        self._base = base
        self._local = local_test
        self._clock = clock
        self._sleep = sleep
        self._send = chat_http.opener(local_test)
        self._bot_id = ""
        self._seen: Set[str] = set()

    def _headers(self) -> Dict[str, str]:
        return {"Authorization": f"Bot {self._token}", "Content-Type": "application/json"}

    def _get(self, path: str) -> Any:
        status, data = chat_http.call(self._send, f"{self._base}{path}", "GET", self._headers())
        if status != 200 or not isinstance(data, dict):
            raise ChatError(t("Discord refused the request ({status})", status=status), status)
        return data

    def check(self) -> str:
        self._bot_id = str(self._get("/users/@me").get("id") or "")
        return self._bot_id

    def send(self, conversation: str, text: str, thread: str = "") -> None:
        body: Dict[str, Any] = {"content": text[:MAX_CONTENT]}
        if thread:
            body["message_reference"] = {"message_id": thread, "fail_if_not_exists": False}
        status, data = chat_http.call(
            self._send,
            f"{self._base}/channels/{conversation}/messages",
            "POST",
            self._headers(),
            body,
        )
        if status not in (200, 201):
            raise ChatError(t("Discord refused the request ({status})", status=status), status)

    def send_file(self, who: str, name: str, data: bytes, comment: str = "") -> None:
        """Opens the chat with the person, and posts the file there as one message."""
        status, opened = chat_http.call(
            self._send,
            f"{self._base}/users/@me/channels",
            "POST",
            self._headers(),
            {"recipient_id": who},
        )
        channel = (
            str(opened.get("id") or "") if status in (200, 201) and isinstance(opened, dict) else ""
        )
        if not channel:
            raise ChatError(t("Discord refused the request ({status})", status=status), status)
        body, kind = chat_http.multipart(
            [
                (
                    "payload_json",
                    None,
                    "application/json",
                    json.dumps({"content": comment[:MAX_CONTENT]}).encode(),
                ),
                ("files[0]", clean(name, 120).replace('"', "_"), "application/octet-stream", data),
            ]
        )
        headers = dict(self._headers(), **{"Content-Type": kind})
        status, _ = chat_http.call(
            self._send, f"{self._base}/channels/{channel}/messages", "POST", headers, body
        )
        if status not in (200, 201):
            raise ChatError(t("Discord refused the request ({status})", status=status), status)

    def _gateway(self) -> str:
        url = str(self._get("/gateway/bot").get("url") or "")
        parts = urlsplit(url)
        host = parts.hostname or ""
        own = host == "discord.gg" or host.endswith(".discord.gg") or host.endswith(".discord.com")
        if parts.scheme != "wss" or not own:
            if not (self._local and parts.scheme == "ws" and host == "127.0.0.1"):
                raise ChatError(t("Discord gave an address that is not Discord's"))
        return url + "/?v=10&encoding=json"

    def listen(self, handler: Callable[[Message], None], should_stop: Callable[[], bool]) -> None:
        wait = Reconnect(self.app, self.notice)
        while not should_stop():
            try:
                ws = WebSocket.connect(self._gateway(), local_test=self._local)
            except (ChatError, SocketClosed, OSError):
                self._sleep(wait.lost())
                continue
            wait.opened()
            try:
                self._session(ws, handler, should_stop)
            except (SocketClosed, OSError, ValueError):
                pass  # A new connection is opened below.
            finally:
                ws.close()
            self._sleep(wait.lost())

    def fetch(self, attachment: Attachment) -> bytes:
        """The bytes of a file in Discord, from its CDN host only, with no token."""
        from urllib.parse import urlsplit

        from anka.cli.chat_http import opener
        from anka.cli.chat_team import INBOUND_READ

        parts = urlsplit(attachment.url)
        host = (parts.hostname or "").lower()
        if host not in ("cdn.discordapp.com", "media.discordapp.net") or parts.scheme != "https":
            raise ChatError(t("A file address is not Discord's own, so it is not fetched."))
        try:
            with opener(False).open(urllib.request.Request(attachment.url), timeout=30) as reply:
                return reply.read(INBOUND_READ + 1)
        except (OSError, ValueError):
            raise ChatError(t("The file could not be fetched.")) from None

    def _session(self, ws: WebSocket, handler, should_stop) -> None:
        interval: Optional[float] = None
        beat_at = 0.0
        seq: Any = None
        while not should_stop():
            now = self._clock()
            if interval is not None and now >= beat_at:
                ws.send_text(json.dumps({"op": 1, "d": seq}))
                beat_at = now + interval
            raw = ws.recv(timeout=STOP_SECONDS)
            if raw is None:
                continue
            data = json.loads(raw)
            if not isinstance(data, dict):
                continue
            if data.get("s") is not None:
                seq = data["s"]
            op = data.get("op")
            if op == 10:  # Hello: the heartbeat interval, then who we are.
                interval = float((data.get("d") or {}).get("heartbeat_interval", 45000)) / 1000.0
                beat_at = self._clock() + interval
                ws.send_text(
                    json.dumps(
                        {
                            "op": 2,
                            "d": {
                                "token": self._token,
                                "intents": INTENTS,
                                "properties": {"os": "anka", "browser": "anka", "device": "anka"},
                            },
                        }
                    )
                )
            elif op in (7, 9):  # Asked to reconnect, or the session is not valid any more.
                raise SocketClosed(t("Discord asks for a new connection"))
            elif op == 0 and data.get("t") == "READY":
                self._bot_id = str(((data.get("d") or {}).get("user") or {}).get("id") or "")
            elif op == 0 and data.get("t") == "MESSAGE_CREATE":
                msg = self.message_of(data.get("d"))
                if msg is not None:
                    handler(msg)

    def message_of(self, item: Any) -> Optional[Message]:
        if not isinstance(item, dict):
            return None
        author = item.get("author") if isinstance(item.get("author"), dict) else {}
        if author.get("bot"):
            return None  # Bots never give work, this one included.
        user = str(author.get("id") or "")
        channel = str(item.get("channel_id") or "")
        mid = str(item.get("id") or "")
        if not user or not channel or not mid or user == self._bot_id:
            return None
        key = f"{channel}:{mid}"
        if key in self._seen:
            return None
        self._seen.add(key)
        if len(self._seen) > SEEN_KEEP:
            self._seen.clear()
        place = GROUP if item.get("guild_id") else PRIVATE
        mentions = {str(m.get("id")) for m in item.get("mentions") or [] if isinstance(m, dict)}
        mention = bool(self._bot_id) and self._bot_id in mentions
        text = MENTION.sub("", str(item.get("content") or "")).strip()
        files = tuple(
            clean(a.get("filename"), 120)
            for a in item.get("attachments") or []
            if isinstance(a, dict)
        )
        attachments = tuple(
            Attachment(
                clean(a.get("filename"), 120),
                str(a.get("url") or ""),
                int(a.get("size") or 0),
                clean(a.get("content_type"), 60),
            )
            for a in item.get("attachments") or []
            if isinstance(a, dict) and a.get("url")
        )
        return Message(
            "discord",
            place,
            channel,
            user,
            clean(author.get("username"), 60),
            text,
            mention,
            mid if place == GROUP else "",
            files,
            attachments=attachments,
        )
