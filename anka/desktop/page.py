# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
The page of Anka Desktop: index.html with its style and script inlined.

The page is one document with no network access and no build step. Its style and script
carry a per-load nonce, and the policy allows nothing else, so injected markup cannot run.
Every text comes from the server (anka/desktop/texts.py, translated by the console); the page
holds only the English "Loading...". Data is written with textContent, never as markup.
"""

from __future__ import annotations

import secrets
from html import escape
from pathlib import Path

NONCE_MARK = "__NONCE__"
PAGE_DIR = Path(__file__).parent / "page"
# The palettes the window offers as themes; "kor" is the standard look without an accent change.
WINDOW_THEMES = ("kor", "gece", "orman", "kum")
# pywebview hands every answer to the page through eval(), so that has to be allowed. It opens
# nothing to injected markup: a script without the nonce does not run, and app.js has no eval.
POLICY = (
    "default-src 'none'; script-src 'nonce-{nonce}' 'unsafe-eval'; style-src 'nonce-{nonce}'; "
    "img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'"
)


def brand_css() -> str:
    """The build's accent, where it reads on the page; nothing without a build."""
    from anka.company import brand

    return brand.accent_css()


def brand_title() -> str:
    from anka.company import brand

    return brand.title("Anka")


def new_nonce() -> str:
    return secrets.token_urlsafe(18)


def content_security_policy(nonce: str) -> str:
    return POLICY.format(nonce=nonce)


def render(appearance: str = "system", theme: str = "kor") -> str:
    """The page for one window, with a nonce of its own and the look the user chose."""
    return desktop_page(new_nonce(), appearance, theme)


def desktop_page(nonce: str, appearance: str = "system", theme: str = "kor") -> str:
    html = (PAGE_DIR / "index.html").read_text(encoding="utf-8")
    # Written into the first markup, so the first paint already has the look (no flash).
    look = appearance if appearance in ("system", "dark", "light") else "system"
    html = html.replace("__APPEARANCE__", look)
    html = html.replace("__THEME__", theme if theme in WINDOW_THEMES else "kor")
    style = (PAGE_DIR / "app.css").read_text(encoding="utf-8") + "\n" + brand_css()
    script = (PAGE_DIR / "app.js").read_text(encoding="utf-8")
    html = html.replace("__STYLE__", style).replace("__SCRIPT__", script)
    html = html.replace("<title>Anka</title>", f"<title>{escape(brand_title())}</title>")
    html = html.replace("__POLICY__", content_security_policy(nonce))
    return html.replace(NONCE_MARK, nonce)
