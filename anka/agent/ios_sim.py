# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""An iPhone app of the project, built, put in a simulator and shown there, with xcrun.

Only macOS with Xcode has it. The commands are fixed lists of arguments (no shell); the scheme
and the folder are checked before they are used. simctl can start an app, take a picture and
show its status, but it cannot tap or type: Anka says so and does not pretend otherwise. The
simulator must already be open with a device on; Anka does not boot one by itself.
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from anka.cli.language import t
from anka.workspace import config_root, stays_inside

XCRUN = "xcrun"
XCODEBUILD = "xcodebuild"
TIME_LIMIT = 900
SHOT_LIMIT = 60
SCHEME = re.compile(r"^[A-Za-z0-9][\w .+-]{0,79}$")
UDID = re.compile(r"^[0-9A-Fa-f-]{8,64}$")
BUNDLE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,199}$")


class SimulatorError(RuntimeError):
    """What Anka cannot do here, in a sentence for the user."""


def _tool(name: str) -> Optional[str]:
    return shutil.which(name)


def available() -> str:
    """Empty when the simulator can be used here; else one plain sentence why not."""
    if sys.platform != "darwin":
        return t("Anka runs an iPhone app in a simulator on macOS with Xcode only.")
    if _tool(XCRUN) is None or _tool(XCODEBUILD) is None:
        return t("Install Xcode on this Mac first; Anka uses its simulator.")
    return ""


def _run(args: List[str], limit: float) -> str:
    """One fixed program with fixed arguments; its output, or an error with what it said."""
    try:
        done = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", timeout=limit, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SimulatorError(
            t("The simulator tools did not answer: {error}", error=str(error))
        ) from error
    if done.returncode != 0:
        text = (done.stderr or done.stdout or "").strip().splitlines()
        raise SimulatorError(text[-1] if text else t("The simulator tools failed."))
    return done.stdout


def booted() -> List[Tuple[str, str]]:
    """The simulators that are on now: (identifier, name), in the order simctl gives them."""
    reply = json.loads(_run([XCRUN, "simctl", "list", "devices", "booted", "-j"], 60))
    found = []
    for devices in (reply.get("devices") or {}).values():
        for device in devices:
            if device.get("state") == "Booted" and UDID.match(str(device.get("udid", ""))):
                found.append((device["udid"], str(device.get("name", ""))))
    return found


def _one_device() -> str:
    devices = booted()
    if not devices:
        raise SimulatorError(t("Open the Simulator app and start an iPhone there first."))
    return devices[0][0]


def project_file(folder: Path) -> Tuple[str, str]:
    """The Xcode project or workspace in this folder, as (flag, path); one of them must be there."""
    if not folder.is_dir():
        raise SimulatorError(t("That is not a folder of the project."))
    for suffix, flag in ((".xcworkspace", "-workspace"), (".xcodeproj", "-project")):
        found = sorted(p for p in folder.glob(f"*{suffix}") if p.is_dir())
        if found:
            return flag, str(found[0])
    raise SimulatorError(t("No Xcode project was found in this folder."))


def build(root: Path, folder: Path, scheme: str, derived: Path) -> Path:
    """Build the app for the simulator into a folder of Anka's own; returns the .app."""
    if not SCHEME.match(scheme):
        raise SimulatorError(t("That is not the name of a scheme."))
    if folder.resolve() != root.resolve() and not stays_inside(root, folder):
        raise SimulatorError(t("The project folder must be inside the project."))
    flag, project = project_file(folder)
    udid = _one_device()
    _run(
        [
            XCODEBUILD,
            flag,
            project,
            "-scheme",
            scheme,
            "-destination",
            f"id={udid}",
            "-derivedDataPath",
            str(derived),
            "build",
        ],
        TIME_LIMIT,
    )
    apps = sorted((derived / "Build" / "Products").glob("*-iphonesimulator/*.app"))
    if not apps:
        raise SimulatorError(t("The build made no app for the simulator."))
    return apps[0]


def bundle_of(app: Path) -> str:
    """The bundle identifier of an app, read from its own property list."""
    try:
        with open(app / "Info.plist", "rb") as plist:
            name = str(plistlib.load(plist).get("CFBundleIdentifier", ""))
    except (OSError, plistlib.InvalidFileException, ValueError) as error:
        raise SimulatorError(t("The app has no readable property list.")) from error
    if not BUNDLE.match(name):
        raise SimulatorError(t("The app has no valid bundle name."))
    return name


def run_app(app: Path) -> str:
    """Put the app in the running simulator and start it; returns the bundle name."""
    udid = _one_device()
    bundle = bundle_of(app)
    _run([XCRUN, "simctl", "install", udid, str(app)], TIME_LIMIT)
    _run([XCRUN, "simctl", "launch", udid, bundle], 120)
    return bundle


def picture(folder: Path) -> Path:
    """A picture of the simulator's screen, in a folder of Anka's own; a failed one leaves no file."""
    udid = _one_device()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"simulator-{os.getpid()}-{len(list(folder.glob('simulator-*.png')))}.png"
    partial = folder / f".partial-{target.name}"
    try:
        _run([XCRUN, "simctl", "io", udid, "screenshot", "--type=png", str(partial)], SHOT_LIMIT)
        os.replace(partial, target)  # The name appears only when the whole picture is there.
    finally:
        if partial.exists():
            partial.unlink()
    return target


def shot_folder() -> Path:
    """Where pictures of the simulator are kept: under the config folder, not in the project."""
    return config_root() / "simulator"


def cannot_tap() -> str:
    """The plain sentence for what simctl cannot do."""
    return t(
        "Anka cannot tap or type in the simulator: simctl has no command for that. Use the simulator's own window."
    )
