# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""What keeps the computer awake while Anka works, and lets go on a low battery."""

import sys
import time

import pytest

from anka.execution import awake
from anka.execution.awake import Hold, KeepAwake, low_on_mac


class FakeHold:
    def __init__(self):
        self.events = []
        self.held = False

    def on(self):
        self.held = True
        self.events.append("on")

    def off(self):
        self.held = False
        self.events.append("off")


def wait_for(condition, seconds=10):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_the_computer_stays_awake_until_stopped_and_lets_go_on_low_battery():
    hold, state = FakeHold(), {"low": False}
    awake_now = KeepAwake(True, hold=lambda: hold, low=lambda: state["low"], every=0.01)
    awake_now.start()
    assert wait_for(lambda: hold.events == ["on"])
    state["low"] = True
    assert wait_for(lambda: hold.events == ["on", "off"])
    state["low"] = False
    assert wait_for(lambda: hold.events == ["on", "off", "on"])
    awake_now.stop()
    assert hold.events[-1] == "off" and not awake_now.active and not hold.held


def test_nothing_is_held_when_it_is_switched_off():
    def refuse():
        raise AssertionError("no hold should be made")

    awake_now = KeepAwake(False, hold=refuse)
    awake_now.start()
    assert not awake_now.active
    awake_now.stop()


def test_mac_battery_reading_is_low_only_on_battery_under_the_limit():
    on_battery = "Now drawing from 'Battery Power'\n -InternalBattery-0 (id=1) {}%; discharging"
    assert low_on_mac(on_battery.format(15)) is True
    assert low_on_mac(on_battery.format(80)) is False
    assert (
        low_on_mac("Now drawing from 'AC Power'\n -InternalBattery-0 (id=1) 15%; charging") is False
    )
    assert low_on_mac("unknown output") is False


def test_linux_battery_is_low_only_when_discharging_under_the_limit(tmp_path):
    battery = tmp_path / "BAT0"
    battery.mkdir()
    (battery / "type").write_text("Battery\n")
    (battery / "status").write_text("Discharging\n")
    (battery / "capacity").write_text("12\n")
    assert awake._battery_linux(str(tmp_path)) is True
    (battery / "status").write_text("Charging\n")
    assert awake._battery_linux(str(tmp_path)) is False
    assert awake._battery_linux(str(tmp_path / "missing")) is False


@pytest.mark.skipif(sys.platform != "darwin", reason="caffeinate is macOS")
def test_the_macos_hold_is_a_caffeinate_that_ends_on_release():
    hold = Hold()
    hold.on()
    process = hold._process
    assert process is not None and process.poll() is None
    hold.off()
    assert process.poll() is not None and not hold.held
