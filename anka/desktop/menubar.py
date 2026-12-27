# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""An icon of Anka Desktop in the menu bar (macOS) or the tray (Windows), when the user switched it on.

The icon shows what runs and what waits for the user, and offers Open, Quit, and, when a newer
version is there, an update line. The update line only opens the window at its question: the
update runs only when the user says so there. The icon uses what pywebview already brings (pyobjc
on macOS, pythonnet on Windows); nothing is added. On Linux, or without those libraries, no icon
is shown and nothing else changes.

It is off until the setting `menu_bar` is true in the user's own settings.
"""

from __future__ import annotations

import importlib
import json
import sys
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from anka.cli.config.manager import ConfigManager
from anka.cli.language import t
from anka.execution.process import pid_alive
from anka.screen.live import LIVE_FOLDER
from anka.workspace import config_root


@dataclass(frozen=True)
class Line:
    """One line of the menu: its words, and the action it starts ("" for a line that only tells)."""

    text: str
    key: str = ""


Status = Tuple[int, int, str]


def wanted() -> bool:
    """The user's own switch; a settings file that does not load keeps the icon off."""
    try:
        return bool(ConfigManager(workspace_path=config_root()).load_config().menu_bar)
    except Exception:
        return False


def backend(
    platform: Optional[str] = None, importer: Callable[[str], Any] = importlib.import_module
) -> str:
    """ "macos", "windows" or "" (no icon here): the libraries pywebview brings must be there."""
    system = platform or sys.platform
    try:
        if system == "darwin":
            importer("AppKit")
            importer("Foundation")
            importer("objc")
            return "macos"
        if system == "win32":
            importer("clr")
            return "windows"
    except ImportError:
        return ""
    return ""


def counts() -> Tuple[int, int]:
    """(runs that go on now, runs that wait for the user), of every project on this computer."""
    running = waiting = 0
    folder = config_root() / LIVE_FOLDER
    try:
        places = sorted(folder.glob("*.json"))
    except OSError:
        return 0, 0
    for place in places[:200]:
        try:
            if place.is_symlink() or place.stat().st_size > 1024 * 1024:
                continue
            doc = json.loads(place.read_text(encoding="utf-8"))
            pid = int(doc.get("pid"))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        if not pid_alive(pid):
            continue
        running += 1
        if doc.get("waiting"):
            waiting += 1
    return running, waiting


def menu_lines(running: int, waiting: int, newer: str) -> List[Line]:
    """The menu as words: what runs, what waits, Open, the update when there is one, Quit."""
    lines = [Line(t("Running: {count}", count=running) if running else t("Nothing runs."))]
    if waiting:
        lines.append(Line(t("Waiting for you: {count}", count=waiting)))
    lines.append(Line(t("Open Anka Desktop"), "open"))
    if newer:
        lines.append(Line(t("A new version is there: update"), "update"))
    lines.append(Line(t("Quit"), "quit"))
    return lines


class MenuBar:
    """The icon, its menu and its refresh. The callbacks run on the window's side of the program."""

    def __init__(
        self,
        open_: Callable[[], None],
        quit_: Callable[[], None],
        update_: Callable[[], None],
        status: Callable[[], Status],
    ) -> None:
        self._actions = {"open": open_, "quit": quit_, "update": update_}
        self._status = status
        self._shown: Optional[Any] = None
        self.active = False

    def start(
        self,
        platform: Optional[str] = None,
        importer: Callable[[str], Any] = importlib.import_module,
    ) -> bool:
        """True when an icon is shown; False (and nothing touched) where no library or system fits."""
        kind = backend(platform, importer)
        if not kind:
            return False
        self._shown = (
            _Macos(importer, self.refresh) if kind == "macos" else _Windows(importer, self.refresh)
        )
        self.active = True
        self.refresh()
        return True

    def refresh(self) -> None:
        if self._shown is None:
            return
        running, waiting, newer = self._status()
        self._shown.show(menu_lines(running, waiting, newer), self._actions)

    def stop(self) -> None:
        if self._shown is not None:
            self._shown.stop()
        self._shown = None
        self.active = False


