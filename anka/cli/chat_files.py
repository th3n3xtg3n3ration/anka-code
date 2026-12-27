# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Sending a file of the project to one person in Slack or Discord. Nothing is sent before the
owner has seen the file, its size and the person, and has said yes in the terminal.

Only a plain file of the project folder goes out: no link, no file outside the folder, nothing
of Anka's own folder, no file that looks like a key, a token or a password, and nothing over 8 MB.
"""

from __future__ import annotations

import os
import re
import secrets
import time
from pathlib import Path
from typing import Callable, Tuple

from anka.agent import hidden
from anka.agent.documents import MAX_DOCUMENT_BYTES
from anka.cli.chat_team import ChatError, Link
from anka.cli.language import t
from anka.private_files import is_private, patterns_for
from anka.workspace import config_root

MAX_FILE = 8 * 1024 * 1024
# Files that come in from a chat: the kinds and sizes Anka takes as its own attachments.
INBOUND_KINDS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".pdf", ".docx", ".xlsx", ".pptx")
INBOUND_MAX = MAX_DOCUMENT_BYTES
SECRET_NAME = re.compile(
    r"(^|[._-])(env|secret|secrets|credential|credentials|token|tokens|password|passwd|private)([._-]|$)"
    r"|\.(pem|key|p12|pfx|kdbx)$|^id_(rsa|dsa|ecdsa|ed25519)|^\.(netrc|npmrc|pypirc|git-credentials)$",
    re.IGNORECASE,
)


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.relative_to(folder)
    except ValueError:
        return False
    return True


def check_file(path: Path, root: Path) -> Tuple[Path, bytes]:
    """The file as it may be sent, with its bytes; ChatError with the reason in words when not."""
    if path.is_symlink():
        raise ChatError(t("A link is not sent. Give the file itself."))
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        raise ChatError(t("There is no such file.")) from None
    if not resolved.is_file():
        raise ChatError(t("Only a plain file can be sent."))
    project = root.resolve()
    try:
        relative = resolved.relative_to(project)
    except ValueError:
        raise ChatError(t("Only a file of this project can be sent.")) from None
    if _inside(resolved, config_root().resolve()):
        raise ChatError(t("Anka's own folder is never sent."))
    if any(SECRET_NAME.search(part) for part in relative.parts):
        raise ChatError(t("A file that looks like a key, a token or a password is not sent."))
    if is_private(relative.as_posix(), patterns_for(project)):
        raise ChatError(t("A file marked private in the settings is not sent."))
    if resolved.stat().st_size > MAX_FILE:
        raise ChatError(t("The file is bigger than 8 MB."))
    with open(resolved, "rb") as handle:
        data = handle.read(
            MAX_FILE + 1
        )  # Read once: these are the bytes checked and the bytes sent.
    if len(data) > MAX_FILE:  # The file grew while it was read.
        raise ChatError(t("The file is bigger than 8 MB."))
    # The contents, not only the name: a saved key or a key-shaped text stays home, as in places.
    keys = [value.encode("utf-8") for value in hidden.known_values() if value]
    if any(key in data for key in keys) or hidden.holds_key(data.decode("utf-8", "replace")):
        raise ChatError(t("The file holds a key or a password and is not sent."))
    return resolved, data


def send_file(
    link: Link,
    app: str,
    who: str,
    file: str,
    root: Path,
    echo: Callable[[str], None],
    confirm: Callable[[str], bool],
) -> int:
    """Shows the file and the person, asks, and sends only on a yes. 0 when sent."""
    path = Path(file) if Path(file).is_absolute() else root / file
    try:
        resolved, data = check_file(path, root)
    except ChatError as exc:
        echo(str(exc))
        return 1
    name = resolved.name
    echo(
        t(
            "File: {name} ({size} bytes). To: {who} in {app}.",
            name=name,
            size=len(data),
            who=who,
            app=app,
        )
    )
    if not confirm(t("Send this file?")):
        echo(t("Nothing was sent."))
        return 1
    try:
        link.send_file(who, name, data)
    except ChatError as exc:
        echo(str(exc))
        return 1
    echo(t("Sent {name} to {who} in {app}.", name=name, who=who, app=app))
    return 0


def inbound_problem(name: str, size: int) -> str:
    """ "" when a file from a chat may be taken in; otherwise why it may not (a word for the notice)."""
    base = Path(str(name)).name
    if not base or base in (".", ".."):
        return "name"
    if Path(base).suffix.lower() not in INBOUND_KINDS:
        return "kind"
    if SECRET_NAME.search(base):
        return "secret"
    if int(size or 0) > INBOUND_MAX:
        return "size"
    return ""


def save_inbound(app: str, name: str, data: bytes) -> Path:
    """Writes the bytes under a new name in the chat inbox of the app: never over a file, never run,
    never unpacked. The name is made of the time, a random part and the file's own base name."""
    folder = config_root() / "chat" / "inbox" / app
    folder.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.-]+", "_", Path(str(name)).name)[-80:] or "file"
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(4)}-{safe}"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    return path


# The first bytes each kind of file starts with. A name is not enough: the bytes must be the kind.
SIGNATURES = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".pdf": (b"%PDF-",),
}
OFFICE_KINDS = (".docx", ".xlsx", ".pptx")


def content_problem(name: str, data: bytes) -> str:
    """ "" when the bytes are the kind the name says; "content" when they are not that kind, and
    "archive" when an Office file would unpack past the limits the document reader keeps."""
    suffix = Path(str(name)).suffix.lower()
    if suffix in OFFICE_KINDS:
        if not data.startswith(b"PK\x03\x04"):
            return "content"
        from anka.agent.office import check_office_bytes

        return "" if not check_office_bytes(data, Path(str(name)).name) else "archive"
    if suffix == ".webp":
        return "" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else "content"
    starts = SIGNATURES.get(suffix)
    if starts is None:
        return "content"
    return "" if any(data.startswith(start) for start in starts) else "content"
