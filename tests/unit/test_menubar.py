# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The icon of Anka Desktop in the menu bar or the tray (anka/desktop/menubar.py).

No test here touches the real menu bar or tray: the operating system's modules are stand-ins
that the test passes in, and the real importer is never used.
"""

from __future__ import annotations

import json
import types
from pathlib import Path
from typing import Any, Dict, List

import pytest

from anka.cli import language
from anka.desktop import menubar


@pytest.fixture(autouse=True)
def config_home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "config"
    home.mkdir()
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(home))
    yield home
    language.use("en")


class Missing(Exception):
    pass


def importer_with(modules: Dict[str, Any]):
    """An importer that knows only the stand-in modules given; any other name is missing."""
    seen: List[str] = []

    def load(name: str):
        seen.append(name)
        if name in modules:
            return modules[name]
        raise ImportError(name)

    load.seen = seen  # type: ignore[attr-defined]
    return load


# Stand-ins for pyobjc and pythonnet ------------------------------------------------


class FakeItem:
    def __init__(self, title: str = "", action: str = "", key: str = "") -> None:
        self.title, self.action, self.key = title, action, key
        self.target = None
        self.enabled = True

    def initWithTitle_action_keyEquivalent_(self, title, action, key):
        self.title, self.action, self.key = title, action, key
        return self

    def setTarget_(self, target):
        self.target = target

    def setEnabled_(self, value):
        self.enabled = bool(value)

    def setTitle_(self, title):
        self.title = title

    def setAction_(self, action):
        self.action = action


class FakeMenu:
    def __init__(self) -> None:
        self.items: List[FakeItem] = []
        self.delegate = None

    def init(self):
        return self

    def setDelegate_(self, delegate):
        self.delegate = delegate

    def addItem_(self, item):
        self.items.append(item)

    def removeAllItems(self):
        self.items = []


class FakeStatusItem:
    def __init__(self) -> None:
        self.title = ""
        self.menu = None
        self.tooltip = ""

    def setTitle_(self, title):
        self.title = title

    def setMenu_(self, menu):
        self.menu = menu

    def setToolTip_(self, text):
        self.tooltip = text

    def button(self):
        return self


class FakeStatusBar:
    def __init__(self) -> None:
        self.items: List[FakeStatusItem] = []

    def statusItemWithLength_(self, _length):
        item = FakeStatusItem()
        self.items.append(item)
        return item

    def removeStatusItem_(self, item):
        self.items.remove(item)


class FakeAppKit:
    def __init__(self) -> None:
        self.bar = FakeStatusBar()
        self.NSStatusBar = types.SimpleNamespace(systemStatusBar=lambda: self.bar)
        self.NSMenu = types.SimpleNamespace(alloc=lambda: FakeMenu())
        self.NSMenuItem = types.SimpleNamespace(alloc=lambda: FakeItem())
        self.NSVariableStatusItemLength = -1


class FakeNSObject:
    """pyobjc's base class: alloc() and init() give the object; methods named with _ are selectors."""

    @classmethod
    def alloc(cls):
        return cls()

    def init(self):
        return self


def mac_stand_ins():
    appkit = FakeAppKit()
    foundation = types.SimpleNamespace(NSObject=FakeNSObject)
    objc = types.SimpleNamespace()
    return {"AppKit": appkit, "Foundation": foundation, "objc": objc}, appkit


class FakeWinIcon:
    """The .NET names: System.Windows.Forms.NotifyIcon has Visible, Text and ContextMenuStrip."""

    def __init__(self) -> None:
        self.Visible = False
        self.Text = ""
        self.ContextMenuStrip = None
        self.disposed = False

    def Dispose(self):
        self.disposed = True


class FakeForms:
    def __init__(self) -> None:
        self.icons: List[FakeWinIcon] = []
        self.menus: List[FakeMenuStrip] = []

    def make_icon(self):
        icon = FakeWinIcon()
        self.icons.append(icon)
        return icon


class FakeMenuStrip:
    def __init__(self) -> None:
        self.items: List[tuple] = []

    def Add(self, text, _image, handler):
        self.items.append((text, handler))

    def Clear(self):
        self.items = []


# Platforms ---------------------------------------------------------------------


def test_linux_and_missing_libraries_show_nothing_and_ask_no_mac_or_windows_module():
    load = importer_with({})
    assert menubar.backend("linux", load) == ""
    assert "AppKit" not in load.seen and "clr" not in load.seen
    load = importer_with({})
    assert menubar.backend("darwin", load) == ""  # pyobjc is not installed
    load = importer_with({})
    assert menubar.backend("win32", load) == ""  # pythonnet is not installed


def test_macos_uses_pyobjc_and_windows_uses_pythonnet_when_they_are_there():
    mac, _ = mac_stand_ins()
    assert menubar.backend("darwin", importer_with(mac)) == "macos"
    assert menubar.backend("win32", importer_with({"clr": object()})) == "windows"


def test_start_without_a_backend_returns_false_and_makes_nothing():
    bar = menubar.MenuBar(lambda: None, lambda: None, lambda: None, lambda: (0, 0, ""))
    assert bar.start(platform="linux", importer=importer_with({})) is False
    assert bar.active is False


# Off by default ------------------------------------------------------------------


def test_the_menu_bar_is_off_until_the_user_switches_it_on(config_home):
    assert menubar.wanted() is False
    (config_home / "anka.yaml").write_text("menu_bar: true\n", encoding="utf-8")
    assert menubar.wanted() is True


