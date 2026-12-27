# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The iPhone simulator: build, install, start and picture, with stand-ins for xcrun and xcodebuild.

The stand-ins are scripts of this test's own folder. They accept only the arguments Anka uses,
write what they were asked to a log, and refuse anything else. No real simulator is touched.
"""

from __future__ import annotations

import asyncio
import json
import os
import plistlib
import sys
from types import SimpleNamespace

import pytest

from anka.agent import ios_sim
from anka.cli import plain_words, simulator_console

SIMCTL = r"""
import json, os, sys
log, devices = os.environ["STAND_LOG"], os.environ["STAND_DEVICES"]
args = sys.argv[1:]
with open(log, "a", encoding="utf-8") as out:
    out.write(json.dumps(["xcrun"] + args) + "\n")
if args[:5] == ["simctl", "list", "devices", "booted", "-j"]:
    print(open(devices, encoding="utf-8").read())
elif args[:2] == ["simctl", "install"] and len(args) == 4:
    sys.exit(0)
elif args[:2] == ["simctl", "launch"] and len(args) == 4:
    sys.exit(0)
elif args[:2] == ["simctl", "io"] and args[3:4] == ["screenshot"] and len(args) == 6:
    with open(args[5], "wb") as shot:
        shot.write(b"\x89PNG partial")
        shot.flush()
    if os.environ.get("STAND_FAIL_SHOT"):
        sys.stderr.write("screenshot failed\n")
        sys.exit(1)
    sys.exit(0)
else:
    sys.stderr.write("stand-in: not an argument of Anka\n")
    sys.exit(2)
"""

XCODEBUILD = r"""
import os, plistlib, sys
from pathlib import Path
log = os.environ["STAND_LOG"]
args = sys.argv[1:]
import json
with open(log, "a", encoding="utf-8") as out:
    out.write(json.dumps(["xcodebuild"] + args) + "\n")
if len(args) != 9 or args[0] not in ("-project", "-workspace") or args[2] != "-scheme":
    sys.stderr.write("stand-in: unexpected arguments\n"); sys.exit(2)
scheme = args[3]
if args[4] != "-destination" or not args[5].startswith("id=") or args[6] != "-derivedDataPath" or args[8] != "build":
    sys.stderr.write("stand-in: unexpected arguments\n"); sys.exit(2)
if scheme == "Broken":
    sys.stderr.write("line one\nerror: the compile failed\n"); sys.exit(65)
app = Path(args[7]) / "Build" / "Products" / "Debug-iphonesimulator" / (scheme + ".app")
app.mkdir(parents=True)
with open(app / "Info.plist", "wb") as plist:
    plistlib.dump({"CFBundleIdentifier": "com.example." + scheme.lower()}, plist)
