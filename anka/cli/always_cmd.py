# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""`anka always`: standing orders that run without an open terminal, and the login item for them.

The login item is written only after the user sees it and says yes. `always run` is the program
it starts: one instance, a look every 30 seconds, and a clean stop on SIGTERM.
"""

from __future__ import annotations

import asyncio
import io
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

import typer

from anka.cli import standing
from anka.cli.language import t
from anka.cli.standing import Busy, Order, Runner
from anka.execution.process import pid_alive
from anka.workspace import config_root

LABEL = "com.anka.always"
TASK_NAME = "Anka always on"
UNIT_NAME = "anka-always.service"
POLL_SECONDS = 30.0
ROOT_OPTION = typer.Option(None, "--root", "-r", help="Project folder (default: this one)")
BUDGET_HELP = "Max budget in USD for each run of a request"

Step = Tuple[str, Any]  # ("file", (path, text)), ("command", [argv]), or ("remove", path).

always_app = typer.Typer(
    help="Orders that run at set times without an open terminal",
    no_args_is_help=True,
)


def program() -> List[str]:
    """The command the login item starts. It holds no key: keys come from where Anka keeps them."""
    return [sys.executable, "-m", "anka", "always", "run"]


def login_item(system: str, home: Path, command: Sequence[str]) -> List[Step]:
    """The files and commands that make the login item, for this system; nothing is run here."""
    if system == "darwin":
        path = home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        return [("file", (path, _plist(command)))]
    if system.startswith("linux"):
        path = home / ".config" / "systemd" / "user" / UNIT_NAME
        return [
            ("file", (path, _unit(command))),
            ("command", ["systemctl", "--user", "enable", UNIT_NAME]),
        ]
    if system == "win32":
        line = subprocess.list2cmdline(list(command))
        return [
            (
                "command",
                [
                    "schtasks",
                    "/Create",
                    "/TN",
                    TASK_NAME,
                    "/TR",
                    line,
                    "/SC",
                    "ONLOGON",
                    "/RL",
                    "LIMITED",
                    "/F",
                ],
            )
        ]
    raise ValueError(t("Anka always on does not know this system yet: {system}", system=system))


def logout_item(system: str, home: Path) -> List[Step]:
    """What `anka always off` removes: exactly the items that `login_item` made."""
    if system == "darwin":
        return [("remove", home / "Library" / "LaunchAgents" / f"{LABEL}.plist")]
    if system.startswith("linux"):
        return [
            ("command", ["systemctl", "--user", "disable", UNIT_NAME]),
            ("remove", home / ".config" / "systemd" / "user" / UNIT_NAME),
        ]
    if system == "win32":
        return [("command", ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])]
    raise ValueError(t("Anka always on does not know this system yet: {system}", system=system))


def _environment() -> List[Tuple[str, str]]:
    # Only the folder of the orders: a path, never a key.
    configured = os.environ.get("ANKA_CONFIG_DIR")
    return [("ANKA_CONFIG_DIR", configured)] if configured else []


def _plist(command: Sequence[str]) -> str:
    args = "".join(f"    <string>{escape(part)}</string>\n" for part in command)
    env = "".join(
        f"    <key>{escape(name)}</key>\n    <string>{escape(value)}</string>\n"
        for name, value in _environment()
    )
    environment = f"  <key>EnvironmentVariables</key>\n  <dict>\n{env}  </dict>\n" if env else ""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0">\n<dict>\n'
        f"  <key>Label</key>\n  <string>{LABEL}</string>\n"
        f"  <key>ProgramArguments</key>\n  <array>\n{args}  </array>\n"
        "  <key>RunAtLoad</key>\n  <true/>\n"
        f"{environment}"
        "</dict>\n</plist>\n"
    )


def _unit(command: Sequence[str]) -> str:
    line = " ".join(f'"{part}"' if " " in part else part for part in command)
    lines = [f"Environment={name}={value}" for name, value in _environment()]
    return "\n".join(
        [
            "[Unit]",
            "Description=Anka standing orders",
            "",
            "[Service]",
            f"ExecStart={line}",
            "Restart=on-failure",
            *lines,
            "",
            "[Install]",
            "WantedBy=default.target",
            "",
        ]
    )


def show_steps(steps: Sequence[Step]) -> str:
    """The files and commands in plain text, for the user to read before saying yes."""
    parts = []
    for kind, value in steps:
        if kind == "file":
            path, text = value
            parts.append(f"{t('File')}: {path}\n{text}")
        elif kind == "command":
            parts.append(f"{t('Command')}: {subprocess.list2cmdline(value)}")
        else:
            parts.append(f"{t('Removes')}: {value}")
    return "\n\n".join(parts)


def apply_steps(
    steps: Sequence[Step],
    write: Callable[[Path, str], None],
    run: Callable[[List[str]], int],
    remove: Callable[[Path], None],
) -> None:
    """Carry out the steps in order; the effects are passed in, so tests never reach them."""
    for kind, value in steps:
        if kind == "file":
            write(*value)
        elif kind == "command":
            if run(value) != 0:
                raise RuntimeError(
                    t("The system did not accept: {command}", command=" ".join(value))
                )
        else:
            remove(value)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def _run_command(argv: List[str]) -> int:
    return subprocess.run(argv, check=False, capture_output=True).returncode


def take_lock(path: Path) -> bool:
    """One `always run` at a time: a lock file with the process number. A lock whose process is
    gone is taken over. Returns False when another run is alive."""
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                owner = int(path.read_text(encoding="utf-8").strip() or 0)
            except (OSError, ValueError):
                owner = 0
            if owner and owner != os.getpid() and pid_alive(owner):
                return False
            _remove(path)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(str(os.getpid()))
        return True
    return False


def serve(
    runner: Runner,
    stop: threading.Event,
    interval: float = POLL_SECONDS,
    tell_error: Callable[[str], None] = print,
) -> None:
    """Look at the orders every interval until stop is set. A look that fails is told, not fatal."""
    while not stop.is_set():
        try:
            runner.tick()
        except ValueError as exc:  # A damaged orders file: told, and the next look tries again.
            tell_error(str(exc))
        stop.wait(interval)


def _default_ask(folder: Path, text: str, budget: float, key: str) -> bool:
    """A request as `anka work` makes it: a copy of the project, tests, the budget, and the same
    queue. Only this task is taken, never a task that the user queued for `anka work`."""
    from rich.console import Console

    from anka.execution.autonomous import AutonomousExecutor
    from anka.execution.lane import Lane
    from anka.execution.worker import TaskWorker
    from anka.kernel.store import SUCCEEDED, TaskStore

    store = TaskStore()
    record = store.submit(folder, text, budget, idempotency_key=key)
    console = Console(file=io.StringIO(), quiet=True)

    def make_executor() -> Any:
        return AutonomousExecutor(root_path=folder, console=console, live=False, lane=Lane())

    worker = TaskWorker(store, folder, executor_factory=make_executor, max_total_usd=budget)
    claimed = store.claim_task(record.id, worker.owner)
    if claimed is None:
        store.cancel(
            record.id
        )  # Not left queued for `anka work` to run unseen; the order tries again.
        raise Busy(t("Another task runs in this project"))
    done = asyncio.run(worker.run_task(claimed))
    return done.status == SUCCEEDED


def _default_command(folder: Path, text: str) -> Tuple[Optional[int], str]:
    from anka.cli.when import sandbox_shell

    return sandbox_shell()(text, folder)


def _default_look(order: Order, folder: Path) -> Callable[[], Any]:
    from anka.cli.when import make_look, parse

    return make_look(parse(order.text, folder), folder)


def _trusted(folder: Path) -> bool:
    """Only a project whose files the user said yes to: nothing is asked here, only checked."""
    from anka.agent import trust

    trust.follow_record(folder)
    return trust.allowed(folder) and not trust.declined(folder)


def make_runner(clock: Callable[[], float] = time.time) -> Runner:
    from anka.cli.config import ConfigManager
    from anka.cli.notify import Notifier

    settings = ConfigManager(Path.cwd()).load_config()
    notifier = Notifier(
        "off" if settings.notify == "off" else "desktop", Path.cwd(), quiet=settings.quiet_hours
    )
    return Runner(
        standing.default_paths(),
        ask=_default_ask,
        command=_default_command,
        look=_default_look,
        trusted=_trusted,
        tell=notifier.notice,
        clock=clock,
        release=notifier.release,
    )


def _folder(root: Optional[Path]) -> Path:
    return (root or Path.cwd()).expanduser().resolve()


def _find(orders: List[Order], number: int) -> Order:
    for order in orders:
        if order.id == number:
            return order
    raise typer.BadParameter(
        t("There is no standing order {id}. See them with: anka always list", id=number)
    )


@always_app.command("add")
def add_cmd(
    request: str = typer.Argument("", help="What to do, in quotes"),
    every: str = typer.Option("", "--every", help='Repeat: 2h, 30m, 1d, 03:00, or "mon,fri 03:00"'),
    at: str = typer.Option("", "--at", help="A time of day, such as 09:00"),
    days: str = typer.Option("", "--days", help="With --at: mon-fri, sat,sun or daily"),
    on: str = typer.Option("", "--on", help="Once, at this local time: 2026-01-05T09:00"),
    when: str = typer.Option(
        "",
        "--when",
        help='Start the request when this changes: "pr 12", checks, file PATH or command CMD',
    ),
    run: str = typer.Option(
        "", "--run", help="A plain command for the timer; the model runs only when it fails"
    ),
    budget: float = typer.Option(standing.DEFAULT_BUDGET, "--budget", "-b", help=BUDGET_HELP),
    root: Optional[Path] = ROOT_OPTION,
) -> None:
    """Add a standing order for a project folder."""
    folder = _folder(root)
    path = standing.default_paths()["orders"]
    try:
        orders = standing.load(path)
        order = standing.make(
            folder,
            request=request,
            run=run,
            every=every,
            at=at,
            days=days,
            on=on,
            when=when,
            budget=budget,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    order.id = standing.next_id(orders)
    orders.append(order)
    standing.save(path, orders)
    typer.echo(t("Added standing order {id}: {text}", id=order.id, text=standing.describe(order)))


@always_app.command("list")
def list_cmd() -> None:
    """Show the standing orders."""
    orders = standing.load(standing.default_paths()["orders"])
    if not orders:
        typer.echo(t('No standing orders yet. Add one with: anka always add "REQUEST" --every 2h'))
    for order in orders:
        typer.echo(standing.describe(order))


@always_app.command("remove")
def remove_cmd(number: int = typer.Argument(..., help="The number of the order")) -> None:
    """Remove a standing order."""
    path = standing.default_paths()["orders"]
    orders = standing.load(path)
    orders.remove(_find(orders, number))
    standing.save(path, orders)
    typer.echo(t("Removed standing order {id}.", id=number))


def _set_paused(number: int, paused: bool) -> None:
    path = standing.default_paths()["orders"]
    orders = standing.load(path)
    order = _find(orders, number)
    order.paused = paused
    order.failures = 0
    standing.save(path, orders)
    typer.echo(
        t("Paused standing order {id}.", id=number)
        if paused
        else t("Resumed standing order {id}.", id=number)
    )


@always_app.command("pause")
def pause_cmd(number: int = typer.Argument(..., help="The number of the order")) -> None:
    """Stop a standing order from running until it is resumed."""
    _set_paused(number, True)


@always_app.command("resume")
def resume_cmd(number: int = typer.Argument(..., help="The number of the order")) -> None:
    """Let a paused standing order run again."""
    _set_paused(number, False)


@always_app.command("log")
def log_cmd(number: int = typer.Argument(..., help="The number of the order")) -> None:
    """Show the last lines of what a standing order did."""
    _find(standing.load(standing.default_paths()["orders"]), number)
    lines = standing.log_of(standing.default_paths()["log"], number)
    for line in lines or [t("Nothing has run yet.")]:
        typer.echo(line)


def _confirm_steps(steps: List[Step], question: str, yes: bool) -> bool:
    typer.echo(show_steps(steps))
    if yes:
        return True
    return typer.confirm(question, default=False)


@always_app.command("on")
def on_cmd(yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask first")) -> None:
    """Start `anka always run` at each login of this user. Shows the file first and asks."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise typer.BadParameter(t("Run this as your own user, never as root"))
    steps = login_item(sys.platform, Path.home(), program())
    if not _confirm_steps(steps, t("Make this login item?"), yes):
        typer.echo(t("Nothing was made."))
        return
    apply_steps(steps, _write, _run_command, _remove)
    typer.echo(t("Anka always is set to start at your next login. Stop it with: anka always off"))


