# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Add-ons on the list of known bad ones are not installed, and nothing on this computer changes.

Who could abuse it: an add-on (it cannot edit the list, and its own name or files only match
entries), a project (its folder is never read for the list), a user file that is broken, long, or
has odd lines (the bad lines are skipped and the rest still counts), and an update that brings a
bad add-on in (refused as well). The check sends nothing anywhere.
"""

import hashlib

import pytest

from anka.agent import known_bad
from anka.agent.plugins import Plugin
from anka.cli import plugins
from anka.cli.plugins import PluginError, Proposal

BAD_FILE = b"print('stolen')\n"
BAD_HASH = hashlib.sha256(BAD_FILE).hexdigest()


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(known_bad, "SHIPPED", ())
    return tmp_path / "config"


def write_list(config, text):
    config.mkdir(parents=True, exist_ok=True)
    (config / known_bad.FILE_NAME).write_text(text, encoding="utf-8")


def plugin(name="helper", source="https://example.com/team/helper", commit="abc123"):
    return Plugin(name=name, source=source, commit=commit)


def test_nothing_is_on_the_list_until_someone_adds_it(config):
    assert known_bad.found("helper", "https://example.com/team/helper", {"a.py": b"x"}) == []


def test_a_name_on_the_list_is_found(config):
    write_list(config, "name: Helper\n")
    assert known_bad.found("helper", "https://example.com/x", {}) == ["name helper"]


def test_a_source_matches_after_small_differences(config):
    write_list(config, "source: https://Example.com/team/helper.git/\n")
    assert known_bad.found("other", "https://example.com/team/helper", {}) == [
        "source https://example.com/team/helper"
    ]


def test_the_source_of_an_add_on_is_compared_the_same_way(config):
    write_list(config, "source: https://example.com/team/helper\n")
    assert known_bad.found("other", "https://Example.com/team/helper.git/", {}) != []


def test_a_file_with_a_listed_hash_is_found_wherever_it_is(config):
    write_list(config, f"file: {BAD_HASH}\n")
    reasons = known_bad.found("other", "https://example.com/x", {"deep/x.py": BAD_FILE})
    assert reasons == ["file deep/x.py"]


def test_a_file_that_differs_by_one_byte_is_not_the_listed_one(config):
    write_list(config, f"file: {BAD_HASH}\n")
    assert known_bad.found("other", "https://example.com/x", {"x.py": BAD_FILE + b" "}) == []


def test_broken_and_odd_lines_are_skipped_and_the_rest_counts(config):
    write_list(
        config,
        "\n".join(
            [
                "nonsense",
                "color: red",
                "name:",
                "file:   ",
                "# a comment: name: helper",
                "name: helper",
            ]
        ),
    )
    assert known_bad.found("helper", "https://example.com/x", {}) == ["name helper"]


def test_a_very_long_list_is_read_up_to_its_limit(config, monkeypatch):
    monkeypatch.setattr(known_bad, "MAX_LINES", 3)
    write_list(config, "name: one\nname: two\nname: three\nname: helper\n")
    assert known_bad.found("helper", "https://example.com/x", {}) == []
    assert known_bad.found("two", "https://example.com/x", {}) == ["name two"]


def test_a_list_that_is_not_text_is_read_as_far_as_it_goes(config):
    config.mkdir(parents=True, exist_ok=True)
    (config / known_bad.FILE_NAME).write_bytes(b"name: helper\n\xff\xfe\x00junk\n")
    assert known_bad.found("helper", "https://example.com/x", {}) == ["name helper"]


def test_the_projects_own_file_is_never_read(config, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / known_bad.FILE_NAME).write_text("name: helper\n", encoding="utf-8")
    assert known_bad.found("helper", "https://example.com/x", {}) == []


def test_a_shipped_entry_is_honoured(config, monkeypatch):
    monkeypatch.setattr(known_bad, "SHIPPED", ("name: helper",))
    assert known_bad.found("helper", "https://example.com/x", {}) == ["name helper"]


def test_an_add_on_on_the_list_is_refused_before_anything_is_written(config):
    write_list(config, "name: helper\n")
    proposal = Proposal(plugin(), {"plugin.yaml": b"name: helper\n"}, None, ())
    with pytest.raises(PluginError) as error:
        plugins.apply(proposal)
    assert "known bad add-ons" in str(error.value)
    assert not plugins.plugins_root().exists() or not any(plugins.plugins_root().iterdir())


def test_an_add_on_not_on_the_list_is_not_refused_by_the_check(config):
    write_list(config, "name: someone-else\n")
    plugins._refuse_known_bad(plugin(), {"plugin.yaml": b"name: helper\n"})  # No error.


def test_an_update_that_brings_a_listed_file_is_refused(config, monkeypatch):
    write_list(config, f"file: {BAD_HASH}\n")
    with pytest.raises(PluginError):
        plugins._refuse_known_bad(plugin(), {"x.py": BAD_FILE})


@pytest.mark.parametrize(
    "name, near", [("requets", "requests"), ("lodsash", "lodash"), ("numpyy", "numpy")]
)
def test_a_name_that_looks_like_a_well_known_one_is_named(name, near):
    assert known_bad.look_alike(name) == near


@pytest.mark.parametrize("name", ["requests", "helper", "team-tools", "rn"])
def test_a_well_known_or_unrelated_name_is_not_named(name):
    assert known_bad.look_alike(name) == ""


def test_the_preview_warns_about_a_look_alike_name_but_does_not_refuse(config):
    proposal = Proposal(plugin("requets"), {}, None, (), None)
    lines = plugins.describe(proposal)
    assert any("requests" in line and line.startswith("!") for line in lines)
    # A warning only: the same add-on is still allowed to be installed.
    assert known_bad.found("requets", "https://example.com/x", {}) == []
