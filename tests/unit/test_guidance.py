# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Project guidance from web addresses: fetched once, and a text counts only after a yes."""

import threading
from http.server import HTTPServer

import pytest

from anka.agent import guidance as module
from anka.agent.guidance import MAX_GUIDANCE, GuidanceStore
from anka.agent.prompts import GUIDANCE_HEAD, build_system_prompt
from anka.agent.sources import SourceError
from tests.unit.test_console import (
    choosing,  # noqa: F401
    console_shell,  # noqa: F401
)
from tests.unit.test_web_sources import _page_handler


class Page:
    """A stand-in page: returns the text it holds now, and records the calls."""

    def __init__(self, text):
        self.text = text
        self.calls = 0

    def __call__(self, url, host):
        self.calls += 1
        return self.text


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    project = tmp_path / "project"
    project.mkdir()
    return project


URL = "https://guide.example.com/style"


def test_a_fetched_text_waits_for_a_yes_and_counts_only_after_it(world):
    store = GuidanceStore(world)
    store.add(URL, fetch=Page("Use tabs.\n"))
    assert store.active() == []
    store.accept(URL)
    assert [item.accepted for item in store.active()] == ["Use tabs.\n"]


def test_a_change_on_the_page_waits_and_the_accepted_text_stays(world):
    store = GuidanceStore(world)
    store.add(URL, fetch=Page("Use tabs.\n"))
    store.accept(URL)
    store.refresh(URL, fetch=Page("Use spaces.\n"))
    assert [item.accepted for item in store.active()] == ["Use tabs.\n"]
    store.accept(URL)
    assert [item.accepted for item in store.active()] == ["Use spaces.\n"]


def test_nothing_waits_for_a_yes_means_nothing_to_accept(world):
    store = GuidanceStore(world)
    store.add(URL, fetch=Page("Use tabs.\n"))
    store.accept(URL)
    with pytest.raises(SourceError, match="Nothing new"):
        store.accept(URL)


def test_an_address_that_is_not_a_web_address_is_refused_before_any_fetch(world):
    page = Page("x")
    with pytest.raises(SourceError):
        GuidanceStore(world).add("file:///etc/passwd", fetch=page)
    assert page.calls == 0


def test_the_same_address_twice_and_too_many_are_refused(world):
    store = GuidanceStore(world)
    store.add(URL, fetch=Page("a"))
    with pytest.raises(SourceError, match="kept already"):
        store.add(URL, fetch=Page("a"))
    for number in range(1, MAX_GUIDANCE):
        store.add(f"https://guide.example.com/{number}", fetch=Page("a"))
    with pytest.raises(SourceError, match="most"):
        store.add("https://guide.example.com/more", fetch=Page("a"))


def test_a_failed_fetch_keeps_nothing(world):
    def broken(url, host):
        raise OSError("no route")

    with pytest.raises(SourceError, match="could not be read"):
        GuidanceStore(world).add(URL, fetch=broken)
    assert GuidanceStore(world).all() == []


def test_the_guidance_is_kept_outside_the_project(world):
    store = GuidanceStore(world)
    store.add(URL, fetch=Page("a"))
    assert store.path.is_relative_to(world.parent / "config")
    assert not any(world.iterdir())


def test_the_real_reader_fetches_a_local_page_once(world):
    server = HTTPServer(("127.0.0.1", 0), _page_handler({"/g": (200, "<p>Use tabs</p>")}))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/g"
        item = GuidanceStore(world).add(url)
    finally:
        server.shutdown()
    assert "Use tabs" in item.proposed


def test_only_accepted_guidance_reaches_the_prompt(world):
    prompt = build_system_prompt(world, [], {}, guidance=[(URL, "Use tabs.")])
    assert GUIDANCE_HEAD in prompt and "Use tabs." in prompt
    assert GUIDANCE_HEAD not in build_system_prompt(world, [], {}, guidance=[])


def test_the_guidance_command_fetches_only_after_a_yes(console_shell, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    page = Page("Use tabs.\n")
    monkeypatch.setattr(module, "_fetch", page)
    choosing(monkeypatch, console_shell, "no")
    console_shell.run(f"/guidance add {URL}")
    assert page.calls == 0
    choosing(monkeypatch, console_shell, "yes")
    assert "after your yes" in console_shell.run(f"/guidance add {URL}")
    assert "waiting for your yes" in console_shell.run("/guidance")
    console_shell.agent._write_system_prompt()
    assert "Use tabs." not in console_shell.agent.system_prompt
    choosing(monkeypatch, console_shell, "yes")
    assert "Counts now" in console_shell.run("/guidance accept 1")
    console_shell.agent._write_system_prompt()
    assert "Use tabs." in console_shell.agent.system_prompt


def test_the_guidance_command_refuses_a_bad_number(console_shell):  # noqa: F811
    with pytest.raises(RuntimeError, match="There is no address 4"):
        console_shell.run("/guidance accept 4")
