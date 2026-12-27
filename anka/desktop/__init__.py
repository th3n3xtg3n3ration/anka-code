# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Anka Desktop: a window with projects, conversations, changes and specs.

The window is pywebview's, and it shows one page that is kept inside the program. Each open
project has its own `anka acp` engine, so the page is only a view: the work, the approvals and
the sandbox are the engine's. pywebview is an optional extra; `anka desktop` offers to install it.
"""

from __future__ import annotations

import os
import shlex
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from anka.cli import language, update
from anka.cli.language import t
from anka.desktop.install import install_command
from anka.desktop.single import Keeper


class DesktopError(RuntimeError):
    """Anka Desktop cannot open here; the message says what to do."""


def run(folder: Optional[Path] = None) -> None:
    """Open the window and serve it until it is closed."""
    try:
        import webview
    except ImportError as exc:
        command = " ".join(shlex.quote(part) for part in install_command())
        hint = t("Anka Desktop needs pywebview. Install it with: {command}", command=command)
        raise DesktopError(hint) from exc
    from anka.desktop import single
    from anka.desktop.api import Api, personal_appearance
    from anka.desktop.page import render

    language.load()
    if single.ask_shown(str(folder) if folder is not None else ""):
        return  # The window that is open came back; a second one would only compete with it.
    api = Api(folder=folder)
    window = webview.create_window(
        "Anka Desktop",
        html=render(personal_appearance()),
        js_api=api,
        width=1200,
        height=800,
        min_size=(420, 480),
    )
    api._window = window  # Set after creation: pywebview needs the api to make the window.
    # pywebview lets the window close unless this returns False: work may go on hidden.
    window.events.closing += api.on_closing
    keeper = Keeper(api.show)
    try:
        keeper.start()
        api._keeper = keeper
    except OSError:
        pass  # Without the lock a second start opens a second window: the old behaviour.
    api.watch_idle()
    update.look_in_background(update.personal_setting(), window=True)
    try:
        webview.start()
    except webview.errors.WebViewException as exc:  # Linux without GTK or Qt, for one.
        raise DesktopError(str(exc)) from exc
    finally:
        api._shutdown()
        keeper.stop()


def end_process(wait: float = 2.0) -> None:
    """End the process of a closed window, also when pywebview still waits for its page.

    A call of the page that ends while the window goes away waits for ever for an answer, in a
    thread that would keep the process alive. Everything of ours has ended in ``run`` by then.
    """
    deadline = time.monotonic() + wait
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and not thread.daemon:
            thread.join(max(0.0, deadline - time.monotonic()))
            if thread.is_alive():
                sys.stdout.flush()
                sys.stderr.flush()
                os._exit(0)


__all__ = ["DesktopError", "end_process", "run"]
