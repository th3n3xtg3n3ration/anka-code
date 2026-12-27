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
from typing import Optional, Tuple

from anka.cli import language, update
from anka.cli.language import t
from anka.desktop import menubar
from anka.desktop.install import install_command
from anka.desktop.single import Keeper


class DesktopError(RuntimeError):
    """Anka Desktop cannot open here; the message says what to do."""


HOTKEY_UNSUPPORTED = (
    "This desktop cannot listen for keys. Bind the command anka desktop --ask to a key in its "
    "keyboard settings."
)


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
    from anka.company import brand

    window = webview.create_window(
        brand.title("Anka Desktop"),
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
    listener = _start_key(webview, api)
    # The icon in the menu bar or the tray, only when the user switched it on (anka/desktop/menubar.py).
    bar = menubar.start_if_wanted(
        api.show, lambda: (api.show(), window.destroy()), api.ask_update, _menu_status
    )
    try:
        webview.start()
    except webview.errors.WebViewException as exc:  # Linux without GTK or Qt, for one.
        raise DesktopError(str(exc)) from exc
    finally:
        if listener is not None:
            listener.stop()
        if bar is not None:
            bar.stop()
        api._shutdown()
        keeper.stop()


def _start_key(webview: object, api: object) -> Optional[object]:
    """The key that opens the small panel from any app, while this window runs."""
    from anka.desktop import ask, hotkey

    if sys.platform not in ("win32", "darwin", "linux"):
        return None
    try:
        saved = hotkey.saved()
        if not saved:
            return None
        combo = hotkey.parse(saved)
    except (hotkey.HotkeyError, OSError):
        return None

    def open_panel() -> None:
        project = ask.last_project()
        if project is None:
            return
        webview.create_window(  # type: ignore[attr-defined]
            "Anka",
            html=ask.page(project),
            js_api=ask.AskApi(project),
            width=480,
            height=150,
            resizable=False,
        )

    if sys.platform == "linux":
        listener = hotkey.X11Hotkey(combo, open_panel)
    elif sys.platform == "darwin":
        listener = hotkey.CarbonHotkey(combo, open_panel)
    else:
        listener = hotkey.HotkeyListener(combo, open_panel)
    result = listener.start()
    if result == "unsupported":
        # Wayland, or no display: the desktop's own shortcut settings must start the panel.
        print(t(HOTKEY_UNSUPPORTED), file=sys.stderr)
        return None
    if result:
        # Another program holds the key: the window says so once, in the terminal that started it.
        print(t("Another app holds the key {key}. Choose another key.", key=saved), file=sys.stderr)
        return None
    return listener


def _menu_status() -> Tuple[int, int, str]:
    """What the icon's menu says: the runs that go on, the ones that wait, and a newer version."""
    running, waiting = menubar.counts()
    return running, waiting, update.notice(update.personal_setting())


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
