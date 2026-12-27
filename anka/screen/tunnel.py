# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A tunnel of the user's own, so that the phone page can be reached from the internet.

Anka never installs a tunnel and never looks for one to set up. It runs only a program the user
already has and names: ssh to a host of theirs (ssh -R), or cloudflared when it is on this computer.
Before the yes the terminal says that the page becomes reachable from the internet. While the tunnel
runs, pairing is stricter: a code lasts a minute and one wrong try closes it. The tunnel ends when
the phone terminal ends, and with it the names that were let in.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Optional, Sequence
from uuid import uuid4

from anka.cli.language import t
from anka.execution.places import HOST, SSH_OPTIONS

PROGRAMS = ("ssh", "cloudflared")
PUBLIC_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]{1,63})+")
QUICK_URL = re.compile(r"https://([a-z0-9-]+\.trycloudflare\.com)")
STRICT_SECONDS = 60.0
STRICT_WRONG = 1
NORMAL_SECONDS = 300.0
NORMAL_WRONG = 5


class TunnelError(RuntimeError):
    """A sentence for the owner about a tunnel that cannot be started."""


@dataclass(frozen=True)
class Plan:
    program: str
    argv: Sequence[str]
    public: str  # The name the page answers to, when it is known before the start.
    question: str


def plan(program: str, port: int, host: str = "", public: str = "") -> Plan:
    if program == "ssh":
        if not HOST.fullmatch(host) or not PUBLIC_NAME.fullmatch(public.lower()):
            raise TunnelError(
                t("Name the ssh host and the public name: tunnel ssh HOST PUBLIC-NAME")
            )
        argv = [
            "ssh",
            "-N",
            "-o",
            "ExitOnForwardFailure=yes",
            *SSH_OPTIONS,
            "-R",
            f"{port}:127.0.0.1:{port}",
            "--",
            host,
        ]
        text = t(
            "The page will be reachable from the internet at {public}, through your host {host}. "
            "Pairing gets stricter: a code lasts a minute and one wrong try closes it. Go on?",
            public=public.lower(),
            host=host,
        )
        return Plan(program, argv, public.lower(), text)
    if program == "cloudflared":
        if shutil.which("cloudflared") is None:
            raise TunnelError(t("cloudflared is not installed here; nothing was installed"))
        argv = ["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"]
        text = t(
            "The page will be reachable from the internet at an address that cloudflared names. "
            "Pairing gets stricter: a code lasts a minute and one wrong try closes it. Go on?"
        )
        return Plan(program, argv, "", text)
    raise TunnelError(t("Only ssh or cloudflared can be used as a tunnel"))


Launcher = Callable[..., "subprocess.Popen[bytes]"]
TAIL_LINES = 5


@dataclass
class Running:
    plan: Plan
    process: Any
    tail: Deque[str] = field(default_factory=lambda: deque(maxlen=20))
    id: str = field(default_factory=lambda: uuid4().hex)  # A yes for one tunnel is for no other.


def start(server, the_plan: Plan, launcher: Launcher = subprocess.Popen) -> None:
    """Run the tunnel program the user named, and make the page answer to its name."""
    with server._lock:
        if server.tunnel is not None:
            raise TunnelError(t("A tunnel is running already; end it first"))
    try:
        process = launcher(
            list(the_plan.argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        raise TunnelError(
            t("{program} could not be started here", program=the_plan.program)
        ) from exc
    running = Running(the_plan, process)
    with server._lock:
        server.tunnel = running
        if the_plan.public:
            server.public_hosts.add(the_plan.public)
    _strict(server, True)
    threading.Thread(target=_watch, args=(server, running), daemon=True).start()


def _strict(server, strict: bool) -> None:
    """A tunnel makes pairing stricter; an invite made before it is closed, its guest kept out."""
    seconds, wrong = (STRICT_SECONDS, STRICT_WRONG) if strict else (NORMAL_SECONDS, NORMAL_WRONG)
    server.pairing.seconds = seconds
    server.pairing.max_wrong = wrong
    server.guests.seconds = seconds
    server.guests.max_wrong = wrong
    if strict and server.guests.close_invite():
        server.announce(t("The guest code was closed, because the tunnel started."))
    if server.pairing.pending is None:
        server.pairing.new_code()


def _watch(server, running: Running) -> None:
    """Read the program's output to its end, so that it never waits on a full pipe. Names come
    from cloudflared's log; when the program ends by itself, its names go and the normal pairing
    comes back, with one line for the owner."""
    stream = running.process.stderr
    if stream is not None:
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()[:300]
            running.tail.append(line)
            found = QUICK_URL.search(line)
            if found and not running.plan.public:
                with server._lock:
                    if server.tunnel is running:
                        server.public_hosts.add(found.group(1).lower())
    running.process.wait()
    with server._lock:
        if server.tunnel is not running:
            return  # stop() ended it: it says so itself.
        server.tunnel = None
        server.public_hosts.clear()
    _strict(server, False)
    last = " | ".join(list(running.tail)[-TAIL_LINES:]) or t("no output")
    server.announce(
        t(
            "The tunnel {program} ended on its own: {last}. Its names are no longer let in; the normal pairing is back.",
            program=running.plan.program,
            last=last,
        )
    )


def stop(server) -> Optional[str]:
    """End the tunnel and go back to the normal pairing. Returns the program that was ended."""
    with server._lock:
        running = server.tunnel
        if running is None:
            return None
        server.tunnel = None
        server.public_hosts.clear()
    try:
        running.process.terminate()
        running.process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        running.process.kill()
    _strict(server, False)
    return running.plan.program
