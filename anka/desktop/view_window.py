# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A page a model or a tool server makes, in a small window of its own.

The main window's policy allows only scripts with its nonce, and a frame inside it is blocked
too, so such a page cannot run there. This window has a shell of ours: the shell has no
access to anything (no js_api), and the page goes into one frame with sandbox="allow-scripts"
and no same-origin. The page is set through the DOM, never pasted into the shell's markup.
"""

from __future__ import annotations

import json
from typing import Any

# Scripts and styles of the shell are ours; the page's frame inherits this policy, so it has
# no network, no images from outside, no forms, no frames and no base address. pywebview runs
# evaluate_js through eval, so eval is allowed here, as in the main page; the page's own frame
# carries a policy of its own without it (mcp_views.document), which only restricts further.
SHELL_POLICY = (
    "default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; style-src 'unsafe-inline'; "
    "img-src data:; frame-src 'self'; form-action 'none'; base-uri 'none'"
)

SHELL = (
    '<!doctype html><html><head><meta charset="utf-8">'
    f'<meta http-equiv="Content-Security-Policy" content="{SHELL_POLICY}">'
    "<style>html,body{margin:0;height:100%}"
    "iframe{display:block;width:100%;height:100%;border:0}</style>"
    "</head><body>"
    '<iframe id="page" sandbox="allow-scripts"></iframe>'
    "<script>function showPage(html){"
    "document.getElementById('page').srcdoc=html;}</script>"
    "</body></html>"
)

WIDTH = 720
HEIGHT = 560


def shell() -> str:
    return SHELL


def show_code(html: str) -> str:
    """The script that puts a page into the frame; the page is a JSON string, never markup."""
    return "showPage(" + json.dumps(html) + ")"


def open_window(html: str, title: str) -> Any:
    """Open the page in a window of its own. Returns the window (pywebview's)."""
    import webview  # Only here: the window needs pywebview, the rest of Anka does not.

    window = webview.create_window(
        title,
        html=shell(),
        width=WIDTH,
        height=HEIGHT,
        min_size=(320, 240),
    )

    def put_page() -> None:
        window.evaluate_js(show_code(html))

    window.events.loaded += put_page
    return window
