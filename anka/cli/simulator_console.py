# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The iPhone simulator in the console: "/simulator run", "/simulator picture", "/simulator status".

The words "run my iPhone app in the simulator" are the command; the build runs the project's own
build steps, which the user asked for by those words. Nothing is tapped: the simulator tools
cannot do it, and the console says so.
"""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path
from typing import Any

from anka.agent import ios_sim
from anka.cli.language import t


def _root(shell: Any) -> Path:
    return Path(shell.root_path)


async def command(shell: Any, argument: str) -> None:
    """One /simulator line from the chat."""
    words = " ".join(argument.split()).split(" ", 1)
    verb = words[0].lower() if words and words[0] else "status"
    rest = words[1].strip() if len(words) > 1 else ""
    why = ios_sim.available()
    if why:
        raise RuntimeError(why)
    if verb == "run":
        await _run(shell, rest)
    elif verb == "picture":
        path = await asyncio.to_thread(ios_sim.picture, ios_sim.shot_folder())
        shell.console.print(t("A picture of the simulator: {path}", path=str(path)))
    elif verb in ("tap", "type"):
        raise RuntimeError(ios_sim.cannot_tap())
    elif verb == "status":
        devices = await asyncio.to_thread(ios_sim.booted)
        shell.console.print(
            t("The simulator is on: {names}", names=", ".join(name for _id, name in devices))
            if devices
            else t("No iPhone is on in the simulator yet. Open the Simulator app first.")
        )
    else:
        raise RuntimeError(
            t("Say it as: /simulator run, /simulator picture, or /simulator status.")
        )


async def _run(shell: Any, scheme: str) -> None:
    root = _root(shell)
    # Without a name, the scheme is the Xcode project's own name, as Xcode names it by default.
    name = scheme or Path(ios_sim.project_file(root)[1]).stem
    # A build folder of Anka's own per project, so that two projects do not share one.
    key = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]
    derived = ios_sim.shot_folder().parent / "simulator-build" / key
    app = await asyncio.to_thread(ios_sim.build, root, root, name, derived)
    bundle = await asyncio.to_thread(ios_sim.run_app, app)
    shell.console.print(t("Running {bundle} in the simulator.", bundle=bundle))
