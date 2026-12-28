# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The cloud part of /place: jobs in the user's own Lagari Core, from the connected lagari server.

Starting and stopping ask first, with the text, the project, the agent and the limit shown, unless
the user chose "start them by itself, within limits" and no company or computer rule asks. The
question about that choice comes up when Lagari is connected, and at the first job if it was not
answered. The jobs themselves are in anka/execution/lagari_jobs.py.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional

from rich.markup import escape
from rich.text import Text

from anka.cli.language import t
from anka.cli.ui.select import Option
from anka.execution import lagari_jobs as jobs
from anka.execution import lagari_service as service
from anka.protocols.messages import AnkaMessage, MessageRole

if TYPE_CHECKING:
    from anka.cli.shell import AnkaShell

USAGE = (
    "/place cloud [run TEXT | jobs | show N | stop N | use PROJECT AGENT | ask"
    " | allow PROJECT AGENT TOKENS_PER_JOB JOBS_PER_DAY TOKENS_PER_DAY | allow off | here N]"
)


def place_line(shell: "AnkaShell") -> str:
    """The Lagari place in /place's list, when a connected lagari server is there; else ""."""
    hub = getattr(shell, "mcp", None)
    server = hub.server(jobs.SERVER) if hub is not None else None
    if server is None or not server.running:
        return ""
    if jobs.tools_from_hub(hub).missing():
        return t("lagari · this Lagari has no tools for jobs yet; update it")
    return t("lagari · your cloud, Lagari Core · /place cloud")


async def _lagari(shell: "AnkaShell"):
    await shell._start_mcp()
    return _connected(shell)


def _connected(shell: "AnkaShell"):
    """The call and tools of a running lagari server; nothing is started here."""
    server = shell.mcp.server(jobs.SERVER)
    if server is None or not server.running:
        raise RuntimeError(t("No Lagari is connected. Say: connect to Lagari"))
    tools = jobs.tools_from_hub(shell.mcp)
    if tools.missing():
        raise RuntimeError(t("This Lagari has no tools for jobs yet; update it"))
    return jobs.caller(shell.mcp, tools), tools


async def _pick(shell: "AnkaShell", question: str, values: List[str]) -> Optional[str]:
    options = [Option(value, value, key=str(index + 1)) for index, value in enumerate(values[:9])]
    return await shell.screen.choose_async(question, options, values[0])


# The question about starting by itself ----------------------------------------------------------


async def ask_permission(shell: "AnkaShell") -> None:
    """Asked once, openly: ask before each job, or start by itself within the limits shown."""
    if jobs.permission()["answered"]:
        return
    chosen = jobs.choice()
    where = (
        t("project {project}, agent {agent}", project=chosen[0], agent=chosen[1])
        if chosen
        else t("the project and agent are asked when you start a job")
    )
    limits = jobs.DEFAULT_LIMITS
    question = t(
        "Start Lagari jobs by themselves? {where}. Limits: {per_job} tokens a job, {per_day} jobs a day, {day_tokens} tokens a day. Until you choose, Anka asks before each job.",
        where=where,
        per_job=limits["tokens_per_job"],
        per_day=limits["jobs_per_day"],
        day_tokens=limits["tokens_per_day"],
    )
    options = [
        Option("ask", t("Ask me before each job"), key="a"),
        Option("limits", t("Start them by itself, within limits"), key="l"),
    ]
    answer = await shell.screen.choose_async(question, options, "ask")
    if answer == "limits":
        service.set_permission("limits")
        shell.console.print(
            t(
                "Lagari jobs start by themselves within these limits. Say: stop starting cloud jobs by yourself, to change it."
            ),
            markup=False,
            highlight=False,
        )
    elif answer == "ask":
        service.set_permission("ask")


async def on_connect(shell: "AnkaShell") -> None:
    """Called when the servers have started: the permission question, then the quiet watch."""
    if not jobs.permission()["answered"] and _connected_quiet(shell):
        await ask_permission(shell)
    if jobs.unfinished_records():
        start_watch(shell)


def _connected_quiet(shell: "AnkaShell") -> bool:
    server = shell.mcp.server(jobs.SERVER) if shell.mcp is not None else None
    return bool(
        server is not None and server.running and not jobs.tools_from_hub(shell.mcp).missing()
    )


# Choosing the project and agent -----------------------------------------------------------------


