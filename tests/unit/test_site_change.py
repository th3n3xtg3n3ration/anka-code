# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Changing a written site by words: whole files, checked, shown as a diff, written over the old."""

from pathlib import Path

import pytest

from anka.agent import site, site_change


def _site(root: Path) -> None:
    (root / "site").mkdir()
    (root / "site" / "index.html").write_text("<h1>Bakery</h1>\n", encoding="utf-8")
    (root / "site" / "style.css").write_text("h1 { color: red; }\n", encoding="utf-8")


def test_parse_takes_only_the_known_files_and_their_new_text(tmp_path):
    reply = "## FILE: style.css\nh1 { color: green; }\n## FILE: other.js\nalert(1)\n"
    assert site_change.parse(reply) == {"style.css": "h1 { color: green; }\n"}


def test_parse_refuses_a_page_that_loads_code_from_outside():
    reply = '## FILE: index.html\n<script src="https://example.com/x.js"></script>\n'
    with pytest.raises(ValueError):
        site_change.parse(reply)


def test_parse_of_an_empty_reply_changes_nothing():
    assert site_change.parse("I cannot do that.") == {}


def test_diff_shows_only_changed_files(tmp_path):
    old = {"index.html": "a\n", "style.css": "b\n"}
    new = {"index.html": "a\n", "style.css": "c\n"}
    lines = site_change.diff(old, new)
    assert any(line.startswith("-b") for line in lines)
    assert not any("index.html" in line for line in lines)


def test_write_over_writes_only_changed_files(tmp_path):
    _site(tmp_path)
    old = site_change.current(tmp_path)
    written = site_change.write_over(
        tmp_path, {"style.css": "x\n", "index.html": old["index.html"]}, old
    )
    assert written == ["site/style.css"]
    assert (tmp_path / "site" / "style.css").read_text() == "x\n"
    assert (tmp_path / "site" / "index.html").read_text() == "<h1>Bakery</h1>\n"


def test_write_over_puts_the_first_file_back_when_the_second_fails(tmp_path, monkeypatch):
    _site(tmp_path)
    old = site_change.current(tmp_path)
    real = site_change.atomic_write
    calls = []

    def failing(path, data):
        calls.append(path.name)
        if path.name == "style.css":
            raise OSError("disk full")
        real(path, data)

    monkeypatch.setattr(site_change, "atomic_write", failing)
    new = {"index.html": "<h1>New</h1>\n", "style.css": "x\n"}
    with pytest.raises(OSError):
        site_change.write_over(tmp_path, new, old)
    assert (tmp_path / "site" / "index.html").read_text() == old["index.html"]


def test_current_needs_the_site_first(tmp_path):
    with pytest.raises(ValueError):
        site_change.current(tmp_path)
    assert site.FILES == ("index.html", "style.css")