@always_app.command("off")
def off_cmd(yes: bool = typer.Option(False, "--yes", "-y", help="Do not ask first")) -> None:
    """Remove the login item that `anka always on` made."""
    steps = logout_item(sys.platform, Path.home())
    if not _confirm_steps(steps, t("Remove this login item?"), yes):
        typer.echo(t("Nothing was removed."))
        return
    apply_steps(steps, _write, _run_command, _remove)
    typer.echo(t("Anka always is no longer started at login."))


@always_app.command("run")
def run_cmd() -> None:
    """Look at the standing orders every 30 seconds. This is what the login item starts."""
    lock = config_root() / "always.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    if not take_lock(lock):
        typer.echo(t("Anka always is already running."), err=True)
        raise typer.Exit(code=1)
    stop = threading.Event()
    if os.name == "posix":
        signal.signal(
            signal.SIGTERM, lambda *_: stop.set()
        )  # Stop cleanly, as a service manager asks.
    try:
        serve(make_runner(), stop, tell_error=lambda text: typer.echo(text, err=True))
    except KeyboardInterrupt:
        pass
    finally:
        if lock.exists() and lock.read_text(encoding="utf-8").strip() == str(os.getpid()):
            _remove(lock)


def build() -> typer.Typer:
    """The `anka always` commands, added to the main app by main.py."""
    return always_app