async def _target(shell: "AnkaShell", call) -> tuple:
    """The chosen project and agent; with none chosen, asked once from Lagari's state and kept."""
    chosen = jobs.choice()
    if chosen is not None:
        return chosen
    try:
        payload = await call("state", {})
    except jobs.CloudError as exc:
        raise RuntimeError(
            t("Say the project and agent first: /place cloud use PROJECT AGENT")
        ) from exc
    agents = jobs.agents_from(payload)
    projects = jobs.projects_from(payload)
    if not agents or not projects:
        raise RuntimeError(t("Say the project and agent first: /place cloud use PROJECT AGENT"))
    project = projects[0]
    if len(projects) > 1:
        picked = await _pick(shell, t("Which project in your cloud?"), projects)
        if picked is None:
            raise RuntimeError(t("Nothing was chosen; nothing was sent"))
        project = picked
    agent = agents[0]
    if len(agents) > 1:
        picked = await _pick(shell, t("Which agent should do it?"), agents)
        if picked is None:
            raise RuntimeError(t("Nothing was chosen; nothing was sent"))
        agent = picked
    jobs.set_choice(project, agent)
    if jobs.permission()["mode"] == "limits" and jobs.permission()["answered"]:
        service.set_permission("limits")
    return project, agent


# Commands ---------------------------------------------------------------------------------------


async def command(shell: "AnkaShell", rest: str) -> None:
    action, _, words = rest.strip().partition(" ")
    words = words.strip()
    if action == "use":
        project, _, agent = words.partition(" ")
        if not project or not agent.strip():
            raise RuntimeError(t("Usage: {usage}", usage="/place cloud use PROJECT AGENT"))
        jobs.set_choice(project, agent.strip())
        shell.console.print(
            f"[green]✓ {t('Saved')}[/green] {escape(project)} · {escape(agent.strip())}"
        )
        return
    if action == "ask":
        jobs.set_permission("ask")
        shell.console.print(
            t("Lagari jobs are asked before each start again."), markup=False, highlight=False
        )
        return
    if action == "allow":
        if words == "off":
            jobs.set_permission("ask")
            shell.console.print(
                t("Jobs in your cloud start only after your yes again."),
                markup=False,
                highlight=False,
            )
            return
        parts = words.split()
        if len(parts) != 5 or not all(p.isdigit() for p in parts[2:]):
            raise RuntimeError(
                t(
                    "Usage: {usage}",
                    usage="/place cloud allow PROJECT AGENT TOKENS_PER_JOB JOBS_PER_DAY TOKENS_PER_DAY",
                )
            )
        project, agent = parts[0], parts[1]
        per_job, per_day, day_tokens = int(parts[2]), int(parts[3]), int(parts[4])
        question = t(
            "Start jobs in your cloud without asking, for project {project} and agent {agent}, within {per_job} tokens a job, {per_day} jobs a day and {day_tokens} tokens a day? Anka never approves a suspended job.",
            project=project,
            agent=agent,
            per_job=per_job,
            per_day=per_day,
            day_tokens=day_tokens,
        )
        if not await shell._yes(question):
            shell.console.print(f"[dim]{t('Nothing was changed.')}[/dim]")
            return
        jobs.set_choice(project, agent)
        jobs.set_standing(project, agent, per_job, per_day, day_tokens)
        jobs.set_permission("limits")
        return
    call, tools = await _lagari(shell)
    try:
        if action == "run":
            await _run(shell, call, tools, words)
        elif action in ("", "jobs"):
            await _jobs(shell, call)
        elif action == "show":
            await _show(shell, call, words)
        elif action == "here":
            _here(shell, words)
        elif action == "stop":
            await _stop(shell, call, words)
        else:
            raise RuntimeError(t("Usage: {usage}", usage=USAGE))
    except jobs.CloudError as exc:
        raise RuntimeError(str(exc)) from exc
    except jobs.Broken as exc:
        raise RuntimeError(t("The line to the cloud broke; try again in a moment")) from exc


async def _run(shell: "AnkaShell", call, tools, text: str) -> None:
    if not text:
        raise RuntimeError(t("Usage: {usage}", usage="/place cloud run TEXT"))
    service.company_check()
    jobs.check_text(text)
    if not jobs.permission()["answered"]:
        await ask_permission(shell)
    project, agent = await _target(shell, call)
    # The rules and the limits are the window's too: see anka/execution/lagari_service.py.
    plan = await service.plan_start(call, text, project, agent)
    alone = plan["alone"]
    if plan["question"] and not await shell._yes(plan["question"]):
        shell.console.print(f"[dim]{t('Nothing was sent.')}[/dim]")
        return
    record = await service.start(call, tools, plan, text, approved=True)
    start_watch(shell)  # The line that tells how the job ends comes quietly, without a model.
    where = t("Started in {project} with {agent}", project=escape(project), agent=escape(agent))
    if alone:
        where = t(
            "Started in {project} with {agent}, within your limits",
            project=escape(project),
            agent=escape(agent),
        )
    stop = t("stop job {run} stops it", run=record.get("run"))
    shell.console.print(f"[green]✓[/green] {where}. [dim]{stop}[/dim]")


