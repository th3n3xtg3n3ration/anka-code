# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Interactive views a tool server offers: HTML that the window shows, after a yes.

A view is a page of the server's own. It runs with scripts only, in a frame without the page's
access, with no network and no file, and its size is capped. The yes is kept with the hash of
the page, so a changed page asks again. The model gets the text of the result, never the page.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from anka.agent import project_servers

VIEW_TYPE = "text/html"
MAX_VIEW_BYTES = 256 * 1024
# Inline script and style only: nothing loads from outside, nothing is sent, no image but data.
POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data:; base-uri 'none'; form-action 'none'"
)


def digest(html: str) -> str:
    return hashlib.sha256(html.encode("utf-8")).hexdigest()


def _key(root: Path, server: str) -> str:
    return f"{Path(root).resolve()}#view:{server}"


def approved(root: Path, server: str, html: str) -> bool:
    return project_servers.approved_key(_key(root, server), digest(html))


def allow(root: Path, server: str, html: str) -> None:
    project_servers.approve_key(_key(root, server), digest(html))


def document(html: str) -> str:
    """The page as the frame loads it: the policy first, so nothing outside is ever fetched."""
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{POLICY}">'
        f"</head><body>{html}</body></html>"
    )
