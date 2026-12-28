# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Lagari jobs for every front end: the console and the window ask the same questions and keep the same rules.

No shell and no window is needed here. A front end shows the question it gets back and asks the
user; the answer comes back as `confirmed`. The rules (text, company rules, permission, the chosen
project and agent, the limits) are the ones in anka/execution/lagari_jobs.py.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from anka.cli.language import t
from anka.execution import lagari_jobs as jobs


class Refused(RuntimeError):
    """A reason for the user; nothing was sent or changed."""


def connection(hub: Any) -> Tuple[jobs.Call, jobs.Tools]:
    """The call and tools of a running lagari server; nothing is started here."""
    server = hub.server(jobs.SERVER) if hub is not None else None
    if server is None or not server.running:
        raise Refused(t("No Lagari is connected. Say: connect to Lagari"))
    tools = jobs.tools_from_hub(hub)
    if tools.missing():
        raise Refused(t("This Lagari has no tools for jobs yet; update it"))
    return jobs.caller(hub, tools), tools


def connected(hub: Any) -> bool:
    server = hub.server(jobs.SERVER) if hub is not None else None
    return bool(server is not None and server.running and not jobs.tools_from_hub(hub).missing())


def company_check() -> None:
    """Refuses before anything else when the company or the computer rules do not allow Lagari jobs."""
    verdict, _where = jobs.company_verdict()
    if verdict == "unreadable":
        raise Refused(t("The company or computer rules cannot be read; nothing was started"))
    if verdict == "deny":
        raise Refused(t("A company or computer rule does not allow Lagari jobs"))


async def targets(call: jobs.Call) -> Dict[str, list]:
    """The projects and agents Lagari offers; empty lists when it cannot tell."""
    try:
        payload = await call("state", {})
    except jobs.CloudError:
        return {"projects": [], "agents": []}
    return {"projects": jobs.projects_from(payload), "agents": jobs.agents_from(payload)}


async def plan_start(
    call: jobs.Call, text: str, project: str = "", agent: str = ""
) -> Dict[str, Any]:
    """What a start needs: the target and, unless the user let Anka start alone, the question to ask.

    Returns {"choose": {...}} when no project and agent are chosen yet, so the front end can ask.
    """
    company_check()
    jobs.check_text(text)
    if not project or not agent:
        chosen = jobs.choice()
        if chosen is not None:
            project, agent = chosen
    if not project or not agent:
        return {"choose": await targets(call)}
    jobs.check_names(project, agent)
    standing = jobs.standing()
    tokens: Optional[int] = None
    if standing and standing.get("project") == project and standing.get("agent") == agent:
        tokens = int(standing.get("tokens_per_job") or 0) or None
    alone = jobs.may_start_alone(project, agent, tokens or 0, jobs._day())
    return {
        "project": project,
        "agent": agent,
        "tokens": tokens,
        "alone": alone,
        "question": None if alone else jobs.question(project, agent, text, tokens),
    }


async def start(
    call: jobs.Call, tools: jobs.Tools, plan: Dict[str, Any], text: str, approved: bool
) -> Dict[str, Any]:
    """Starts a planned job; `approved` is the user's yes to the question, or True when none was needed."""
    if plan.get("question") and not approved:
        raise Refused(t("Nothing was sent."))
    return await jobs.start(
        call, plan["project"], plan["agent"], text, plan.get("tokens"), True, tools
    )


async def stop(call: jobs.Call, run: str, approved: bool) -> Dict[str, Any]:
    if not approved:
        raise Refused(t("Nothing was stopped."))
    return await jobs.stop(call, run, True)


def sentence(record: Dict[str, Any]) -> str:
    """One job as a sentence for the window: its number, agent, project and state."""
    return t(
        "Job {run} · {agent} in {project} · {state}",
        run=record.get("run") or "-",
        agent=record.get("agent") or "-",
        project=record.get("project") or "-",
        state=record.get("state") or "-",
    )


async def status(call: Optional[jobs.Call]) -> Dict[str, Any]:
    """The state a front end shows: the permission, the chosen agent, the company verdict and the jobs."""
    chosen = jobs.choice()
    permission = jobs.permission()
    verdict, _where = jobs.company_verdict()
    if chosen is not None and call is not None:
        try:
            await jobs.look(call, chosen[0])
        except (jobs.CloudError, jobs.Broken):
            pass  # The list shows what is known; the next look tries again.
    mine = [r for r in jobs.records() if chosen is not None and r.get("project") == chosen[0]]
    return {
        "mode": permission["mode"],
        "answered": permission["answered"],
        "project": chosen[0] if chosen else "",
        "agent": chosen[1] if chosen else "",
        "verdict": verdict,
        "jobs": [
            {
                "run": str(r.get("run") or ""),
                "state": r.get("state", ""),
                "line": sentence(r),
                "given": bool(r.get("given")),
                "answer": bool(r.get("answer")),
            }
            for r in mine[-10:]
        ],
    }


def use_here(run: str) -> Tuple[Dict[str, Any], str]:
    """The record of a finished job that may go into the conversation as data, and the framed text.

    Raises Refused when the job has no answer yet or was given already; the caller adds the message.
    """
    if not jobs.JOB_NUMBER.fullmatch(str(run)):
        raise Refused(t("Usage: {usage}", usage="/place cloud here N"))
    record = jobs.find_run(run)
    if record is None or not record.get("answer"):
        raise Refused(t("Job {run} has no answer yet", run=run))
    if record.get("given"):
        raise Refused(t("Job {run} was already given to the model", run=run))
    return record, jobs.use_as_data(record)


def set_permission(mode: str) -> None:
    """ "ask" or "limits". Under "limits" the chosen agent gets the default limits, as in the console."""
    jobs.set_permission(mode)
    chosen = jobs.choice()
    if mode == "limits" and chosen is not None:
        limits = jobs.DEFAULT_LIMITS
        jobs.set_standing(
            chosen[0],
            chosen[1],
            limits["tokens_per_job"],
            limits["jobs_per_day"],
            limits["tokens_per_day"],
        )


def choose(project: str, agent: str) -> None:
    """The project and agent of the jobs; a name is one Lagari gives: letters, digits, dots and dashes."""
    for name in (project, agent):
        if not jobs.LAGARI_NAME.fullmatch(name or ""):
            raise Refused(t("Usage: {usage}", usage="project agent"))
    jobs.set_choice(project, agent)
    if jobs.permission()["mode"] == "limits" and jobs.permission()["answered"]:
        set_permission("limits")  # The chosen agent gets the default limits, as in the console.
