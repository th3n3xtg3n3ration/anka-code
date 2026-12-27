# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Pages, panels and commands a plugin brings as data: read, refused when wrong, shown first."""

import json
import os

import pytest

from anka.agent import plugin_views
from anka.agent.plugin_views import Command, Page, parse
from anka.cli import language
from anka.cli import plugin_view_console as console
from anka.cli import plugins as install
from anka.cli.plugins import PluginError
from tests.unit.test_plugins import git, make_repo

GOOD = {
    "pages": [{"name": "counter", "title": "Counter", "file": "pages/counter.html"}],
    "panels": [
        {"name": "status", "title": "Status", "rows": [{"label": "Tests", "text": "make test"}]}
    ],
    "commands": [{"name": "todo", "title": "Add a todo", "prompt": "Add a todo: {text}"}],
}
PAGE_HTML = "<!doctype html><html><body><button>Count</button></body></html>"


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    language.load()
    return tmp_path / "config"


def views_of(data):
    return parse("tools", json.dumps(data).encode("utf-8"))


def test_the_good_views_are_read_and_listed_by_name():
    views = views_of(GOOD)
    assert views.problems == ()
    assert [p.name for p in views.pages] == ["counter"]
    assert views.panels[0].rows == (("Tests", "make test"),)
    assert views.commands[0].prompt == "Add a todo: {text}"
    assert views.shows() == ("page counter", "panel status", "command todo")


def test_no_views_file_is_no_views():
    assert parse("tools", b"") == plugin_views.Views()


@pytest.mark.parametrize(
    "data",
    [
        b"not json",
        b"[1, 2]",
        b"\xff\xfe",
        json.dumps({"pages": "nope"}).encode(),
    ],
)
def test_a_broken_file_gives_a_reason_and_nothing_else(data):
    views = parse("tools", data)
    assert views.shows() == () and views.problems


@pytest.mark.parametrize(
    "item",
    [
        {"name": "../evil", "title": "x", "file": "pages/x.html"},
        {"name": "Counter", "title": "x", "file": "pages/Counter.html"},
        {"name": "counter", "title": "x", "file": "../counter.html"},
        {"name": "counter", "title": "x", "file": "pages/other.html"},
        {"name": "counter", "title": "x", "file": "pages/counter.js"},
        {"name": "counter", "title": "", "file": "pages/counter.html"},
        {"name": "counter", "title": "bad\x07title", "file": "pages/counter.html"},
        {"name": "counter", "title": "x" * 301, "file": "pages/counter.html"},
    ],
)
def test_a_bad_page_is_left_out(item):
    views = views_of({"pages": [item]})
    assert views.pages == () and views.problems


@pytest.mark.parametrize(
    "prompt",
    ["no place", "{text} and {text}", "{0} {text}", "{text} {other}", "a {text", "", "x" * 1001],
)
def test_a_bad_prompt_is_left_out(prompt):
    views = views_of({"commands": [{"name": "t", "title": "T", "prompt": prompt}]})
    assert views.commands == () and views.problems


def test_a_panel_row_must_be_text_and_not_too_many():
    bad_rows = [
        "a string",
        [{"label": "a", "text": 5}],
        [{"label": "a", "text": "b"}] * 21,
    ]
    for rows in bad_rows:
        views = views_of({"panels": [{"name": "p", "title": "P", "rows": rows}]})
        assert views.panels == () and views.problems


def test_a_repeated_name_is_refused_once_and_too_many_items_are_cut():
    views = views_of({"commands": [{"name": "t", "title": "A", "prompt": "a {text}"}] * 2})
    assert len(views.commands) == 1 and any("repeated" in p for p in views.problems)
    many = {"commands": [{"name": f"c{n}", "title": "C", "prompt": "x {text}"} for n in range(15)]}
    views = views_of(many)
    assert len(views.commands) == 12 and any("left out" in p for p in views.problems)


def test_the_user_words_fill_the_prompt_in_one_line_and_are_capped():
    command = Command("tools", "todo", "Add", "Add a todo: {text}")
    assert plugin_views.filled(command, "buy\nmilk   now") == "Add a todo: buy milk now"
    assert len(plugin_views.filled(command, "x" * 5000)) <= 1000 + len("Add a todo: ")


