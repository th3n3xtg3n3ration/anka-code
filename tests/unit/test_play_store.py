# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Where kept tests and their trust are kept: in the project only what the user reads, never links."""

import os
import sys

import pytest

from anka.agent import play

CLICK = [{"action": "click", "target": "Save"}]


def test_the_last_page_run_is_kept_in_the_user_folder_not_in_the_project(tmp_path):
    play.keep_last(tmp_path, "form.html", 800, play.parse(CLICK))
    assert not (tmp_path / ".anka").exists()
    assert play.last(tmp_path).page == "form.html"
    if sys.platform != "win32":
        mode = os.stat(play._last_file(tmp_path)).st_mode & 0o777
        assert mode == 0o600


def test_agreeing_trusts_the_tests_as_they_were_and_not_later_ones(tmp_path):
    play.save(tmp_path, "first", "form.html", 800, play.parse(CLICK))
    play._write(
        tmp_path / ".anka" / "plays" / "later.json",
        {"page": "form.html", "width": 800, "steps": [{"action": "click", "target": "Save"}]},
    )
    saved = play.load(tmp_path, "later")
    assert "another copy" in play.not_run(tmp_path, saved, server=False)
    play.agree(tmp_path, ["later"])
    assert play.not_run(tmp_path, play.load(tmp_path, "later"), server=False) == ""
    body = tmp_path / ".anka" / "plays" / "later.json"
    body.write_text(body.read_text(encoding="utf-8").replace("Save", "Delete"), encoding="utf-8")
    assert "another copy" in play.not_run(tmp_path, play.load(tmp_path, "later"), server=False)


def test_a_link_out_of_the_project_is_never_read_or_written(tmp_path):
    project, outside = tmp_path / "project", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    (project / ".anka").symlink_to(outside, target_is_directory=True)
    with pytest.raises(play.PlayError, match="link|leads out"):
        play.save(project, "sneaky", "form.html", 800, play.parse(CLICK))
    assert list(outside.iterdir()) == []
    assert play.names(project) == []


def test_a_test_file_that_is_a_link_is_not_listed(tmp_path):
    folder = tmp_path / ".anka" / "plays"
    folder.mkdir(parents=True)
    target = tmp_path / "elsewhere.json"
    target.write_text('{"page": "x.html", "steps": []}', encoding="utf-8")
    try:
        (folder / "linked.json").symlink_to(target)
    except OSError:
        pytest.skip("no symbolic links on this system")
    assert play.names(tmp_path) == []
    with pytest.raises(play.PlayError, match="link"):
        play.load(tmp_path, "linked")
