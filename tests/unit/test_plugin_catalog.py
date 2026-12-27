# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Lists of plugins the user names: shown, picked, and reviewed like any plugin; bad ones refused."""

import json

import pytest
from typer.testing import CliRunner

from anka.agent import plugin_catalog
from anka.cli import language
from anka.cli import plugins as install
from anka.cli.main import app
from anka.cli.plugins import PluginError


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    # These tests read the user's lists only; the examples that ship with Anka have their own tests.
    monkeypatch.setattr(plugin_catalog, "BUNDLED", tmp_path / "no-examples.json")
    language.load()


def make_plugin(folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "plugin.yaml").write_text("name: tools\n", encoding="utf-8")
    (folder / "commands").mkdir(exist_ok=True)
    (folder / "commands" / "review.md").write_text("# Review\n\nLook.\n", encoding="utf-8")
    return folder


def write_list(path, plugins, **extra):
    path.write_text(json.dumps({"plugins": plugins, **extra}), encoding="utf-8")
    return path


def entry(source, name="tools", **more):
    return {"name": name, "source": str(source), "description": "Helpers", **more}


def test_a_list_is_kept_once_and_its_plugins_are_shown(tmp_path):
    source = make_plugin(tmp_path / "tools")
    listing = write_list(tmp_path / "list.json", [entry(source)])
    assert plugin_catalog.add(listing) == 1 and plugin_catalog.add(listing) == 1
    assert len(plugin_catalog.catalogs()) == 1
    found, problems = plugin_catalog.entries()
    assert [item.name for item in found] == ["tools"] and problems == []


def test_browse_lists_and_pick_installs_only_after_the_review(tmp_path):
    source = make_plugin(tmp_path / "tools")
    plugin_catalog.add(write_list(tmp_path / "list.json", [entry(source)]))
    runner = CliRunner()
    shown = runner.invoke(app, ["plugin", "browse"])
    assert "tools" in shown.output and "Helpers" in shown.output
    assert install.installed() == []
    declined = runner.invoke(app, ["plugin", "browse", "--pick", "tools"], input="n\n")
    assert "Did not install" in declined.output and install.installed() == []
    chosen = runner.invoke(app, ["plugin", "browse", "--pick", "tools", "--yes"])
    assert "Installed the plugin tools" in chosen.output
    assert [item.name for item in install.installed()] == ["tools"]


def test_a_withdrawn_or_bad_entry_is_not_shown_or_installed(tmp_path):
    source = make_plugin(tmp_path / "tools")
    plugin_catalog.add(
        write_list(
            tmp_path / "list.json",
            [
                entry(source, name="gone", withdrawn=True),
                entry(source, name="bad name!"),
                entry(source, name="fine"),
            ],
        )
    )
    found, problems = plugin_catalog.entries()
    assert [item.name for item in found] == ["fine"]
    assert any("a name is not allowed" in item for item in problems)
    result = CliRunner().invoke(app, ["plugin", "browse", "--pick", "gone", "--yes"])
    assert "No listed plugin named gone" in result.output and install.installed() == []


def test_a_known_bad_source_is_refused_everywhere(tmp_path):
    from anka.agent import known_bad
    from anka.workspace import config_root

    bad = make_plugin(tmp_path / "tools")
    good = make_plugin(tmp_path / "ok")
    # The one list of known bad add-ons, the user's own file here (see anka/agent/known_bad.py).
    config_root().mkdir(parents=True, exist_ok=True)
    (config_root() / known_bad.FILE_NAME).write_text(f"source: {bad}\n", encoding="utf-8")
    plugin_catalog.add(write_list(tmp_path / "list.json", [entry(bad), entry(good, name="ok")]))
    found, problems = plugin_catalog.entries()
    assert [item.name for item in found] == ["ok"]
    assert any("known bad" in problem for problem in problems)
    with pytest.raises(PluginError, match="known bad add-ons"):
        install.prepare_add(str(bad))


@pytest.mark.parametrize(
    "source",
    ["file:///etc", "ext::sh -c id", "--upload-pack=x", "https://user:secret@example.com/r"],
)
def test_a_listed_address_with_a_bad_form_is_refused_by_the_plugin_rules(tmp_path, source):
    plugin_catalog.add(write_list(tmp_path / "list.json", [entry(source)]))
    found, _problems = plugin_catalog.entries()
    assert [item.source for item in found] == [source]
    with pytest.raises(PluginError):
        install.prepare_add(source)


def test_a_list_that_is_not_a_list_is_not_kept(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2", encoding="utf-8")
    with pytest.raises(ValueError, match="not a JSON list"):
        plugin_catalog.add(bad)
    assert plugin_catalog.catalogs() == []
    result = CliRunner().invoke(app, ["plugin", "catalog", str(bad)])
    assert result.exit_code == 1 and "was not kept" in result.output


def test_a_huge_list_and_a_corrupt_store_show_nothing_wrong(tmp_path, monkeypatch):
    huge = tmp_path / "huge.json"
    huge.write_text(" " * (plugin_catalog.MAX_BYTES + 1), encoding="utf-8")
    with pytest.raises(ValueError, match="larger than"):
        plugin_catalog.add(huge)
    store = tmp_path / "config" / plugin_catalog.STORE
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text("{broken", encoding="utf-8")
    assert plugin_catalog.entries() == ([], [])


def test_a_name_listed_twice_is_shown_once(tmp_path):
    source = make_plugin(tmp_path / "tools")
    one = write_list(tmp_path / "one.json", [entry(source)])
    two = write_list(tmp_path / "two.json", [entry(source)])
    plugin_catalog.add(one)
    plugin_catalog.add(two)
    found, problems = plugin_catalog.entries()
    assert len(found) == 1 and any("listed twice" in item for item in problems)
