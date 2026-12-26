# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Keeps the computer awake while Anka works, and lets go when the battery runs low."""

from __future__ import annotations

import atexit
import ctypes
import glob
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Optional

# Below this share of the battery, on battery power, the computer may sleep again.
LOW_PERCENT = 20
CHECK_SECONDS = 60.0
CAFFEINATE = "/usr/bin/caffeinate"
PMSET = "/usr/bin/pmset"
ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def battery_low() -> bool:
    """True only when the computer runs on battery below the limit; unknown counts as not low."""
    try:
        if sys.platform == "darwin":
            return _battery_mac()
        if sys.platform.startswith("linux"):
            return _battery_linux()
        if os.name == "nt":
            return _battery_windows()
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    return False


def _battery_mac() -> bool:
    if not os.path.exists(PMSET):
        return False
    listing = subprocess.run([PMSET, "-g", "batt"], capture_output=True, text=True, timeout=5)
    return low_on_mac(listing.stdout)


def low_on_mac(listing: str) -> bool:
    """Read what `pmset -g batt` prints: on battery power, and the share left."""
    match = re.search(r"(\d+)%", listing)
    return "Battery Power" in listing and match is not None and int(match[1]) < LOW_PERCENT


def _battery_linux(root: str = "/sys/class/power_supply") -> bool:
    for folder in glob.glob(os.path.join(root, "*")):
        base = Path(folder)
        try:
            if (base / "type").read_text().strip() != "Battery":
                continue
            status = (base / "status").read_text().strip()
            percent = int((base / "capacity").read_text().strip())
        except (OSError, ValueError):
            continue
        if status == "Discharging" and percent < LOW_PERCENT:
            return True
    return False


def _battery_windows() -> bool:
    class PowerStatus(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_ubyte),
            ("BatteryFlag", ctypes.c_ubyte),
            ("BatteryLifePercent", ctypes.c_ubyte),
            ("SystemStatusFlag", ctypes.c_ubyte),
            ("BatteryLifeTime", ctypes.c_ulong),
            ("BatteryFullLifeTime", ctypes.c_ulong),
        ]

    status = PowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):  # type: ignore
        return False
    unknown = status.BatteryLifePercent == 255
    return status.ACLineStatus == 0 and not unknown and status.BatteryLifePercent < LOW_PERCENT


class Hold:
    """One way to keep the computer awake; it ends with Anka, even when Anka is killed."""

    def __init__(self) -> None:
        self._process: Optional[subprocess.Popen] = None
        self.held = False

    def on(self) -> None:
        if os.name == "nt":
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)  # type: ignore
            self.held = True
            return
        command = self._command()
        if command is None:
            return
        # The helper ends when Anka does: its input is a pipe that Anka alone holds.
        self._process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.held = True

    def off(self) -> None:
        if os.name == "nt":
            if self.held:
                ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)  # type: ignore
            self.held = False
            return
        process, self._process = self._process, None
        if process is not None:
            if process.stdin is not None:
                process.stdin.close()
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
        self.held = False

    @staticmethod
    def _command() -> Optional[list]:
        if sys.platform == "darwin":
            if os.path.exists(CAFFEINATE):
                return [CAFFEINATE, "-i", "-w", str(os.getpid())]
            return None
        if sys.platform.startswith("linux"):
            inhibit = shutil.which("systemd-inhibit")
            if inhibit and os.path.isabs(inhibit):
                return [
                    inhibit,
                    "--what=idle:sleep",
                    "--who=Anka",
                    "--why=Anka is working",
                    "--mode=block",
                    "/bin/sh",
                    "-c",
                    "read -r _",
                ]
        return None


class KeepAwake:
    """Keeps the computer awake from start until stop; checks the battery now and then."""

    def __init__(
        self,
        enabled: bool = True,
        hold: Callable[[], Hold] = Hold,
        low: Callable[[], bool] = battery_low,
        every: float = CHECK_SECONDS,
    ) -> None:
        self.enabled = enabled
        self._hold, self._low, self._every = hold, low, every
        self._stop: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def active(self) -> bool:
        return self._thread is not None

    def start(self) -> None:
        if not self.enabled or self.active:
            return
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._keep, args=(self._stop,), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._thread is None or self._stop is None:
            return
        self._stop.set()
        self._thread.join(timeout=0.5)  # It lets go by itself; the console does not wait long.
        self._thread = self._stop = None

    def _keep(self, stop: threading.Event) -> None:
        # Windows keeps the state per thread, so the thread that sets it also clears it.
        hold: Any = self._hold()
        try:
            while True:
                if self._low():
                    if hold.held:
                        hold.off()
                elif not hold.held:
                    hold.on()
                if stop.wait(self._every):
                    break
        finally:
            hold.off()


def keep_awake_for(root: Path) -> None:
    """For a command that runs until its work is done: stays awake until the process ends."""
    from anka.cli.config.manager import ConfigManager

    try:
        enabled = ConfigManager(workspace_path=root).load_config().stay_awake
    except Exception:  # A broken settings file must not keep the work from starting.
        enabled = True
    awake = KeepAwake(enabled)
    awake.start()
    atexit.register(awake.stop)