def start_if_wanted(
    open_: Callable[[], None],
    quit_: Callable[[], None],
    update_: Callable[[], None],
    status: Optional[Callable[[], Status]] = None,
) -> Optional[MenuBar]:
    """Shows the icon when the user switched it on; None when off or when no icon can be shown."""
    if not wanted():
        return None
    bar = MenuBar(open_, quit_, update_, status or _default_status)
    return bar if bar.start() else None


def _default_status() -> Status:
    running, waiting = counts()
    return running, waiting, ""


_TARGETS: Dict[int, Any] = {}


def _target_class(foundation: Any) -> Any:
    """The Objective-C target of a menu item: one class per process, made the first time."""
    key = id(foundation)
    if key not in _TARGETS:

        class Target(foundation.NSObject):  # type: ignore[misc, name-defined]
            callback: Callable[[], None]
            opening: Callable[[], None]

            def fire_(self, _sender: Any) -> None:  # the selector "fire:"
                self.callback()

            def menuNeedsUpdate_(self, _menu: Any) -> None:  # the menu delegate: before it opens
                self.opening()

        _TARGETS[key] = Target
    return _TARGETS[key]


class _Macos:
    """The status item of the menu bar, through pyobjc (AppKit)."""

    def __init__(self, importer: Callable[[str], Any], refresh: Callable[[], None]) -> None:
        self._appkit = importer("AppKit")
        self._refresh = refresh
        self._target = _target_class(importer("Foundation"))
        self._item: Any = None
        self._targets: List[Any] = []

    def show(self, lines: List[Line], actions: Dict[str, Callable[[], None]]) -> None:
        bar = self._appkit.NSStatusBar.systemStatusBar()
        if self._item is None:
            self._item = bar.statusItemWithLength_(self._appkit.NSVariableStatusItemLength)
        self._item.button().setTitle_("Anka")
        self._item.button().setToolTip_("Anka Desktop")
        menu = self._appkit.NSMenu.alloc().init()
        self._targets = []
        opening = self._target.alloc().init()
        opening.opening = self._refresh  # The counts are read again each time the menu opens.
        self._targets.append(opening)
        menu.setDelegate_(opening)
        for line in lines:
            entry = self._appkit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
                line.text, "fire:" if line.key else None, ""
            )
            if line.key:
                target = self._target.alloc().init()
                target.callback = actions[line.key]
                self._targets.append(target)  # Kept alive: the menu only holds it weakly.
                entry.setTarget_(target)
                entry.setAction_("fire:")
            else:
                entry.setEnabled_(False)
            menu.addItem_(entry)
        self._item.setMenu_(menu)

    def stop(self) -> None:
        if self._item is not None:
            self._appkit.NSStatusBar.systemStatusBar().removeStatusItem_(self._item)
        self._item = None


class _Windows:
    """The tray icon, through pythonnet (System.Windows.Forms)."""

    def __init__(self, importer: Callable[[str], Any], refresh: Callable[[], None]) -> None:
        importer("clr").AddReference("System.Windows.Forms")
        self._forms = importer("System.Windows.Forms")
        self._refresh = refresh  # After each choice the counts are read again: the tray has no opening event here.
        self._icon: Any = None

    def show(self, lines: List[Line], actions: Dict[str, Callable[[], None]]) -> None:
        if self._icon is None:
            self._icon = self._forms.NotifyIcon()
            self._icon.Visible = True
            self._icon.Text = "Anka Desktop"
        menu = self._forms.ContextMenuStrip()
        for line in lines:
            if line.key:
                menu.Add(line.text, None, _ask(actions[line.key], self._refresh))
            else:
                menu.Add(line.text, None, lambda _sender, _event: None)
        self._icon.ContextMenuStrip = menu

    def stop(self) -> None:
        if self._icon is not None:
            self._icon.Visible = False
            self._icon.Dispose()
        self._icon = None


def _ask(action: Callable[[], None], refresh: Callable[[], None]) -> Callable[[Any, Any], None]:
    """The tray calls its handler on the window's own thread; the action runs there, at once."""

    def handler(_sender: Any, _event: Any) -> None:
        action()
        refresh()

    return handler