"""


def _script(path, body):
    path.write_text("#!" + sys.executable + "\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return str(path)


@pytest.fixture()
def stand(tmp_path, monkeypatch):
    """A project folder with an Xcode project, the two stand-ins, and one booted iPhone."""
    if os.name != "posix":
        pytest.skip("the stand-ins are shell scripts")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    devices = tmp_path / "devices.json"
    devices.write_text(
        json.dumps(
            {
                "devices": {
                    "com.apple.CoreSimulator.SimRuntime.iOS-26-0": [
                        {
                            "udid": "ABCD1234-0000-4000-8000-000000000001",
                            "name": "iPhone 17",
                            "state": "Booted",
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    xcrun = _script(bin_dir / "xcrun", SIMCTL)
    xcodebuild = _script(bin_dir / "xcodebuild", XCODEBUILD)
    project = tmp_path / "project"
    (project / "Demo.xcodeproj").mkdir(parents=True)
    monkeypatch.setenv("STAND_LOG", str(log))
    monkeypatch.setenv("STAND_DEVICES", str(devices))
    monkeypatch.setenv("ANKA_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setattr(ios_sim, "XCRUN", xcrun)
    monkeypatch.setattr(ios_sim, "XCODEBUILD", xcodebuild)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(ios_sim, "_tool", lambda name: name)
    return SimpleNamespace(project=project, log=log, devices=devices, tmp=tmp_path)


def calls(stand):
    if not stand.log.exists():
        return []
    return [json.loads(line) for line in stand.log.read_text(encoding="utf-8").splitlines()]


def test_not_macos_or_without_xcode_says_so(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert ios_sim.available()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(ios_sim, "_tool", lambda name: None)
    assert ios_sim.available()


def test_the_simulators_that_are_on(stand):
    assert ios_sim.booted() == [("ABCD1234-0000-4000-8000-000000000001", "iPhone 17")]
    assert calls(stand)[-1] == ["xcrun", "simctl", "list", "devices", "booted", "-j"]


def test_nothing_is_built_or_started_without_a_booted_iphone(stand):
    stand.devices.write_text('{"devices": {}}', encoding="utf-8")
    with pytest.raises(ios_sim.SimulatorError, match="Simulator app"):
        ios_sim.build(stand.project, stand.project, "Demo", stand.tmp / "derived")
    assert not [c for c in calls(stand) if c[0] == "xcodebuild"]


def test_build_uses_fixed_arguments_for_the_booted_device(stand):
    derived = stand.tmp / "derived"
    app = ios_sim.build(stand.project, stand.project, "Demo", derived)
    assert app.name == "Demo.app"
    build = [c for c in calls(stand) if c[0] == "xcodebuild"][0]
    assert build == [
        "xcodebuild",
        "-project",
        str(stand.project / "Demo.xcodeproj"),
        "-scheme",
        "Demo",
        "-destination",
        "id=ABCD1234-0000-4000-8000-000000000001",
        "-derivedDataPath",
        str(derived),
        "build",
    ]


@pytest.mark.parametrize("scheme", ["-destination", "Demo; rm -rf ~", "", "x" * 90])
def test_a_scheme_name_that_is_not_a_name_is_refused_before_anything_runs(stand, scheme):
    with pytest.raises(ios_sim.SimulatorError):
        ios_sim.build(stand.project, stand.project, scheme, stand.tmp / "derived")
    assert calls(stand) == []


def test_a_folder_outside_the_project_is_refused(stand):
    outside = stand.tmp / "elsewhere"
    (outside / "X.xcodeproj").mkdir(parents=True)
    with pytest.raises(ios_sim.SimulatorError, match="inside the project"):
        ios_sim.build(stand.project, outside, "Demo", stand.tmp / "derived")
    assert calls(stand) == []


def test_a_folder_without_a_project_is_said(stand):
    empty = stand.project / "empty"
    empty.mkdir()
    with pytest.raises(ios_sim.SimulatorError, match="No Xcode project"):
        ios_sim.build(stand.project, empty, "Demo", stand.tmp / "derived")


def test_a_failed_build_says_its_last_line_and_makes_no_app(stand):
    with pytest.raises(ios_sim.SimulatorError, match="the compile failed"):
        ios_sim.build(stand.project, stand.project, "Broken", stand.tmp / "derived")


def test_run_installs_then_starts_the_bundle_of_the_app(stand):
    app = ios_sim.build(stand.project, stand.project, "Demo", stand.tmp / "derived")
    bundle = ios_sim.run_app(app)
    assert bundle == "com.example.demo"
    tail = [c for c in calls(stand) if c[0] == "xcrun"]
    assert tail == [
        ["xcrun", "simctl", "list", "devices", "booted", "-j"],
        ["xcrun", "simctl", "list", "devices", "booted", "-j"],
        ["xcrun", "simctl", "install", "ABCD1234-0000-4000-8000-000000000001", str(app)],
        ["xcrun", "simctl", "launch", "ABCD1234-0000-4000-8000-000000000001", "com.example.demo"],
    ]


def test_an_app_with_a_bad_bundle_name_is_not_installed(stand):
    app = stand.tmp / "Bad.app"
    app.mkdir()
    with open(app / "Info.plist", "wb") as plist:
        plistlib.dump({"CFBundleIdentifier": "-x; rm"}, plist)
    with pytest.raises(ios_sim.SimulatorError, match="bundle name"):
        ios_sim.run_app(app)
    assert not [c for c in calls(stand) if "install" in c]


def test_a_picture_is_written_whole_or_not_at_all(stand):
    folder = stand.tmp / "shots"
    target = ios_sim.picture(folder)
    assert target.read_bytes().startswith(b"\x89PNG")
    assert not [p for p in folder.iterdir() if p.name.startswith(".partial")]
    assert "--type=png" in calls(stand)[-1]

    os.environ["STAND_FAIL_SHOT"] = "1"
    try:
        with pytest.raises(ios_sim.SimulatorError, match="screenshot failed"):
            ios_sim.picture(folder)
    finally:
        del os.environ["STAND_FAIL_SHOT"]
    assert sorted(p.name for p in folder.iterdir()) == [target.name]  # The failed one left nothing.


def test_tap_and_type_are_said_not_possible(stand):
    printed = []

    class Shell:
        root_path = stand.project
        console = SimpleNamespace(print=lambda text: printed.append(str(text)))

    with pytest.raises(RuntimeError, match="cannot tap"):
        asyncio.run(simulator_console.command(Shell(), "tap"))
    assert not [c for c in calls(stand) if "tap" in c]


def test_console_run_builds_installs_and_starts(stand):
    printed = []

    class Shell:
        root_path = stand.project
        console = SimpleNamespace(print=lambda text: printed.append(str(text)))

    asyncio.run(simulator_console.command(Shell(), "run"))
    assert printed[-1] == "Running com.example.demo in the simulator."
    assert any("install" in c for c in calls(stand))


@pytest.mark.parametrize(
    "sentence, name",
    [
        ("run my iPhone app in the simulator", "sim_run"),
        ("open the app in the simulator", "sim_run"),
        ("uygulamamı simülatörde çalıştır", "sim_run"),
        ("take a picture of the simulator", "sim_picture"),
        ("simülatörün ekran görüntüsünü al", "sim_picture"),
    ],
)
def test_plain_sentences_start_the_simulator(sentence, name):
    found = plain_words.pick(sentence)
    assert found is not None and found[0] == name


def test_the_simulator_is_refused_where_it_cannot_be_used(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")

    class Shell:
        root_path = "."
        console = SimpleNamespace(print=lambda text: None)

    with pytest.raises(RuntimeError):
        asyncio.run(simulator_console.command(Shell(), "status"))