def test_start_if_wanted_does_nothing_when_off(monkeypatch):
    calls = []
    monkeypatch.setattr(menubar, "MenuBar", lambda *a, **k: calls.append(a))
    assert menubar.start_if_wanted(lambda: None, lambda: None, lambda: None) is None
    assert calls == []


# What the menu says ----------------------------------------------------------------


def test_the_menu_says_what_runs_what_waits_and_offers_open_and_quit():
    lines = menubar.menu_lines(0, 0, "")
    assert lines[0].text == "Nothing runs."
    assert [item.key for item in lines if item.key] == ["open", "quit"]
    lines = menubar.menu_lines(2, 1, "")
    assert "Running: 2" in lines[0].text and "Waiting for you: 1" in lines[1].text


def test_the_update_line_appears_only_when_a_newer_version_is_there():
    assert all(item.key != "update" for item in menubar.menu_lines(0, 0, ""))
    items = menubar.menu_lines(0, 0, "A new version is there: 0.41.0.")
    update = [item for item in items if item.key == "update"]
    assert len(update) == 1
    assert update[0].text == "A new version is there: update"


# The macOS adapter, with stand-ins -------------------------------------------------


def test_macos_shows_the_status_item_and_its_menu_with_stand_ins():
    modules, appkit = mac_stand_ins()
    calls: List[str] = []
    bar = menubar.MenuBar(
        lambda: calls.append("open"),
        lambda: calls.append("quit"),
        lambda: calls.append("update"),
        lambda: (2, 1, "A new version is there: 0.41.0."),
    )
    assert bar.start(platform="darwin", importer=importer_with(modules)) is True
    assert len(appkit.bar.items) == 1
    item = appkit.bar.items[0]
    assert item.menu is not None and "Anka" in item.title
    titles = [entry.title for entry in item.menu.items]
    assert "Open Anka Desktop" in titles and "Quit" in titles
    assert "A new version is there: update" in titles
    bar.stop()
    assert appkit.bar.items == []


def test_macos_menu_clicks_call_the_callbacks_and_nothing_else():
    modules, appkit = mac_stand_ins()
    calls: List[str] = []
    bar = menubar.MenuBar(
        lambda: calls.append("open"),
        lambda: calls.append("quit"),
        lambda: calls.append("update"),
        lambda: (0, 0, "A new version is there: 0.41.0."),
    )
    bar.start(platform="darwin", importer=importer_with(modules))
    by_title = {entry.title: entry for entry in appkit.bar.items[0].menu.items}
    for title in ("Open Anka Desktop", "Quit", "A new version is there: update"):
        entry = by_title[title]
        getattr(entry.target, entry.action.replace(":", "_"))(None)
    assert calls == ["open", "quit", "update"]


def test_the_counts_are_read_again_each_time_the_menu_opens():
    modules, appkit = mac_stand_ins()
    state = {"now": (0, 0, "")}
    bar = menubar.MenuBar(lambda: None, lambda: None, lambda: None, lambda: state["now"])
    bar.start(platform="darwin", importer=importer_with(modules))
    state["now"] = (3, 2, "")
    menu = appkit.bar.items[0].menu
    menu.delegate.menuNeedsUpdate_(menu)  # what AppKit calls before the menu opens
    texts = [entry.title for entry in appkit.bar.items[0].menu.items]
    assert "Running: 3" in texts[0] and "Waiting for you: 2" in texts[1]


# The Windows adapter, with stand-ins -----------------------------------------------


def test_windows_tray_icon_and_menu_with_stand_ins():
    forms = FakeForms()
    menu_made: List[FakeMenuStrip] = []

    def make_menu():
        strip = FakeMenuStrip()
        menu_made.append(strip)
        return strip

    modules = {
        "clr": types.SimpleNamespace(AddReference=lambda name: None),
        "System.Windows.Forms": types.SimpleNamespace(
            NotifyIcon=forms.make_icon, ContextMenuStrip=make_menu
        ),
    }
    calls: List[str] = []
    bar = menubar.MenuBar(
        lambda: calls.append("open"),
        lambda: calls.append("quit"),
        lambda: calls.append("update"),
        lambda: (1, 0, ""),
    )
    assert bar.start(platform="win32", importer=importer_with(modules)) is True
    icon = forms.icons[0]
    assert icon.Visible is True and "Anka" in icon.Text
    texts = [text for text, _handler in menu_made[0].items]
    assert "Open Anka Desktop" in texts and "Quit" in texts and "Running: 1" in texts[0]
    handler = dict(menu_made[0].items)["Quit"]
    reads = len(menu_made)  # one menu per refresh
    handler(None, None)
    assert calls == ["quit"]
    assert len(menu_made) == reads + 1  # the counts are read again after the choice
    bar.stop()
    assert icon.disposed is True


# The live counts -----------------------------------------------------------------------


def test_counts_read_the_live_runs_of_every_project_and_skip_dead_ones(config_home, monkeypatch):
    folder = config_home / "live"
    folder.mkdir()
    alive = {"pid": 1234, "workspace": "/a", "waiting": None}
    waiting = {"pid": 1235, "workspace": "/b", "waiting": {"text": "allow?"}}
    dead = {"pid": 999999, "workspace": "/c", "waiting": None}
    for name, doc in (("a.json", alive), ("b.json", waiting), ("c.json", dead)):
        (folder / name).write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setattr(menubar, "pid_alive", lambda pid: pid != 999999)
    assert menubar.counts() == (2, 1)


def test_the_desktop_page_knows_the_update_ask_from_the_menu():
    text = (Path(menubar.__file__).parent / "page" / "app.js").read_text(encoding="utf-8")
    assert "update_ask" in text
