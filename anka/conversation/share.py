# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Puts a conversation on a private link: a secret gist, or a server of the user's.

Nothing is sent before the user has seen the text (``preview``) and said yes. Keys are masked
first, from the text and from this computer's environment. A secret gist is unlisted, not private:
anyone with the link can read it, and the preview says so. The link is taken down with ``unshare``;
its record stays until the take-down worked, so that a failure can be tried again.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

from anka.agent import vault
from anka.cli.language import t
from anka.conversation.export import as_markdown
from anka.conversation.session import ConversationSession
from anka.screen.privacy import hide_known, redact
from anka.workspace import atomic_write

TIMEOUT_SECONDS = 30
MAX_BYTES = 2_000_000
PREVIEW_LINES = 12
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
KEY_NAME = re.compile(r"_API_KEY$|_TOKEN$|_SECRET$|_PASSWORD$")


class ShareError(RuntimeError):
    pass


@dataclass
class Draft:
    text: str
    masked: int  # How many secrets were hidden; they are never sent.
    target: str  # "gist" or "server"
    where: str  # What the user reads: "a secret gist on GitHub" or the server's address.
    no_store: bool = False  # No key store here: a secret saved in one could not be looked for.


def _secret_values() -> Tuple[List[str], bool]:
    """Keys of this computer's environment, and the secrets saved with Anka; whether there is no store."""
    found = [v for n, v in os.environ.items() if KEY_NAME.search(n) and len(v) >= 8]
    try:
        return found + [v for v in vault.values(vault.names()).values() if v], False
    except vault.NoStore:  # Said in the preview; the user decides.
        return found, True
    except vault.VaultError as exc:  # Unknown secrets cannot be hidden, so nothing goes out.
        raise ShareError(t("The saved secrets cannot be read, so nothing is shared")) from exc


def _record(storage: Path, session_id: str) -> Path:
    return storage / f"{session_id}.shared.json"


def server_address(server: str) -> str:
    """Only https, or http to this computer: a link to someone else's server is refused."""
    parsed = urlparse(server)
    if parsed.scheme == "https" and parsed.hostname:
        return server.rstrip("/")
    if parsed.scheme == "http" and parsed.hostname in LOCAL_HOSTS:
        return server.rstrip("/")
    raise ShareError(t("The share server must be an https address, or http on this computer."))


def draft(session: ConversationSession, project: str, target: str, server: str) -> Draft:
    if not session.turns:
        raise ShareError(t("There is nothing to share yet"))
    if target not in ("gist", "server"):
        raise ShareError(t("sharing.target must be gist or server"))
    where = (
        "a secret gist on GitHub (anyone with the link can read it)"
        if target == "gist"
        else server_address(server) + " (anyone with the link can read it)"
    )
    raw = as_markdown(session, project)
    known, no_store = _secret_values()
    text = redact(hide_known(raw, known))
    masked = text.count("[redacted]") + text.count("[hidden]")
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ShareError(t("The conversation is too large to share"))
    return Draft(text=text, masked=masked, target=target, where=where, no_store=no_store)


def preview(item: Draft) -> List[str]:
    lines = item.text.splitlines()
    shown = lines[:PREVIEW_LINES]
    more = len(lines) - len(shown)
    out = [f"{len(item.text)} characters go to {item.where}."]
    out.append(f"{item.masked} secret(s) hidden." if item.masked else "No secret was found.")
    if item.no_store:
        out.append(
            t("This computer has no key store, so secrets saved in one were not looked for.")
        )
    out += shown
    if more > 0:
        out.append(f"... {more} more lines")
    return out


def _gh() -> str:
    found = shutil.which("gh")
    if not found:
        raise ShareError(t("The GitHub command gh is not installed; sharing as a gist needs it."))
    return found


def _gist_id(url: str) -> str:
    tail = url.rstrip("/").rsplit("/", 1)[-1]
    if not re.fullmatch(r"[0-9a-f]{6,64}", tail):
        raise ShareError(t("gh did not return a gist address"))
    return tail


def publish(item: Draft, storage: Path, session_id: str, server: str) -> str:
    """Put the draft online and keep a record of how to take it down; returns the link."""
    data = item.text.encode("utf-8")
    if item.target == "gist":
        done = _run(
            [
                _gh(),
                "gist",
                "create",
                "--desc",
                "Anka conversation",
                "--filename",
                "anka-conversation.md",
                "-",
            ],
            data,
        )
        url = done.strip().splitlines()[-1] if done.strip() else ""
        if not url.startswith("https://"):
            raise ShareError(t("gh did not return a link"))
        record = {"target": "gist", "id": _gist_id(url), "url": url}
    else:
        base = server_address(server)
        name = secrets.token_urlsafe(18)
        url = f"{base}/{name}.md"
        _http("PUT", url, data)
        record = {"target": "server", "id": name, "url": url, "server": base}
    atomic_write(_record(storage, session_id), json.dumps(record).encode("utf-8"))
    return url


def shared(storage: Path, session_id: str) -> Optional[Dict[str, str]]:
    try:
        return json.loads(_record(storage, session_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def unshare(storage: Path, session_id: str) -> str:
    """Take the link down; the record goes only after that worked."""
    record = shared(storage, session_id)
    if record is None:
        raise ShareError(t("This conversation is not shared"))
    if record["target"] == "gist":
        _run([_gh(), "gist", "delete", "--yes", record["id"]], None)
    else:
        _http("DELETE", record["url"], None)
    _record(storage, session_id).unlink(missing_ok=True)
    return record["url"]


def _run(argv: List[str], data: Optional[bytes]) -> str:
    try:
        done = subprocess.run(
            argv,
            input=data if data is not None else b"",
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ShareError(" ".join(str(exc).split())[:200]) from exc
    if done.returncode != 0:
        raise ShareError(done.stderr.decode("utf-8", "replace").strip()[-300:] or t("gh failed"))
    return done.stdout.decode("utf-8", "replace")


def _http(method: str, url: str, data: Optional[bytes]) -> None:
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("Content-Type", "text/markdown; charset=utf-8")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as reply:
            if reply.status >= 300:
                raise ShareError(t("The server answered {status}", status=reply.status))
    except urllib.error.URLError as exc:
        raise ShareError(t("The server did not answer: {reason}", reason=exc.reason)) from exc
