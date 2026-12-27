# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Mascot moods: off by default; the quiet ones show only when the user turns them on; three more colours."""

import pytest

from anka.cli.ui import mascot
from anka.cli.ui.palette import LOOK, PALETTES


@pytest.fixture(autouse=True)
def fresh_look(monkeypatch, tmp_path):
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "config"))
    yield
    LOOK.reset()


def test_the_quiet_moods_are_off_by_default():
    LOOK.reset()
    assert LOOK.moods is False
    for name in mascot.QUIET:
        assert mascot.mood_for(name) == "idle"


def test_the_quiet_moods_show_when_turned_on():
    LOOK.reset()
    LOOK.moods = True
    assert [mascot.mood_for(name) for name in mascot.QUIET] == list(mascot.QUIET)


def test_the_moods_setting_is_saved_beside_the_look():
    LOOK.reset()
    LOOK.moods = True
    LOOK.save()
    LOOK.reset()
    LOOK.load()
    assert LOOK.moods is True


def test_each_quiet_mood_draws_a_frame_of_the_mascot_size():
    for name in mascot.QUIET:
        for now in (0.0, 1.0, 2.0):
            rows = mascot.pixels("yavru", name, now)
            assert len(rows) == mascot.HEIGHT
            assert all(len(row) == mascot.WIDTH for row in rows), name


@pytest.mark.parametrize("theme", ["gece", "orman", "kum"])
def test_the_new_colour_themes_are_known(theme):
    assert theme in PALETTES
