# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The /place command: places on your own computers, and long jobs sent to them.

Each step that sends something or saves a place asks first; the files that would go are shown
with the question. The places and jobs themselves are in anka/execution/places.py.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from anka.cli import cloud_console, place_window
from anka.cli.language import t
from anka.execution import places

if TYPE_CHECKING:
    from anka.cli.shell import AnkaShell

USAGE = (
    "/place [list | window | add NAME HOST | run [NAME] TASK | status JOB | log JOB [LINES] | stop JOB"
    " | remove-job JOB | remove NAME | cloud ...]"
)


async def command(shell: "AnkaShell", argument: str) -> None:
    action, _, rest = argument.strip().partition(" ")
    rest = rest.strip()
    try:
        if action in ("", "list"):
            _show_list(shell)
        elif action == "window":
            found = places.load_places()
            shell.console.print(place_window.show(found, places.list_jobs()), markup=False)
        elif action == "add":
            name, _, host = rest.partition(" ")
            if not name or not host.strip():
                raise RuntimeError(t("Usage: {usage}", usage="/place add NAME HOST"))
            if not await shell._yes(
                t(
                    "Save place {name} for {host}? Nothing is sent by saving it.",
                    name=name,
                    host=host.strip(),
                )
            ):
                shell.console.print(f"[dim]{t('Nothing was saved.')}[/dim]")
                return
            place = places.add_place(name, host)
            shell.console.print(f"[green]✓ {t('Saved')}[/green] {place.name} · {place.host}")
        elif action == "cloud":
            await cloud_console.command(shell, rest)
        elif action == "run":
            await _run(shell, rest)
        elif action == "status":
            await _status(shell, rest)
        elif action == "log":
            job_id, _, count = rest.partition(" ")
            if not job_id:
                raise RuntimeError(t("Usage: {usage}", usage="/place log JOB [LINES]"))
            lines = int(count) if count.strip().isdigit() else 20
            text = await asyncio.to_thread(places.tail, job_id.strip(), lines)
            shell.console.print(text or t("The log is empty."), markup=False, highlight=False)
        elif action == "remove-job":
            if not rest:
                raise RuntimeError(t("Usage: {usage}", usage="/place remove-job JOB"))
            if not await shell._yes(
                t("Remove the copy of job {job} on its place? Its patch here stays.", job=rest)
            ):
                shell.console.print(f"[dim]{t('Nothing was removed.')}[/dim]")
                return
            job = await asyncio.to_thread(places.remove_job, rest, True)
            shell.console.print(f"{job.id} · {job.status}", markup=False, highlight=False)
        elif action == "stop":
            if not rest:
                raise RuntimeError(t("Usage: {usage}", usage="/place stop JOB"))
            if not await shell._yes(
                t("Stop job {job} on its place? Its changes there stay.", job=rest)
            ):
                shell.console.print(f"[dim]{t('Nothing was stopped.')}[/dim]")
                return
            job = await asyncio.to_thread(places.stop, rest, True)
            shell.console.print(f"{job.id} · {job.status}", markup=False, highlight=False)
        elif action == "remove":
            if not rest:
                raise RuntimeError(t("Usage: {usage}", usage="/place remove NAME"))
            if not await shell._yes(t("Remove place {name}? Its jobs stay.", name=rest)):
                shell.console.print(f"[dim]{t('Nothing was removed.')}[/dim]")
                return
            places.remove_place(rest)
            shell.console.print(f"[green]✓ {t('Removed')}[/green] {rest}")
        else:
            raise RuntimeError(t("Usage: {usage}", usage=USAGE))
    except places.PlaceError as exc:
        raise RuntimeError(str(exc)) from exc


def _show_list(shell: "AnkaShell") -> None:
    found = places.load_places()
    line = cloud_console.place_line(shell)
    if line:
        shell.console.print(line, markup=False, highlight=False)
    if not found and not line:
        shell.console.print(f"[dim]{t('No places yet. Add one with /place add NAME HOST.')}[/dim]")
    for place in found.values():
        shell.console.print(f"{place.name} · {place.host}", markup=False, highlight=False)
    for job in places.list_jobs()[-10:]:
        line = f"{job.id} · {job.place} · {job.status} · {job.task[:60]}"
        shell.console.print(line, markup=False, highlight=False)


def _pick_place(rest: str):
    """The place named first in the words, or the only place when the words name none.

    A sentence that names its place starts the words with "@": then that place must exist.
    """
    found = places.load_places()
    if rest.startswith("@"):
        name, _, task = rest[1:].partition(" ")
        if name not in found:
            raise RuntimeError(t("There is no place named {name}", name=name))
        return found[name], task.strip()
    first, _, task = rest.partition(" ")
    if first in found and task.strip():
        return found[first], task.strip()
    if len(found) == 1:
        return next(iter(found.values())), rest.strip()
    if not found:
        raise RuntimeError(t("No places yet. Add one with /place add NAME HOST."))
    raise RuntimeError(t("Name the place first: {names}", names=", ".join(sorted(found))))


async def _run(shell: "AnkaShell", rest: str) -> None:
    place, task = _pick_place(rest)
    if not task:
        raise RuntimeError(t("Usage: {usage}", usage="/place run [NAME] TASK"))
    root = shell.root_path
    shown = await asyncio.to_thread(places.preview, root, place)
    if not shown.files:
        raise RuntimeError(t("Nothing to send: git tracks no files that may be sent"))
    budget = shell.cfg.budget.max_usd_per_task
    if not await shell._yes(shown.question(task, budget)):
        shell.console.print(f"[dim]{t('Nothing was sent.')}[/dim]")
        return
    job = await asyncio.to_thread(places.start, root, place, task, shown, True, budget)
    look = t("look with /place status {job}", job=job.id)
    shell.console.print(f"[green]✓ {t('Sent')}[/green] {job.id} [dim]· {look}[/dim]")


async def _status(shell: "AnkaShell", job_id: str) -> None:
    if not job_id:
        raise RuntimeError(t("Usage: {usage}", usage="/place status JOB"))
    job = await asyncio.to_thread(places.refresh, job_id.strip())
    shell.console.print(f"{job.id} · {job.place} · {job.status}", markup=False, highlight=False)
    if job.exit_code is not None:
        shell.console.print(f"{t('exit code')}: {job.exit_code}", markup=False, highlight=False)
    if job.patch:
        shell.console.print(
            f"{t('The change came back as a patch. Anka did not apply it; read it here:')} {job.patch}",
            markup=False,
            highlight=False,
        )
    for note in job.notes:
        shell.console.print(note, markup=False, highlight=False)