async def _jobs(shell: "AnkaShell", call) -> None:
    chosen = jobs.choice()
    if chosen is None:
        raise RuntimeError(t("Say the project and agent first: /place cloud use PROJECT AGENT"))
    await jobs.look(call, chosen[0])
    mine = [r for r in jobs.records() if r.get("project") == chosen[0]]
    if not mine:
        shell.console.print(t("No jobs in your cloud yet."), markup=False, highlight=False)
    for record in mine[-10:]:
        shell.console.print(jobs._line(record), markup=False, highlight=False)


async def _show(shell: "AnkaShell", call, run: str) -> None:
    if not jobs.JOB_NUMBER.fullmatch(run):
        raise RuntimeError(t("Usage: {usage}", usage="/place cloud show N"))
    record = jobs.find_run(run)
    if record is None:
        raise RuntimeError(t("No job {run} is known here; ask for the jobs first", run=run))
    await jobs.look(call, record["project"], run=run)
    record = jobs.find_run(run) or record
    shell.console.print(jobs.answer_text(record), markup=False, highlight=False)


def _here(shell: "AnkaShell", run: str) -> None:
    """The answer goes into the conversation as data, framed, without a typed turn; once per job."""
    try:
        record, framed = service.use_here(run)
    except service.Refused as exc:
        found = jobs.find_run(run)
        if found is not None and found.get("given"):
            shell.console.print(
                t("Job {run} was already given to the model", run=run),
                markup=False,
                highlight=False,
            )
            return
        raise RuntimeError(str(exc)) from exc
    shell.agent.messages.append(
        AnkaMessage(MessageRole.USER, framed, {"unattended": True, "lagari_job": run})
    )
    jobs.mark_given(record)
    shell.console.print(
        t("Kept for this conversation as data: job {run}", run=run), markup=False, highlight=False
    )


async def _stop(shell: "AnkaShell", call, run: str) -> None:
    if not jobs.JOB_NUMBER.fullmatch(run):
        raise RuntimeError(t("Usage: {usage}", usage="/place cloud stop N"))
    if not await shell._yes(t("Stop job {run} in your cloud? What it did so far stays.", run=run)):
        shell.console.print(f"[dim]{t('Nothing was stopped.')}[/dim]")
        return
    record = await service.stop(call, run, approved=True)
    shell.console.print(jobs._line(record), markup=False, highlight=False)


# Watch ------------------------------------------------------------------------------------------


def start_watch(shell: "AnkaShell") -> None:
    """A quiet loop that asks Lagari for open jobs; it tells each end or wait once; it never calls a model."""
    if getattr(shell, "_cloud_watch", None) is not None:
        return  # One loop per console.
    shell._cloud_watch = watch_hub(
        lambda: shell.mcp, lambda line: shell.console.print(Text(f"! {line}"))
    )


def stop_watch(shell: "AnkaShell") -> None:
    task = getattr(shell, "_cloud_watch", None)
    if task is not None:
        task.cancel()
        shell._cloud_watch = None


def watch_hub(
    hub_of: Callable[[], Any], tell_line: Callable[[str], None]
) -> "asyncio.Future[None]":
    """The watch for any holder of the tool hub: a window's session uses its own hub and notices."""
    return asyncio.ensure_future(_watch(hub_of, tell_line))


async def _watch(hub_of: Callable[[], Any], tell_line: Callable[[str], None]) -> None:
    pause: Optional[float] = None
    while True:
        changed = False
        try:
            hub = hub_of()
            if hub is not None and _ready(hub):
                call = jobs.caller(hub, jobs.tools_from_hub(hub))
                for project in sorted({r["project"] for r in jobs.unfinished_records()}):
                    for change in await jobs.look(call, project):
                        changed = True
                        _tell(tell_line, change)
        except (jobs.CloudError, jobs.Broken, RuntimeError):
            pass  # Silent without a connection; the next look tries again.
        pause = jobs.next_pause(pause, changed)
        await asyncio.sleep(pause)


def _ready(hub: Any) -> bool:
    server = hub.server(jobs.SERVER)
    return bool(server is not None and server.running and not jobs.tools_from_hub(hub).missing())


def _tell(tell_line: Callable[[str], None], change: Dict[str, Any]) -> None:
    if change["now"] not in ("done", "failed", "suspended"):
        return
    record = jobs.find_run(str(change["run"]))
    if record is None or not jobs.mark_told(record, change["now"]):
        return  # Another console or window has told it already.
    tell_line(jobs.line_for(change))