def test_a_page_is_read_from_its_plugin_folder_only(tmp_path):
    folder = tmp_path / "tools"
    (folder / "pages").mkdir(parents=True)
    (folder / "pages" / "counter.html").write_text(PAGE_HTML, encoding="utf-8")
    page = Page("tools", "counter", "Counter", "pages/counter.html")
    assert plugin_views.page_html(folder, page) == PAGE_HTML
    missing = Page("tools", "gone", "Gone", "pages/gone.html")
    assert plugin_views.page_html(folder, missing) == ""


def test_a_big_page_or_a_link_out_of_the_folder_is_refused(tmp_path):
    folder = tmp_path / "tools"
    (folder / "pages").mkdir(parents=True)
    (folder / "pages" / "big.html").write_text("x" * 60_001, encoding="utf-8")
    assert plugin_views.page_html(folder, Page("tools", "big", "B", "pages/big.html")) == ""
    outside = tmp_path / "secret.html"
    outside.write_text(PAGE_HTML, encoding="utf-8")
    if hasattr(os, "symlink"):
        try:
            os.symlink(outside, folder / "pages" / "link.html")
        except (OSError, NotImplementedError):
            return
        assert plugin_views.page_html(folder, Page("tools", "link", "L", "pages/link.html")) == ""


def test_the_install_lists_the_views_before_the_yes_and_records_them(tmp_path):
    repo = make_repo(
        tmp_path / "tools",
        {
            "plugin.yaml": "name: tools\n",
            "views.json": json.dumps(GOOD),
            "pages/counter.html": PAGE_HTML,
        },
    )
    proposal = install.prepare_add(str(repo))
    lines = install.describe(proposal)
    assert any("page counter" in line and "panel status" in line for line in lines)
    installed = install.apply(proposal)
    assert installed.shows == ("page counter", "panel status", "command todo")
    assert (installed.folder / "pages" / "counter.html").read_text(encoding="utf-8") == PAGE_HTML


def test_a_plugin_with_only_views_is_not_refused(tmp_path):
    repo = make_repo(tmp_path / "views", {"views.json": json.dumps(GOOD)})
    assert install.prepare_add(str(repo)).plugin.shows


def test_a_plugin_with_nothing_at_all_is_still_refused(tmp_path):
    with pytest.raises(PluginError):
        install.prepare_add(str(make_repo(tmp_path / "none", {"views.json": "{}"})))


def test_the_install_copies_only_the_html_pages_of_the_pages_folder(tmp_path):
    repo = make_repo(
        tmp_path / "tools",
        {
            "views.json": json.dumps(GOOD),
            "pages/counter.html": PAGE_HTML,
            "pages/sub/deep.html": "<p>no</p>",
            "pages/readme.md": "no",
        },
    )
    proposal = install.prepare_add(str(repo))
    assert "pages/counter.html" in proposal.files
    assert "pages/sub/deep.html" not in proposal.files
    assert "pages/readme.md" not in proposal.files


def test_the_console_lists_opens_fills_and_never_runs(tmp_path, monkeypatch):
    repo = make_repo(
        tmp_path / "tools",
        {
            "plugin.yaml": "name: tools\n",
            "views.json": json.dumps(GOOD),
            "pages/counter.html": PAGE_HTML,
        },
    )
    install.apply(install.prepare_add(str(repo)))
    assert any("tools:counter" in line for line in console.listing())
    panel = console.run("panel tools:status")
    assert panel.lines == ["Status", "  Tests: make test"]
    filled = console.run("run tools:todo buy milk")
    assert filled.fill == "Add a todo: buy milk" and filled.opened is None
    opened = console.run("open tools:counter")
    assert opened.opened is not None and opened.opened.parent.name == "pages"
    assert "<button>" not in opened.opened.read_text(encoding="utf-8").split("</script>")[0]
    with pytest.raises(RuntimeError):
        console.run("open tools:nothere")
    with pytest.raises(RuntimeError):
        console.run("bogus")


def test_a_changed_views_file_is_shown_as_a_change_on_update(tmp_path):
    repo = make_repo(tmp_path / "tools", {"views.json": json.dumps(GOOD)})
    install.apply(install.prepare_add(str(repo)))
    changed = dict(GOOD, panels=[])
    (repo / "views.json").write_text(json.dumps(changed), encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "views")
    proposal = install.prepare_update("tools")
    assert any("views.json" in change for change in proposal.changes)
