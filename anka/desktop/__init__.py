"""Anka Desktop: a window with projects, conversations, changes and specs.

The window is pywebview's, and it shows one page that is kept inside the program. Each open
project has its own `anka acp` engine, so the page is only a view: the work, the approvals and
the sandbox are the engine's. pywebview is an optional extra: `pip install "anka-code[desktop]"`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from anka.cli import language
from anka.cli.language import t


class DesktopError(RuntimeError):
    """Anka Desktop cannot open here; the message says what to do."""


def run(folder: Optional[Path] = None) -> None:
    """Open the window and serve it until it is closed."""
    try:
        import webview
    except ImportError as exc:
        hint = t("Anka Desktop needs pywebview. Install it with: pip install 'anka-code[desktop]'")
        raise DesktopError(hint) from exc
    from anka.desktop.api import Api
    from anka.desktop.page import render

    language.load()
    api = Api(folder=folder)
    window = webview.create_window(
        "Anka Desktop",
        html=render(),
        js_api=api,
        width=1200,
        height=800,
        min_size=(900, 600),
    )
    api._window = window  # Set after creation: pywebview needs the api to make the window.
    try:
        webview.start()
    finally:
        api._shutdown()


__all__ = ["DesktopError", "run"]
