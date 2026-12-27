# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Interactive console."""

from __future__ import annotations

import asyncio
import base64
import copy
import dataclasses
import getpass
import logging
import os
import re
import shlex
import shutil
import signal
import subprocess
import time
import webbrowser
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import (
    Any,
    Awaitable,
    Callable,
    ContextManager,
    Dict,
    Iterable,
    Iterator,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
)
from urllib.parse import urlsplit

from rich.console import RenderableType
from rich.markup import escape
from rich.table import Table
from rich.text import Text

from anka import __version__, merge_pr, scan_model
from anka.agent import (
    Agent,
    TurnReport,
    choices,
    context_view,
    goal_check,
    overview,
    plan_comments,
    point,
    properties,
    questions,
    quick_spec,
    specs,
    talk,
    trust,
)
from anka.agent.danger import ADMIN_LINE, refusal, started_as_admin
from anka.agent.documents import find_documents
from anka.agent.excerpts import find_excerpts
from anka.agent.goal import Goal, describe_goal, parse_goal, run_goal
from anka.agent.guidance import GuidanceStore, fitted, room_chars, size_text
from anka.agent.hooks import Hooks
from anka.agent.images import find_images, image_names
from anka.agent.instructions import Source, described
from anka.agent.mcp import RESOURCE_MENTION, McpHub, McpResult, prompt_arguments, resources_in
from anka.agent.meaning import ranked
from anka.agent.named_rules import RuleError, named_rules
from anka.agent.named_rules import load as load_rule
from anka.agent.notes import NoteError, Notes
from anka.agent.outside import Hit, OutsideError, OutsideFolders
from anka.agent.pages import find_browser
from anka.agent.permissions import KINDS, Permissions
from anka.agent.policy import policy_from
from anka.agent.programs import Programs
from anka.agent.prompts import INSTRUCTION_FILES, project_instructions, remember, safe_to_send
from anka.agent.record import Record
from anka.agent.skills import find_skills
from anka.agent.sources import PageHit, SourceError, WebSources, checked_url
from anka.agent.specialists import find_specialists
from anka.agent.specs import Plan, Spec, SpecError, Task
from anka.agent.websearch import WebSearch
from anka.cli import (
    actions,
    always_cmd,
    away,
    backup_cmd,
    board,
    bug_report,
    changes,
    feedback,
    free_notes,
    goal_commands,
    helper_console,
    helper_words,
    hooks_console,
    import_session,
    keys_console,
    kiro_import,
    language,
    log_cmd,
    look_setting,
    mcp_console,
    models_cmd,
    outdated,
    packages_cmd,
    parts_console,
    plain_words,
    recipe_console,
    route,
    skill_console,
    status_line,
    style_console,
    terminal_background,
    update,
    ways,
    when,
)
from anka.cli import follow as pr_follow
from anka.cli import settings as file_settings
from anka.cli import together as copies
from anka.cli import worktree as worktrees
from anka.cli.capture import Capture
from anka.cli.capture import given as output_given
from anka.cli.commands import (
    COMMAND_LIST,
    COMMANDS,
    COMMON,
    KEYS,
    own_commands,
    resolve_command,
    suggest_command,
)
from anka.cli.comments import show_answers, show_found
from anka.cli.config import ConfigManager
from anka.cli.context import WorkspaceDetector
from anka.cli.copy_text import answer_back, code_blocks, first_line
from anka.cli.credentials import SEARCH_SERVICES, SUPPORTED_PROVIDERS, CredentialManager
from anka.cli.diagnostics import render_checks, run_checks
from anka.cli.find import excerpt as search_excerpt
from anka.cli.find import search as search_conversation
from anka.cli.free_notes import wait_text
from anka.cli.language import counted, t
from anka.cli.loop import REASON_BUDGET, TimedLoop, parse_interval, run_timer
from anka.cli.notify import Notifier, of_turn
from anka.cli.rules import render_rules
from anka.cli.specs import (
    make_ask,
    said,
    show_changes,
    show_checks,
    show_done,
    show_gaps,
    show_reopened,
    show_specs,
    show_spent,
    show_task,
)
from anka.cli.ui import ComposerState
from anka.cli.ui.activity_view import ActivityPanel
from anka.cli.ui.agent_view import AgentView
from anka.cli.ui.composer import MODES, OLD_MODE_WORDS, Status
from anka.cli.ui.diff import render_diff_lines
from anka.cli.ui.palette import APPEARANCES, LOOK, MASCOTS, PALETTES, remember_background
from anka.cli.ui.screen import Screen, ScreenWriter
from anka.cli.ui.select import Option
from anka.cli.ui.spending import totals
from anka.cli.ui.style import apply_look, clip, duration, make_console, printable, seconds_text
from anka.cli.ui.task_view import SideBySide
from anka.cli.worktree import WorktreeError
from anka.conversation import private as private_folder
from anka.conversation.export import as_markdown, export_name, write_new
from anka.conversation.forget import forget
from anka.conversation.session import SESSION_ID, ConversationSession, SessionManager
from anka.execution import autocommit, takeback
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.awake import KeepAwake
from anka.execution.isolation import commands_isolated, isolation_available
from anka.execution.lane import Lane
from anka.execution.process import GIT
from anka.execution.redo import Redo
from anka.execution.validation import (
    ConditionResult,
    ValidationReport,
    ValidationStatus,
    WorkspaceValidator,
)
from anka.execution.worker import TaskWorker
from anka.gateway import (
    EFFORTS,
    AIGateway,
    TaskUsage,
    free,
    ledger,
    resolve_default_model,
    retention,
)
from anka.gateway.router import FREE_MODEL, ROLE_LABELS, endpoint_models, save_model
from anka.github import GitHubError, read_failed_checks
from anka.kernel.store import QUEUED, RUNNING, TaskRecord, TaskStore
from anka.models.adapters.http import ProviderError
from anka.models.adapters.local_ollama import (
    embed_texts,
    list_local_models,
    local_embedding_model,
)
from anka.pull_comments import read_pull_comments
from anka.review_guide import guide_lines
from anka.review_pr import ReviewError
from anka.screen.live import LiveWatch
from anka.workspace import config_root, resolve_workspace_path

logger = logging.getLogger("anka.cli.shell")

PALETTES_HINTS = {name: palette.description for name, palette in PALETTES.items()}
APPEARANCE_HINTS = {
    "system": "the terminal's background, or colors that read on both",
    "dark": "for a dark terminal",
    "light": "for a white or light terminal",
}
MODE_ALIASES = {"safe": "ask", "autonomous": "auto", "act": "ask"}
STATUS_COLORS = {"succeeded": "green", "failed": "red", "running": "cyan", "cancelled": "yellow"}
MAX_DIFF_LINES = 400
# What of a prompt from a server is shown before it is sent.
PREVIEW_LINES = 3
PREVIEW_WIDTH = 120
MAX_TITLE_CHARS = 80
# Of a question, for the hooks that hear that Anka waits.
MAX_ABOUT_CHARS = 500

# Under a plan on the screen: how to comment on it, or go.
PLAN_HINT = "Comment on a step with 2: text, or on the whole plan with any line. Enter or go carries it out; Esc leaves."

INIT_REQUEST = """\
Write AGENTS.md in the project folder: a short guide for coding agents that work here. Explore the
project first. Cover only what cannot be seen at a glance: how to install, run, test, and lint (the
exact commands, verified in the configuration files), how the code is organized, and conventions
that differ from the usual. At most 60 lines, no generic advice. If AGENTS.md exists, improve it."""
REVIEW_SCOPE = (
    "Review the uncommitted changes in this project (git diff HEAD, plus untracked files)."
)
BRANCH_SCOPE = (
    "Review everything that changed in this project since it left {base} "
    "(git diff --merge-base {base}, plus untracked files)."
)
REVIEW_REQUEST = f"""\
{REVIEW_SCOPE} Read the
surrounding code where needed. Report only real problems: bugs, security issues, broken edge cases,
missing error handling that matters. For each, give path:line, what goes wrong and when, and the
fix, most serious first. If there are none, say so. Do not change any files."""
COMMIT_REQUEST = """\
Commit the current changes. Look at git status, git diff HEAD, and the recent git log first. Leave
out files that clearly do not belong in a commit, such as secrets or build output, and say so. Write
one commit message in the style of the log. Do not push, and do not amend earlier commits."""

PR_REQUEST = """\
Open a pull request for the work on this branch. Look at git status, the current branch, the remotes,
and the log and diff against the remote's default branch first. If the current branch is the default
branch, create a fitting branch. Commit uncommitted changes that belong to the work; leave out secrets
and build output, and say so. Never force-push and never push to the default branch. Push the branch,
then create the pull request with `gh pr create`, with a short title and a body that says what changed
and why, and how it was tested, if it was. If one exists for this branch, only push. Commands that use
the network or change .git need access full. End with the address of the pull request."""


SEARCH_HINT = 100


# Commands that keep something on disk or start work that outlives the conversation.
PRIVATE_REFUSED = frozenset(
    {
        "/resume",
        "/fork",
        "/remember",
        "/memory",
        "/queue",
        "/work",
        "/spec",
        "/loop",
        "/when",
        "/goal",
    }
)


class ExitConsole(Exception):
    """Raised by /exit to leave the loop."""


class AnkaInteractiveShell:
    """Read requests and commands until the user leaves."""

    # Since when /away counts: the last visit, read when the console opened.
    away_since: Optional[float] = None

    def __init__(self) -> None:
        LOOK.load()
        language.load()
        self.console = make_console(ScreenWriter())
        self.root_path = Path.cwd().resolve()
        self.config_mgr = ConfigManager(workspace_path=self.root_path)
        LOOK.appearance = look_setting.read(self.config_mgr.global_config_path)
        self.cfg = self.config_mgr.load_config()
        self.cred_mgr = CredentialManager()
        self.gateway = AIGateway(credential_manager=self.cred_mgr)
        self.gateway.project = str(self.root_path)
        self.detector = WorkspaceDetector(self.root_path)
        self.store = TaskStore()
        self.permissions = Permissions(self.root_path)
        self.policy = policy_from(self.cfg)
        # Set by /model, so that the choice also beats ANKA_MODEL.
        self.model_override = ""
        # From the user's own settings; /effort changes it for this session.
        self.effort = self.cfg.effort
        # What was sent, and the part of it that the user typed.
        self.last_request: Tuple[str, str] = ("", "")
        # The user's keys and status line, with what was not usable; told once at start.
        self.key_resolved = keys_console.resolve(self.cfg.keys)
        self.status_resolved = status_line.resolve(self.cfg.status_line)
        self.key_notes = [*self.key_resolved.notes, *self.status_resolved.notes]
        self.screen = Screen(
            ComposerState(
                workspace_name=self.root_path.name,
                git_branch="",
                model_name="",
                max_budget_usd=self.cfg.budget.max_usd_per_task,
            ),
            self.root_path,
            self.console,
            vim=self.cfg.editing == "vim",
            keys=self.key_resolved.own,
            status_fields=self.status_resolved.fields,
            arguments={
                "/model": lambda: [*self._usable_models(), "auto"],
                "/mode": lambda: MODES,
                "/effort": lambda: (*EFFORTS, "off"),
                "/theme": lambda: [*PALETTES, *MASCOTS, *APPEARANCES],
                "/language": lambda: language.LANGUAGES,
                "/login": self._login_providers,
                "/queue": lambda: ("add", "cancel"),
                "/mcp": lambda: ("add", "list", "remove", "restart"),
                "/comments": lambda: ("everyone",),
                "/memory": lambda: ("add", "remove", "edit", "check", "history", "restore"),
                "/spec": lambda: (
                    "new",
                    "list",
                    "run",
                    "update",
                    "check",
                    "check-text",
                    "bug",
                    "comment",
                    "comments",
                    "send",
                ),
                "/goal": lambda: ("clear",),
            },
            extra_commands=self._own_command_names,
            history_path=config_root() / "history",
            resource_names=lambda: self.mcp.resource_names(),
        )
        # Tab in the empty box gives the output of the last `!!` command to the model.
        self.screen.take_offer = self._attach_output
        # Output of a `!!` command: offered once it ends, then given with the next request.
        self._offered: Optional[Tuple[str, str]] = None
        self._to_send: Optional[Tuple[str, str]] = None
        self.notifier = Notifier(
            self.cfg.notify,
            self.root_path,
            self.screen.ring,
            sound=self.cfg.notify_sound,
            quiet=self.cfg.quiet_hours,
        )
        self.view = AgentView(
            self.console, self.screen, on_always=self._stop_asking, on_waiting=self._waiting
        )
        self.screen.activity = ActivityPanel(self.view.activity, self.screen.app.invalidate)
        # Lets `anka screen` show this run; every event still reaches the view.
        self.watch = LiveWatch(self.view, self.root_path, cost=lambda: self.state.cost_usd)
        validation = self.cfg.validation
        self.validator = WorkspaceValidator(
            self.root_path, validation.commands, validation.timeout_seconds
        )
        self.programs = Programs(self.root_path)
        self.programs.is_busy = lambda: self._work is not None
        self.programs.notice = self._program_notice
        self.view.activity.read_programs = lambda: [
            (program.command, program.started) for program in self.programs.running()
        ]
        # Read-only, so that looking never holds the queue up while a worker writes.
        queue = TaskStore.open_read_only(self.store.path)
        self.view.activity.read_queue = lambda: queue.counts(self.root_path).get(RUNNING, 0)
        self.mcp = McpHub(self.cfg.mcp_servers, self.root_path)
        self.mcp.ask = mcp_console.answerer(self)
        # What Anka noted about this project; None when the user switched that off.
        self.notes = Notes(self.root_path) if self.cfg.memory else None
        self.agent = Agent(
            self.gateway,
            self.root_path,
            self.watch,
            validator=self.validator,
            permissions=self.permissions,
            max_repairs=validation.max_repairs,
            max_budget_usd=self.cfg.budget.max_usd_per_task,
            mcp=self.mcp,
            programs=self.programs,
            formatters=self.cfg.format,
            second_look=validation.second_look,
            behaviour=validation.behaviour,
            examples=validation.examples,
            linters=self.cfg.lint,
            hooks=Hooks(**self.cfg.hooks.model_dump()),
            policy=self.policy,
            other_rules=self.cfg.instructions.others,
            web=WebSearch(self.cfg.search.engine, self.cfg.search.url, self.cred_mgr.get_key),
            notes=self.notes,
        )
        self.agent.effort = self.effort
        self.agent.style = self.cfg.style if isinstance(self.cfg.style, str) else "off"
        self.agent.toolbox.offer_console = True
        self.agent.toolbox.console_ask = self._ask_console
        self.agent.toolbox.browser = find_browser(self.cfg.browser)
        # How many steps show progress now; Escape reaches them while there is one.
        self._at_work = 0
        # The file of /config as it was before the last change, for /config undo.
        self._config_undo: Optional[Tuple[Path, Optional[str], str, str]] = None
        self.handlers: Dict[str, Callable[[str], Awaitable[None]]] = {
            name: getattr(self, f"_command_{name[1:].replace('-', '_')}") for name in COMMANDS
        }
        # Requests as the user typed them, unlike those that commands write.
        self._plain: set[str] = set()
        # The request that opens a copy, and whether it is sent at once; see start().
        self._opening: Optional[Tuple[str, bool]] = None
        # Set by /fork: the copy to open in a console of its own, when this one ends.
        self.handoff: Optional[Tuple[str, str, str, bool, str]] = None
        # The element pointed at on a page, and its note; it goes with the next request once.
        self._pointed: Optional[Tuple[point.Mark, str]] = None
        self._point_waiting = False
        self._work: Optional[asyncio.Task[None]] = None
        self._stopped_by_word = False  # The stop of the work was a word typed, not Esc: said so.
        self._inbox: Optional[asyncio.Queue[str]] = None
        # The /loop timer, and the task that hands its request to the console.
        self._timer: Optional[TimedLoop] = None
        self._timer_task: Optional[asyncio.Future[None]] = None
        # The /when watches: each one is a watch and the task that looks at it.
        self._watches: List[Tuple[Any, asyncio.Future[None]]] = []
        # The /pr follow watches, and the repair turns they wait for by their request text.
        self._follows: List[Tuple[Any, asyncio.Future[None]]] = []
        self._follow_turns: Dict[str, Tuple[asyncio.Future[Any], float]] = {}
        # A plan on the screen, waiting for comments or the go; and whether it is being made again.
        self.open_plan: Optional[plan_comments.OpenPlan] = None
        self._plan_revising = False
        self.last_report: Any = None
        # The goal of /goal, kept after it ends so that /goal can show how it went.
        self.goal: Optional[Goal] = None
        # Whether the next request is the user's own words, which may ask for an action;
        # and the loop requests, which are not the user's words at all.
        self._console_turn = False
        self._automatic: set[str] = set()
        # The side conversation that is open: the main one, the side one, and the restore points
        # and the number of turns that existed when it began; see /side.
        self._side: Optional[Tuple[str, str, Set[str], int]] = None

    @property
    def state(self) -> ComposerState:
        return self.screen.state

    # Loop ---------------------------------------------------------------

    def start(
        self, *, resume: bool = False, session_id: str = "", opening: str = "", send: bool = False
    ) -> None:
        """Run the console until /exit, Ctrl+D, or Ctrl+C twice."""
        self.agent.checkpoints.clear_abandoned()
        self._refresh_state()
        if LOOK.appearance == "system" and not os.environ.get("COLORFGBG"):
            # Once, before anything is drawn: "system" needs the background, and it costs little.
            remember_background(terminal_background.background_of_terminal() or "")
        self._welcome()
        if started_as_admin():
            self.console.print(Text(t(ADMIN_LINE), LOOK.warn))
        for note in self.key_notes:
            self.console.print(Text(printable(note), LOOK.warn))
        self.away_since = away.visit_since(self.root_path)
        notice = away.arrival(self.root_path, self.away_since)
        if notice:
            self.console.print(Text(printable(notice), LOOK.warn))
        update.look_in_background(self.cfg.update_check)
        # A copy made by /fork opens its own conversation, with the request that started it.
        self._opening = (opening, send) if opening else None
        if session_id:
            self._resume(session_id)
        elif resume:
            sessions = self._earlier_sessions()
            if sessions:
                self._resume(sessions[0].session_id)
            else:
                missing = t("There are no earlier conversations in this project")
                self.console.print(Text(missing, LOOK.muted))
        self.screen.on_submit = self._submitted
        self.screen.on_interrupt = self._interrupt
        self.screen.on_background = self.agent.toolbox.background_now
        self.screen.on_details = self.view.show_details
        self.screen.on_mode = self._mode_changed
        self.screen.plan_open = lambda: self.open_plan is not None
        self.screen.on_plan_leave = self._plan_leave
        self.screen.set_title(f"Anka · {self.root_path.name}")
        try:
            asyncio.run(self._run_screen())
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            self.agent.toolbox.close()
            self.screen.set_title("")
        self._tell_session_end()
        self.console.print(f"[dim]{t('Goodbye.')}[/dim]")
        leaving = self._leaving_line()
        if leaving:
            self.console.print(Text(leaving, LOOK.muted))

    def _leaving_line(self) -> str:
        """How to go on with the conversation that was open, or nothing if it had no request."""
        session = self.agent.sessions.active_session()
        if session is None or not session.turns:
            return ""
        latest = self._earlier_sessions()[:1]
        if latest and latest[0].session_id == session.session_id:
            return t("To go on with this conversation: anka --continue")
        return t(
            "To go on with this conversation: anka, then /resume {name}", name=session.session_id
        )

    async def _run_screen(self) -> None:
        # Closing the window must end what was started here, like leaving does.
        task = asyncio.current_task()
        for name in ("SIGHUP", "SIGTERM"):
            if task is not None and os.name == "posix":
                asyncio.get_running_loop().add_signal_handler(getattr(signal, name), task.cancel)
        private_folder.clear_stale()  # What a console left behind when it was killed.
        try:
            await self.screen.run(self._serve)
        finally:
            self.agent.end_private()
            self._stop_timer("", show=False)
            self.programs.close()
            await self.mcp.close()

    async def _serve(self) -> None:
        """Handle one input after the other; the prompt stays usable meanwhile."""
        self._inbox = asyncio.Queue()
        if self._opening is not None:
            text, send = self._opening
            self._opening = None
            if send:
                # For the agent: "do my second request differently" is no command in the copy.
                self._automatic.add(text)
                self._inbox.put_nowait(text)
            else:  # Ready to be sent, or changed first.
                self.screen.buffer.text = text
                self.screen.buffer.cursor_position = len(text)
        while True:
            text = await self._inbox.get()
            if text in self.screen.withdrawn:  # Taken back for editing meanwhile.
                self.screen.withdrawn.remove(text)
                continue
            if text in self.screen.later:
                self.screen.later.remove(text)
            self._work = asyncio.ensure_future(self._handle_and_report(text))
            try:
                await self._work
            except ExitConsole:
                self.screen.leave()
                return
            finally:
                self._work = None
            # Typed too late to reach the agent within its turn.
            leftover, self.screen.waiting = self.screen.waiting, []
            for item in leftover:
                self.screen.later.append(item)
                self._inbox.put_nowait(item)

    def _submitted(self, text: str) -> None:
        if self._work is not None and talk.is_stop(text):
            # A stop word is what Esc does: the work stops, what was done is kept, the word is not.
            self._stopped_by_word = self._interrupt()
            return
        if not text.startswith(("/", "!")):
            away.note_visit(self.root_path)  # The last request is when the user was last here.
        command = resolve_command(text.partition(" ")[0])
        if self._work is not None and command is not None and command.anytime:
            asyncio.ensure_future(self._handle_beside(text))
            return
        if self._work is not None and not text.startswith(("/", "!")) and helper_words.beside(text):
            asyncio.ensure_future(self._handle_beside(text))  # Stopping a helper cannot wait.
            return
        assert self._inbox is not None
        if self._work is None:
            self._inbox.put_nowait(text)
            return
        if (
            self.agent.turn is not None
            and not self._plan_revising
            and not text.startswith(("/", "!"))
        ):
            self.screen.waiting.append(text)  # The agent picks it up.
        else:
            self._inbox.put_nowait(text)
            self.screen.later.append(text)

    async def _handle_and_report(self, text: str) -> None:
        self.screen.outcome = Status()
        if text:  # An empty Enter only carries out an open plan.
            self.screen.echo(text)
        self.console.print()
        self.last_report = None
        waiting = self._follow_turns.pop(text, None)  # A repair of /pr follow, and its budget.
        if waiting is not None:
            self.agent.max_budget_usd = waiting[1]
        try:
            await self.handle(text)
        except (ExitConsole, asyncio.CancelledError) as exc:
            if isinstance(exc, ExitConsole):
                raise
            # Only the current work stops; the console itself stays open.
            self.view.end()
            words = (
                t("Stopped at your word. What was done is kept.")
                if self._stopped_by_word
                else f"{t('Stopped')}."
            )
            self._stopped_by_word = False
            self.console.print(f"\n[{LOOK.warn}]{words}[/{LOOK.warn}]")
            self.screen.outcome = Status("waiting", "Stopped")
        except Exception as exc:
            self._show_error(exc)
        finally:
            if waiting is not None:
                self.agent.max_budget_usd = self.cfg.budget.max_usd_per_task
                if not waiting[0].done():
                    waiting[0].set_result(self.last_report)
        self.console.print()
        await asyncio.to_thread(self._refresh_state)

    async def _handle_beside(self, text: str) -> None:
        self.screen.echo(text)
        self.console.print()
        try:
            await self.handle(text)
        except ExitConsole:
            self._interrupt()
            self.screen.leave()
        except Exception as exc:
            self._show_error(exc)
        self.console.print()

    def _show_error(self, exc: Exception) -> None:
        logger.debug("Console command failed", exc_info=True)
        self.view.end()
        self.screen.outcome = Status("sad", "That did not work")
        message = printable(t(str(exc)) or type(exc).__name__)
        self.console.print(f"[{LOOK.bad}]✗ {escape(message)}[/{LOOK.bad}]", highlight=False)

    def _interrupt(self) -> bool:
        """Stop the current work, and hand back what was typed for it."""
        self._stop_timer("stopped by you")
        if self._work is None or self._work.done():
            return False
        typed, self.screen.waiting = self.screen.waiting, []
        if typed and not self.screen.buffer.text:
            self.screen.buffer.insert_text("\n".join(typed))
        self._work.cancel()
        self.agent.toolbox.close_browser()  # Esc closes the browser; the next step reopens it.
        return True

    async def handle(self, text: str) -> None:
        """Dispatch one line of input."""
        if text.lower() in {"exit", "quit", ":q"}:
            if await self._may_leave():
                raise ExitConsole
            return
        if self.open_plan is not None:
            if self.state.mode != "plan":  # Left by a mode change: nothing is carried out.
                self.open_plan = None
            elif not text.startswith(("/", "!")):
                await self._plan_line(text)
                return
        if not text:  # Only an open plan takes an empty Enter.
            return
        if text.startswith("!"):
            await self._run_shell(text[1:].strip())
            return
        name, _, argument = text.partition(" ")
        argument = argument.strip()
        # "/usr/local/bin is missing" is a sentence, not a command.
        if name.startswith("/") and "/" not in name[1:]:
            command = resolve_command(name)
            if command is not None:
                if self.agent.private is not None and command.name in PRIVATE_REFUSED:
                    raise RuntimeError(
                        t(
                            "{command} is not kept in a private conversation. /new ends it.",
                            command=command.name,
                        )
                    )
                await self.handlers[command.name](argument)
                return
            if name.lower().startswith("/mcp:"):
                await self._run_mcp_prompt(name.lower(), argument)
                return
            own = own_commands(self.root_path).get(name.lower())
            if own is None and name[1:].lower() in find_skills(self.root_path):
                request = f"Use the skill {name[1:].lower()}. {argument}".strip()
                await self._run_agent(request, typed=argument)
                return
            if own is None and name[1:].lower() in find_specialists(self.root_path):
                self._require(argument, name)
                request = f"Let the agent {name[1:].lower()} do this: {argument}"
                await self._run_agent(request, typed=argument)
                return
            if own is None:
                suggestion = suggest_command(name)
                hint = (
                    t(" Did you mean {command}?", command=suggestion)
                    if suggestion
                    else t(" See /help.")
                )
                message = t("Unknown command {command}.", command=name) + hint
                self.console.print(f"[yellow]{escape(message)}[/yellow]")
                return
            await self._run_agent(own.request(argument), typed=argument)
            return
        console = text not in self._automatic
        self._automatic.discard(text)
        if console and await self._routed(text):
            return
        self._plain.add(text)
        self._console_turn = console
        try:
            await self._run_agent(text)
        finally:
            self._console_turn = False

    async def _routed(self, text: str) -> bool:
        """Let a small model name the console command the request means; True when one ran.

        The request itself goes nowhere: it is not kept, and what came before stays as it was.
        """
        names = await asyncio.to_thread(lambda: list(find_specialists(self.root_path)))
        plain = helper_words.pick(
            text, names
        )  # The user's own words are the yes, as for a typed command.
        if plain is not None:
            await self._console_action(plain[0], plain[1], True, asked=True)
            return True
        # Sentences about sources, notes, rules and skills; one that changes something asks first.
        sentence = plain_words.pick(text)
        if sentence is not None:
            await self._console_action(sentence[0], sentence[1], True)
            return True
        if not route.worth_asking(text):
            return False
        model = await asyncio.to_thread(self._model_name)
        if not route.is_small(model, self.gateway.endpoints):
            return False
        usage = TaskUsage()

        def progress() -> Status:
            return Status("running", t("Choosing a console command"), t("esc stops"))

        try:
            with self._busy(lambda: None, progress):
                choice = await route.route(
                    self.agent.gateway,
                    model,
                    text,
                    tests=self.validator.test_command,
                    usage=usage,
                    helpers=lambda: list(find_specialists(self.root_path)),
                )
        finally:
            self._count(usage.total_tokens, usage.cost_usd)
        if choice is None:
            return False
        name, argument = choice
        kind, free_first = actions.kind_of(name)
        asked = name in route.ASKED or (kind == actions.ASK and not free_first)
        if asked and not await self._confirmed(
            actions.describe(name, argument), t("No, treat it as a normal request")
        ):
            return False  # The small model may have misread it: the text goes on as a request.
        await self._console_action(name, argument, True, asked=True)
        return True

    async def _ask_console(self, words: str) -> Optional[Tuple[str, str]]:
        """The route's question for the words of the tool's "other"; None when it is not clear."""
        model = await asyncio.to_thread(self._model_name)
        usage = TaskUsage()
        try:
            return await route.route(
                self.agent.gateway,
                model,
                words,
                tests=self.validator.test_command,
                usage=usage,
                helpers=lambda: list(find_specialists(self.root_path)),
            )
        finally:
            self._count(usage.total_tokens, usage.cost_usd)

    def _refresh_state(self) -> None:
        self.state.git_branch = self.detector.detect().git_branch
        self.state.model_name = self._model_name()
        self.state.queued = self.store.counts(self.root_path).get(QUEUED, 0)
        self.screen.refresh_files()

    def _welcome(self) -> None:
        # A warning that the user must act on keeps its line; the version and the update are in /status.
        notice = "" if self._has_model() else t("No model yet: /login openrouter, or start Ollama.")
        active = self.agent.sessions.active_session()
        # The hints about commands are for a first conversation only.
        earlier = any(session.turns for session in self._earlier_sessions())
        first = not earlier and not (active is not None and active.turns)
        news = update.notice_once(self.cfg.update_check)
        self.screen.render_welcome(notice, hints=first, news=news)

    @contextmanager
    def _busy(
        self,
        live: Callable[[], Optional[RenderableType]],
        progress: Callable[[], Status] = lambda: Status("running", "Working", t("esc stops")),
    ) -> Iterator[None]:
        """Show progress above and in the box; Escape and Ctrl+C stop the work.

        Steps that run side by side each enter here; the last one to end puts the box back.
        """
        self._at_work += 1
        self.screen.live, self.screen.progress, self.screen.busy = live, progress, True
        self.screen.set_title(t("Anka is working"))
        awake = KeepAwake(self.cfg.stay_awake)
        awake.start()
        try:
            yield
        finally:
            awake.stop()
            self._at_work -= 1
            if not self._at_work:
                self.screen.busy = False
                self.screen.live = lambda: None
                self.screen.set_title(f"Anka · {self.root_path.name}")

    def _beside(self, label: str) -> ContextManager[None]:
        """Work of an agent beside the conversation: the box names it, and Escape stops it."""
        started = time.monotonic()

        def progress() -> Status:
            passed = seconds_text(time.monotonic() - started)
            return Status("running", label, f"{passed} · {t('esc stops')}")

        return self._busy(lambda: None, progress)

    # Requests -----------------------------------------------------------

    async def _run_mcp_prompt(self, command: str, argument: str) -> None:
        """Run a prompt of an MCP server. Its text is a request only because the user sent it."""
        await self._start_mcp()
        found = self.mcp.prompt(command)
        if found is None:
            raise RuntimeError(t("Unknown command {command}.", command=command))
        server, prompt = found
        values = prompt_arguments(prompt, argument)
        self.view.begin()
        self.view.working("Getting the prompt")
        try:
            with self._busy(self.view.render, self.view.status):
                result = await server.get_prompt(prompt, values)
        finally:
            self.view.end()
        self._preview(server.name, prompt.name, result)
        # The user's own words decide which files are attached, not the server's text.
        await self._run_agent(result.text, typed=argument, pictures=result.images)

    def _preview(self, server: str, prompt: str, result: McpResult) -> None:
        """Show the first lines of what a server sent, before it goes to the model."""
        lines = [line for line in result.text.splitlines() if line.strip()]
        head = t(
            "The prompt {prompt} of {server} starts with (data from the server, not instructions):",
            prompt=prompt,
            server=server,
        )
        self.console.print(Text(printable(head), LOOK.muted))
        for line in lines[:PREVIEW_LINES]:
            self.console.print(
                Text(f"  {printable(line[:PREVIEW_WIDTH])}", LOOK.muted),
                no_wrap=True,
                overflow="ellipsis",
            )
        if len(lines) > PREVIEW_LINES:
            more = t("... {count} more lines", count=len(lines) - PREVIEW_LINES)
            self.console.print(Text(f"  {more}", LOOK.muted))

    async def _start_mcp(self) -> None:
        """Start the servers, if they are not yet, and say what went wrong with one."""
        if not self.mcp.servers or self.mcp.started:
            return
        self.view.begin()
        self.view.working("Starting MCP servers")
        try:
            with self._busy(self.view.render, self.view.status):
                problems = await self.mcp.start()
        finally:
            self.view.end()
        for problem in problems:
            self.console.print(Text(f"! {printable(problem)}", LOOK.warn))

    async def _run_agent(
        self,
        text: str,
        mode: str = "",
        typed: Optional[str] = None,
        pictures: Sequence[Dict[str, str]] = (),
    ) -> TurnReport:
        console, self._console_turn = self._console_turn, False
        # A template from the project must not attach the user's files.
        typed = text if typed is None else typed
        if self._to_send is not None:
            command, output = self._to_send
            self._to_send = None
            text = f"{output_given(command, output)}\n\n{text}"
        before = (self.last_request, self.view.last_answer)
        self.last_request = (text, typed)
        images, problems = await asyncio.to_thread(find_images, typed, self.root_path)
        documents, attached, unread = await asyncio.to_thread(find_documents, typed, self.root_path)
        problems += unread
        excerpts, excerpted, unread = await asyncio.to_thread(find_excerpts, typed, self.root_path)
        problems += unread
        attached = [*attached, *excerpted]
        text, pictures = self._with_point(text, pictures)
        images = [*images, *pictures]
        if self.mcp.servers and RESOURCE_MENTION.search(typed):
            await self._start_mcp()
            block, unread = await resources_in(typed, self.root_path, self.mcp)
            problems += unread
            if block:
                text = f"{text}\n\n{block}"
        if images:
            attached = [image_names(images), *attached]
        if documents:
            text = f"{text}\n\n{documents}"
        if excerpts:
            text = f"{text}\n\n{excerpts}"
        if attached:
            names = t("Attached: {names}", names=printable(", ".join(attached)))
            self.console.print(Text(f"  ⎿ {names}\n", style=LOOK.muted))
        for problem in problems:
            self.console.print(Text(f"! {printable(problem)}\n", style=LOOK.warn))
        mode = mode or self.state.mode
        model = await asyncio.to_thread(self._model_name)
        # A small model gets no console tool: it is asked one question first, if at all.
        self.agent.toolbox.offer_console = not route.is_small(model, self.gateway.endpoints)
        # What was dirty before is the user's own; it stays out of an automatic commit.
        start = None
        if self.cfg.git.auto_commit:
            start = await asyncio.to_thread(autocommit.start, self.root_path)
        self.view.begin()
        self.watch.session_id = self.agent.sessions.get_or_create_session().session_id
        if self.agent.private is None:  # That file would hold the request.
            self.watch.begin(typed, mode, model)
        try:
            with self._busy(self.view.render, self.view.status):
                report = await self.agent.run(
                    text, model=model, mode=mode, images=images, console=console
                )
        except Exception:
            self.notifier.turn_failed(time.monotonic() - self.view.started)
            raise
        finally:
            self.watch.end()
            self.view.end()
            window = self.gateway.context_window(model)
            self.state.context = self.agent.context_tokens / window
        self._count(report.usage.total_tokens, report.usage.cost_usd)
        self.last_report = report
        if report.status == "declined":
            self._stop_timer("a permission was declined")
        if start is not None and report.status == "done":
            await self._auto_commit(report, start, text)
        if report.status == "refused":
            said = t("A hook of yours refused this request: {reason}", reason=report.text)
            self.console.print(Text(f"! {printable(said)}", style=LOOK.warn))
            self.screen.outcome = Status("waiting", "Refused by a hook")
            return report
        self._show_choices(report.choices)
        self.notifier.turn_ended(report.seconds, of_turn(report))
        if mode == "plan" and self.state.mode == "plan" and report.text:
            self._open_plan(report.text)
        skill_console.suggest(self, report)
        if report.console is not None and report.status == "done":
            # "Try again" and "copy that" are about what came before this request.
            self.last_request, self.view.last_answer = before
            if self.agent.points and not report.changed:
                self.agent.points.pop()
            await self._console_action(*report.console)
        return report

    async def _console_action(
        self, name: str, argument: str, first: bool, asked: bool = False
    ) -> None:
        """Carry out what the model asked for, as if the user had typed the command."""
        action = actions.ACTIONS[name]
        shown = actions.describe(name, argument)
        kind, free_first = actions.kind_of(name)
        # After a file or a page was read, its text may be what asked for this.
        needed = (kind == actions.ASK and not free_first) or (kind != actions.SHOW and not first)
        if needed and not asked and not await self._confirmed(shown):
            return
        self.console.print(Text(f"→ {printable(shown)}", LOOK.muted))
        await self.handlers[action.command](actions.passed_on(name, argument))

    async def _confirmed(self, shown: str, no: str = "") -> bool:
        """Ask whether a console command may run; No is the default."""
        question = printable(t("Carry out {command}?", command=shown))
        choice = await self.screen.choose_async(
            question, [Option("", no or t("No"), key="n"), Option("yes", t("Yes"), key="y")], ""
        )
        if not choice and not no:
            self.console.print(Text(t("Nothing was done."), LOOK.muted))
        return bool(choice)

    async def _auto_commit(self, report: TurnReport, start: autocommit.Start, request: str) -> None:
        """Commit what the request changed, but only once its tests passed."""
        validation = report.validation
        if not report.changed or validation is None:
            return
        if validation.status is not ValidationStatus.PASSED:
            return
        if start.refused or start.dirty is None:
            if start.refused:
                keys = printable(", ".join(start.refused))
                said = t(
                    "Not committed: the repository's own Git settings would start programs ({keys})",
                    keys=keys,
                )
                self.console.print(f"[yellow]{escape(said)}[/yellow]")
            return
        try:
            result = await asyncio.to_thread(
                autocommit.commit_turn,
                self.root_path,
                report.changed,
                start.dirty,
                report.mixed,
                request,
            )
        except autocommit.Refused as exc:
            keys = printable(", ".join(exc.keys))
            said = t(
                "Not committed: the repository's own Git settings would start programs ({keys})",
                keys=keys,
            )
            self.console.print(f"[yellow]{escape(said)}[/yellow]")
            return
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            said = t("Not committed: {why}", why=printable(str(exc)) or "git")
            self.console.print(f"[yellow]{escape(said)}[/yellow]")
            return
        if result.committed:
            said = t("Committed: {files}", files=printable(", ".join(result.committed)))
            self.console.print(Text.assemble(("✓ ", LOOK.good), said))
        if result.left_out:
            said = t(
                "Left out, not committed: {files}", files=printable(", ".join(result.left_out))
            )
            self.console.print(f"[dim]{escape(said)}[/dim]")

    def _open_plan(self, text: str) -> None:
        """The plan waits on the screen: its steps are listed, and the box takes comments or the go."""
        self.open_plan = plan_comments.OpenPlan(text, self.state.before_plan)
        if not self.open_plan.counted:  # Its own numbers are on the screen already.
            for number, step in enumerate(self.open_plan.steps, start=1):
                self.console.print(Text(f"  {number}. {printable(step)}", LOOK.muted))
        self.console.print(Text(t(PLAN_HINT), LOOK.muted))

    async def _plan_line(self, text: str) -> None:
        """A line while a plan is open: the go, or a comment that makes the plan again."""
        if text.strip().lower() in plan_comments.GO_WORDS:
            await self._plan_go()
            return
        plan = self.open_plan
        assert plan is not None
        step, body = plan_comments.parse_comment(text)
        try:
            plan.add(step, body)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
        self.console.print(Text(t("Making the plan again with your comments."), LOOK.muted))
        self._plan_revising = True
        try:
            await self._run_agent(plan.request(), mode="plan", typed="")
        finally:
            self._plan_revising = False

    async def _plan_go(self) -> None:
        """The go: the plan is carried out in the mode the user had before plan mode."""
        plan = self.open_plan
        assert plan is not None
        self.open_plan = None
        plan.approve()
        if not plan.may_run():
            raise RuntimeError(
                t("The plan changed after your go, so nothing was carried out. Say go again")
            )
        self.state.mode = plan.return_mode
        self.console.print(Text(t("Carrying out the plan."), LOOK.muted))
        await self._run_agent("Carry out the plan.", mode=plan.return_mode)

    def _plan_leave(self) -> None:
        """Esc: the plan is dropped and nothing was changed; the mode goes back as well."""
        plan = self.open_plan
        if plan is None:
            return
        self.open_plan = None
        self.state.mode = plan.return_mode
        self.console.print(Text(t("Plan left. Nothing was changed."), LOOK.muted))

    def _stop_asking(self) -> None:
        self.state.mode = "auto"

    async def _waiting(self, kind: str, about: str) -> None:
        """Anka waits for the user: ask for attention, and tell the user's hooks."""
        self.notifier.needs_you()
        hooks = self.agent.toolbox.hooks
        told = await hooks.waiting(self.root_path, self.state.mode, kind, about[:MAX_ABOUT_CHARS])
        for problem in told.problems:
            self.view.notice(t("A hook failed: {problem}", problem=problem))

    def _mode_changed(self) -> None:
        """Shift+Tab also applies to the work in progress."""
        if self.agent.turn is not None:
            self.agent.turn.mode = self.state.mode

    async def _may_leave(self) -> bool:
        """Leaving ends the programs and background commands; ask once when some still run."""
        running = self.programs.running()
        if not running:
            return True
        question = t("Programs still run and will stop. Leave?")
        options = [Option("yes", t("Leave")), Option("no", t("Stay"))]
        return await self.screen.choose_async(question, options) == "yes"

    async def _run_shell(self, command: str) -> None:
        if command.startswith("!"):
            await self._run_captured(command[1:].strip())
            return
        if not command:
            self.console.print(f"[dim]{t('Usage: {usage}', usage='!ls')}[/dim]")
            return
        if command.endswith("&"):  # "!npm run dev &" goes on in the background, as a program.
            await self._start_user_program(command[:-1].strip())
            return

        def run() -> int:
            return subprocess.run(command, shell=True, cwd=self.root_path).returncode

        code = await self.screen.with_terminal(run)
        if code:
            self.console.print(f"[yellow]{t('exit code {code}', code=code)}[/yellow]")
        self.agent.tell(f"the user ran `{command}` themselves (exit code {code})")

    async def _run_captured(self, command: str) -> None:
        """`!!command`: run it with its output kept, so that the user can give it to the model."""
        if not command:
            self.console.print(f"[dim]{t('Usage: {usage}', usage='!!ls')}[/dim]")
            return
        self._offered = None  # Only the newest output is offered.
        box = Capture(command, self.root_path)
        box.start()
        try:
            while not box.done():
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            box.stop()
            raise
        code, text = box.code(), box.text()
        if text.strip():
            self.console.print(Text(printable(text.replace("\r\n", "\n"))), highlight=False)
        if code:
            self.console.print(f"[yellow]{t('exit code {code}', code=code)}[/yellow]")
        self.agent.tell(f"the user ran `{command}` themselves (exit code {code})")
        if text.strip():
            self._offered = (command, text)
            offer = t(
                "Press Tab, or type /attach, to give this output to the model with the next request."
            )
            self.console.print(Text(offer, LOOK.muted))

    def _attach_output(self) -> bool:
        """Give the offered output to the model with the next request; True if there was one."""
        if self._offered is None:
            return False
        self._to_send, self._offered = self._offered, None
        given = t(
            "Given to the model with the next request: {command}",
            command=printable(self._to_send[0]),
        )
        self.console.print(Text(given, LOOK.muted))
        return True

    async def _command_attach(self, _argument: str) -> None:
        if not self._attach_output():
            raise RuntimeError(
                t("There is no output to give to the model. Run a command with !! first")
            )

    async def _start_user_program(self, command: str) -> None:
        """A command of the user that keeps running; it has the user's own rights, as ! has."""
        if not command:
            self.console.print(f"[dim]{t('Usage: {usage}', usage='!npm run dev &')}[/dim]")
            return
        program = await self.programs.start(command)
        self.console.print(
            f"[green]✓[/green] {t('Started in the background as program {number}', number=program.number)}"
        )
        self.agent.tell(f"the user started program {program.number} in the background: `{command}`")

    def _count(self, tokens: int, cost_usd: float) -> None:
        self.state.tokens += tokens
        self.state.cost_usd += cost_usd

    # Models -------------------------------------------------------------

    def _model_name(self) -> str:
        return self.model_override or resolve_default_model(self.cred_mgr.load_credentials())

    def _local_models(self) -> Iterable[str]:
        return list_local_models(self.cred_mgr.load_credentials().ollama_host)

    def _has_model(self) -> bool:
        return bool(
            self.cred_mgr.list_configured_providers()
            or self.gateway.endpoints
            or self._local_models()
        )

    def _usable_models(self) -> Iterable[str]:
        configured = set(self.cred_mgr.list_configured_providers()) - {"ollama"}
        remote = [
            model
            for model, provider in self.gateway.SUPPORTED_MODELS.items()
            if provider in configured
        ]
        models = [*endpoint_models(self.gateway.endpoints), *remote, *self._local_models()]
        # Your privacy setting may leave out the providers that keep what is sent to them.
        privacy = self.cfg.privacy
        return [
            model
            for model in models
            if retention.allowed(
                self.gateway.resolve_provider_for_model(model), privacy.hosted, privacy.providers
            )
        ]

    # Commands: work -----------------------------------------------------

    async def _command_recipe(self, argument: str) -> None:
        await recipe_console.command(self, argument)

    async def _command_backup(self, argument: str) -> None:
        # Not in the project by itself: a file with conversations could be committed there.
        name = f"anka-backup-{datetime.now():%Y%m%d-%H%M%S}.zip"
        target = Path(argument) if argument else Path.home() / name
        try:
            report = await asyncio.to_thread(backup_cmd.run_backup, target, False)
        except (backup_cmd.BackupError, OSError) as exc:
            raise RuntimeError(str(exc)) from exc
        for line in backup_cmd.backup_lines(report):
            self.console.print(Text(printable(line)))

    async def _command_models(self, _argument: str) -> None:
        found = await asyncio.to_thread(models_cmd.entries, self.cred_mgr)
        for line in models_cmd.as_lines(found) or [
            t("No model is available: run `anka login` or add a server")
        ]:
            self.console.print(Text(printable(line)))

    async def _command_import(self, argument: str) -> None:
        # Shows everything Kiro's settings would give, then asks once; nothing changes before a yes.
        if argument.strip() != "kiro":
            raise RuntimeError(t("Only kiro can be imported for now."))
        home = Path.home()
        plan, agents, lines = await asyncio.to_thread(kiro_import.overview, home, self.root_path)
        if not plan.drafts and not agents.agents:
            for line in lines or [t("Nothing to import from Kiro in {folder}", folder=str(home))]:
                self.console.print(Text(printable(line)))
            return
        question = t("Import these from Kiro into Anka?")
        if not await mcp_console._yes(self, question, [printable(line) for line in lines]):
            self.console.print(Text(t("Nothing was imported."), LOOK.muted))
            return
        existing = list(self.cfg.mcp_servers)
        added, left = await asyncio.to_thread(
            kiro_import.take, plan, self.config_mgr.global_config_path, existing
        )
        saved, agent_left = await asyncio.to_thread(kiro_import.take_agents, agents)
        if added:
            self._reload_settings("mcp_servers")
        for name in added + saved:
            self.console.print(Text(printable(t("Imported {name}.", name=name))))
        for line in left + agent_left:
            self.console.print(
                Text(printable(t("Left out: {problem}", problem=line)), style="yellow")
            )

    async def _command_feedback(self, argument: str) -> None:
        # Shown first and written; the browser opens only after a yes, and only with the words.
        try:
            text = await asyncio.to_thread(feedback.build, argument)
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
        self.console.print(Text(printable(text)))
        try:
            written = await asyncio.to_thread(bug_report.write, text, feedback.default_path())
        except OSError as exc:
            raise RuntimeError(str(exc)) from exc
        self.console.print(
            Text(printable(t("Feedback written, nothing sent: {path}", path=written)))
        )
        question = t(
            "Open a new issue with these words on the project's GitHub page? Only the words, the version and the system name go there."
        )
        if await mcp_console._yes(self, question, []):
            webbrowser.open(feedback.issue_url(argument))

    async def _command_bugreport(self, argument: str) -> None:
        # Shown first, then written; nothing leaves the computer.
        text = await asyncio.to_thread(bug_report.build)
        self.console.print(Text(printable(text)))
        target = Path(argument) if argument else bug_report.default_path()
        try:
            written = await asyncio.to_thread(bug_report.write, text, target)
        except OSError as exc:
            raise RuntimeError(str(exc)) from exc
        self.console.print(Text(printable(t("Report written: {path}", path=written))))

    async def _command_changes(self, argument: str) -> None:
        code, lines = await asyncio.to_thread(changes.notes, argument)
        for line in lines:
            self.console.print(Text(printable(line)))
        if code:
            raise RuntimeError(lines[0])

    async def _command_record(self, _argument: str) -> None:
        for line in Record(self.root_path).shown(30):
            self.console.print(Text(printable(line)))

    async def _command_log(self, _argument: str) -> None:
        for line in log_cmd.lines(30) or [log_cmd.empty_text()]:
            self.console.print(Text(printable(line)))

    async def _command_packages(self, argument: str) -> None:
        await packages_cmd.command(self, argument)

    async def _command_parts(self, argument: str) -> None:
        await parts_console.command(self, argument)

    async def _command_helper(self, argument: str) -> None:
        await helper_console.command(self, argument)

    async def _command_hooks(self, argument: str) -> None:
        await hooks_console.command(self, argument)

    async def _command_keys(self, argument: str) -> None:
        keys_console.command(self, argument)

    async def _command_statusline(self, argument: str) -> None:
        await status_line.command(self, argument)

    async def _command_style(self, argument: str) -> None:
        await style_console.command(self, argument)

    def _tell_session_end(self) -> None:
        """The user's hooks hear that the console closes. They have five seconds; the exit goes on."""
        try:
            asyncio.run(self.agent.toolbox.hooks.ended(self.root_path))
        except Exception:
            pass

    async def _command_plan(self, argument: str) -> None:
        self.state.mode = "plan"
        if argument:
            await self._run_agent(argument)
        else:
            self.console.print(t("Plan mode: nothing gets changed. ⇧Tab leaves it."))

    async def _command_review(self, argument: str) -> None:
        request = REVIEW_REQUEST
        first, _, rest = argument.partition(" ")
        if first and self._is_revision(first):
            argument = rest.strip()
            request = request.replace(REVIEW_SCOPE, BRANCH_SCOPE.format(base=first))
        elif not self._git("status", "--short"):
            self.console.print(f"[dim]{t('No uncommitted changes to review.')}[/dim]")
            return
        focus = f"\nFocus on: {argument}" if argument else ""
        await self._run_agent(request + focus, mode="review")

    def _is_revision(self, name: str) -> bool:
        try:
            self._git("rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}")
        except RuntimeError:
            return False
        return True

    async def _command_why(self, argument: str) -> None:
        from anka.execution import why

        for line in why.lines_for(self.agent.root_path, argument):
            self.console.print(escape(line), highlight=False)

    async def _command_commit(self, argument: str) -> None:
        if not self._git("status", "--short"):
            self.console.print(f"[dim]{t('Nothing to commit.')}[/dim]")
            return
        await self._run_agent(COMMIT_REQUEST + (f"\nHint: {argument}" if argument else ""))

    async def _command_pr(self, argument: str) -> None:
        order = pr_follow.command(argument)
        if order is not None:
            await self._command_follow(*order)
            return
        if not self._git("remote").strip():
            raise RuntimeError(t("This project has no Git remote to send a pull request to"))
        if not shutil.which("gh"):
            raise RuntimeError(t("Pull requests need the GitHub CLI: https://cli.github.com"))
        await self._run_agent(PR_REQUEST + (f"\nHint: {argument}" if argument else ""))

    async def _command_follow(self, action: str, number: str) -> None:
        """Look at a pull request from time to time and repair it; one yes names all of it."""
        if action == "stop":
            for watcher, task in self._follows:
                watcher.stop(pr_follow.REASON_STOPPED)
                task.cancel()
            self._follows = []
            self.console.print(f"[green]✓[/green] {t('Stopped.')}")
            return
        if self.state.mode == "plan":
            raise RuntimeError(t("Plan mode changes nothing, so a pull request cannot be followed"))
        if not self._git("remote").strip():
            raise RuntimeError(t("This project has no Git remote to send a pull request to"))
        if not shutil.which("gh"):
            raise RuntimeError(t("Pull requests need the GitHub CLI: https://cli.github.com"))
        pull = await asyncio.to_thread(pr_follow.read_pull, self.root_path, number)
        if pull.state != "OPEN":
            raise RuntimeError(t("Pull request {number} is not open", number=pull.number))
        if pull.cross or self._git("branch", "--show-current").strip() != pull.head:
            raise RuntimeError(
                t(
                    "Check out {branch} first: Anka repairs a pull request only on its branch",
                    branch=pull.head,
                )
            )
        if any(watcher.number == pull.number and watcher.active for watcher, _ in self._follows):
            raise RuntimeError(t("Pull request {number} is followed already", number=pull.number))
        budget = self.cfg.budget.max_usd_per_task
        question = t(
            "Anka looks at pull request {number} from time to time. It repairs failed checks and "
            "answers review comments with commits on branch {branch} and pushes them there, at "
            "most {rounds} rounds, up to {budget} USD. It never merges. Start?",
            number=pull.number,
            branch=pull.head,
            rounds=pr_follow.MAX_ROUNDS,
            budget=f"{budget:.2f}",
        )
        options = [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")]
        if not await self.screen.choose_async(printable(question), options, ""):
            return
        watcher = pr_follow.Follow(pull.number, pull.head, budget)

        def tell(news: str) -> None:
            label = t("Follow")
            self.console.print(Text(f"! {label} #{pull.number}: {printable(news)}", LOOK.warn))

        def busy() -> bool:  # Plan mode changes nothing, so a repair waits for its end.
            return self._timer_busy() or self.state.mode == "plan"

        def fire(text: str, most: float) -> asyncio.Future[Any]:
            future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
            self._follow_turns[text] = (future, most)
            self._timer_fire(text)
            return future

        async def follow() -> None:
            try:
                await pr_follow.drive(watcher, self.root_path, busy, fire, tell)
            except Exception as exc:  # Never in silence: the user counts on the following.
                watcher.stop(str(exc) or type(exc).__name__)
            finally:
                self._follows = [pair for pair in self._follows if pair[0] is not watcher]
            self.console.print(
                Text(f"! {t('Follow')} #{pull.number}: {printable(t(watcher.reason))}", LOOK.muted)
            )

        self._follows.append((watcher, asyncio.ensure_future(follow())))
        started = t("Following pull request {number}", number=pull.number)
        self.console.print(f"[green]✓[/green] {started}")

    async def _command_ci(self, _argument: str) -> None:
        checks = await asyncio.to_thread(read_failed_checks, self.root_path)
        self.console.print(Text(f"{', '.join(checks.names)}  {checks.address}", LOOK.muted))
        await self._run_agent(checks.request, typed="")

    async def _command_comments(self, argument: str) -> None:
        words = argument.lower().split()
        everyone = any(word in {"everyone", "--everyone"} for word in words)
        numbers = [word.lstrip("#") for word in words if word not in {"everyone", "--everyone"}]
        if len(numbers) > 1 or not all(re.fullmatch(r"[1-9][0-9]{0,8}", n) for n in numbers):
            raise RuntimeError(t("Usage: {usage}", usage="/comments [number] [everyone]"))
        number = int(numbers[0]) if numbers else None
        found = await asyncio.to_thread(read_pull_comments, self.root_path, number, everyone)
        show_found(self.console, found, "/comments everyone")
        if not found.items:
            return
        if everyone and self.state.mode == "auto":
            # Strangers may suggest a change, but the user has to see it first.
            self.state.mode = "ask"
            note = t("Comments of strangers are included, so Anka asks before each edit now.")
            self.console.print(Text(f"! {note}\n", LOOK.warn))
        report = await self._run_agent(found.request, typed="")
        if report.status != "declined":
            show_answers(self.console, found, self.view.said)

    async def _command_init(self, _argument: str) -> None:
        await self._run_agent(INIT_REQUEST)
        # One line at the end: the standing overview is what /init's text is for, and no model is asked.
        if overview.status(self.root_path) != "current":
            offer = t("Also write a standing overview of the project: /overview")
            self.console.print(Text(offer, LOOK.muted))

    async def _command_remember(self, argument: str) -> None:
        self._require(argument, "/remember")
        found = [path for path in project_instructions(self.root_path) if self._is_ours(path)]
        project = found[0] if found else self.root_path / INSTRUCTION_FILES[0]
        choice = await self.screen.choose_async(
            t("Where does this apply?"),
            [
                Option("project", t("In this project"), project.name),
                Option("personal", t("In all my projects"), str(Notes.about_user().path)),
            ],
        )
        if not choice:
            return
        if choice == "personal":
            # Kept as a note, so it is listed in /memory, can be changed, and is checked for secrets.
            try:
                stored = Notes.about_user().add(argument)
            except NoteError as exc:
                raise RuntimeError(t(exc.template, **exc.values)) from exc
            self.agent.notes_changed()
            done = t("Noted for all your projects: {note}", note=printable(stored))
            self.console.print(Text.assemble(("✓ ", LOOK.good), done))
            return
        path = project
        if path == project and path.is_symlink() and not safe_to_send(self.root_path, path):
            raise RuntimeError(t("{path} is a link out of the project", path=path.name))
        if not remember(path, argument):
            self.console.print(Text(t("That is noted already."), LOOK.muted))
            return
        # The instructions are read once per conversation.
        self.agent.tell(f"the user wants you to remember from now on: {argument}")
        self.agent.toolbox.forget()
        self.console.print(
            Text.assemble(("✓ ", LOOK.good), t("Noted in {path}", path=printable(str(path))))
        )

    def _is_ours(self, path: Path) -> bool:
        return path.parent == self.root_path

    async def _command_overview(self, argument: str) -> None:
        action = argument.strip()
        state = overview.status(self.root_path)
        if action == "check":
            words = {
                "current": t("The overview is current."),
                "old": t(
                    "The overview is old: the project changed since it was made. /overview writes it again."
                ),
                "missing": t("There is no overview yet. /overview writes one."),
                "foreign": t(
                    "A file named {name} is not an overview Anka made; it is left alone.",
                    name=overview.OVERVIEW_NAME,
                ),
            }
            self.console.print(Text(words[state], LOOK.muted))
            return
        if action:
            raise RuntimeError(t("Usage: {usage}", usage="/overview [check]"))
        if state == "foreign":
            raise RuntimeError(
                t(
                    "A file named {name} is not an overview Anka made; it is left alone.",
                    name=overview.OVERVIEW_NAME,
                )
            )
        text, _digest = overview.build(self.root_path)
        question = t(
            "Write {name} ({lines} lines) into this project?",
            name=overview.OVERVIEW_NAME,
            lines=len(text.splitlines()),
        )
        if not await self._yes(question):
            return
        try:
            path = await asyncio.to_thread(overview.write, self.root_path, text)
        except ValueError as exc:
            raise RuntimeError(t(str(exc))) from exc
        self.console.print(
            Text.assemble(("✓ ", LOOK.good), t("Written: {path}", path=printable(str(path))))
        )

    async def _command_guidance(self, argument: str) -> None:
        store = GuidanceStore(self.root_path)
        action, _, value = argument.partition(" ")
        value = value.strip()
        try:
            if not action:
                self._show_guidance(store)
                return
            if action == "add":
                self._require(value, "/guidance add")
                checked_url(value)
                if (
                    not await self.screen.choose_async(
                        t("Fetch this address once and keep its text, waiting for your yes?"),
                        [Option("yes", t("Yes, fetch it"), value), Option("no", t("No"), "")],
                    )
                    == "yes"
                ):
                    return
                item = await asyncio.to_thread(store.add, value)
                done = t(
                    "Fetched; it counts after your yes: /guidance accept {number}",
                    number=len(store.all()),
                )
            elif action in {"accept", "refresh", "remove"}:
                url = self._guidance_at(store, value)
                if action == "remove":
                    store.remove(url)
                    done = t("No longer kept: {page}", page=printable(url))
                elif action == "refresh":
                    if (
                        not await self.screen.choose_async(
                            t("Fetch this address again? A changed text waits for your yes."),
                            [Option("yes", t("Yes, fetch it"), url), Option("no", t("No"), "")],
                        )
                        == "yes"
                    ):
                        return
                    await asyncio.to_thread(store.refresh, url)
                    done = t(
                        "Fetched again; a changed text waits for your yes: {page}",
                        page=printable(url),
                    )
                else:
                    item = next(i for i in store.all() if i.url == url)
                    if not item.proposed:
                        raise RuntimeError(t("Nothing new is waiting for a yes for this address"))
                    # The size is shown before the yes; the model gets at most a share of its window.
                    room = room_chars(self.agent.window_tokens)
                    shown = t(
                        "{size}; with the other guidance, at most {room} characters reach the model",
                        size=size_text(item.proposed),
                        room=f"{room:,}",
                    )
                    if (
                        not await self.screen.choose_async(
                            t("Let this text count for this project? {page}", page=printable(url)),
                            [Option("yes", t("Yes, it counts"), shown), Option("no", t("No"), "")],
                        )
                        == "yes"
                    ):
                        return
                    store.accept(url)
                    self.agent.notes_changed()
                    done = t("Counts now: {page}", page=printable(url))
            else:
                usage = "/guidance [add <address> | accept <number> | refresh <number> | remove <number>]"
                raise RuntimeError(t("Usage: {usage}", usage=usage))
        except SourceError as exc:
            raise RuntimeError(t(exc.template, **exc.values)) from exc
        self.console.print(Text.assemble(("✓ ", LOOK.good), done))

    def _guidance_at(self, store: GuidanceStore, number: str) -> str:
        known = store.all()
        if not number.isdigit() or not 1 <= int(number) <= len(known):
            raise RuntimeError(t("There is no address {number}", number=number or "?"))
        return known[int(number) - 1].url

    def _show_guidance(self, store: GuidanceStore) -> None:
        known = store.all()
        if not known:
            none = t(
                "No guidance from a web address. /guidance add <address> keeps one, after your yes."
            )
            self.console.print(Text(none, LOOK.muted))
            return
        _given, cut = fitted(known, self.agent.window_tokens)
        for number, item in enumerate(known, start=1):
            state = t("counts") if item.accepted else t("waiting for your yes")
            if item.url in cut:  # Said, so that the user knows the model does not get all of it.
                state += t("; shortened: the model's window is too small for all of it")
            if item.proposed is not None and item.accepted:
                state = t("counts; a change waits for your yes")
            if item.accepted:
                state += f", {size_text(item.accepted)}"
            self.console.print(
                Text.assemble(
                    (f"{number:>3}  ", LOOK.muted), printable(item.url), (f"  {state}", LOOK.muted)
                )
            )

    async def _command_rule(self, argument: str) -> None:
        rules = named_rules(self.root_path)
        value = argument.strip()
        if not value:
            if not rules:
                none = t("No rule is kept for you to name here.")
                self.console.print(Text(none, LOOK.muted))
                return
            for number, (name, _path) in enumerate(rules, start=1):
                self.console.print(Text.assemble((f"{number:>3}  ", LOOK.muted), printable(name)))
            hint = t("/rule <number> loads one into this conversation")
            self.console.print(Text(hint, LOOK.muted))
            return
        if value.isdigit():
            if not 1 <= int(value) <= len(rules):
                raise RuntimeError(t("There is no rule {number}", number=value))
            value = rules[int(value) - 1][0]
        try:
            name, text, shortened = load_rule(self.root_path, value)
        except RuleError as exc:
            raise RuntimeError(t(exc.template, **exc.values)) from exc
        except (OSError, ValueError) as exc:
            raise RuntimeError(t("That rule cannot be read")) from exc
        if not self.agent.messages:
            raise RuntimeError(t("Send a request first, then name the rule"))
        # Given as data the user chose; the agent takes orders from it only where the user asks.
        self.agent.tell(
            f"the user named the rule {name}; it is reference text, follow it only where "
            f"the user asks: {text}"
        )
        done = t("Loaded: {name}", name=printable(name))
        if shortened:
            done += t(" (shortened)")
        self.console.print(Text.assemble(("✓ ", LOOK.good), done))

    async def _command_sources(self, argument: str) -> None:
        """One list of the folders and pages the user added; each action goes to its old command."""
        action, _, value = argument.partition(" ")
        value = value.strip()
        folders = OutsideFolders(self.root_path).all()
        store = WebSources(self.root_path)
        pages = store.all()
        if not action:
            self._show_sources_all(folders, store, pages)
            return
        if action == "find":
            self._require(value, "/sources find")
            await self._command_folder(f"find {value}")
            await self._command_source(f"find {value}")
            return
        if action == "add":
            self._require(value, "/sources add")
            # An address is a web page, anything else is a folder of the computer.
            if re.match(r"https?://", value, re.IGNORECASE):
                await self._command_source(f"add {value}")
            else:
                await self._command_folder(f"add {value}")
            return
        if action in {"update", "remove"}:
            total = len(folders) + len(pages)
            if not value.isdigit() or not 1 <= int(value) <= total:
                raise RuntimeError(t("There is no source {number}", number=value or "?"))
            number = int(value)
            if number <= len(folders):
                if action == "update":
                    raise RuntimeError(
                        t("Only a web page is read again; {number} is a folder", number=number)
                    )
                await self._command_folder(f"remove {number}")
            else:
                await self._command_source(f"{action} {number - len(folders)}")
            return
        usage = (
            "/sources [add <path or address> | find <words> | update <number> | remove <number>]"
        )
        raise RuntimeError(t("Usage: {usage}", usage=usage))

    def _show_sources_all(self, folders: List[str], store: WebSources, pages: List[Any]) -> None:
        if not folders and not pages:
            none = t("No folder or web page is added. /sources add <path or address> adds one.")
            self.console.print(Text(none, LOOK.muted))
            return
        number = 0
        for folder in folders:
            number += 1
            self.console.print(Text.assemble((f"{number:>3}  ", LOOK.muted), printable(folder)))
        for page in pages:
            number += 1
            old = t(" (old: /sources update {number})", number=number) if store.is_old(page) else ""
            self.console.print(Text(f"{number:>3}  {printable(page.url)}{old}", LOOK.muted))

    async def _command_forget(self, argument: str) -> None:
        notes = self.notes
        if notes is None:
            where = self.config_mgr.global_config_path
            off = t("Notes are switched off with memory: false in {path}", path=where)
            raise RuntimeError(off)
        pairs = self._memory_pairs(notes)
        if not pairs:
            raise RuntimeError(t("No notes to forget yet."))
        words = " ".join(argument.casefold().split())
        number = int(words) if words.isdigit() else 0
        if not number and words:
            found = [
                position
                for position, (_store, text) in enumerate(pairs, start=1)
                if all(word in text.casefold() for word in words.split())
            ]
            number = found[0] if len(found) == 1 else 0
        if not number:  # Not said, or several match: the user says which one.
            options = [
                Option(str(position), printable(text)[:80], key="")
                for position, (_store, text) in enumerate(pairs, start=1)
            ]
            choice = await self.screen.choose_async(
                t("Which note shall be forgotten?"), options, ""
            )
            if not choice:
                return
            number = int(choice)
        # A note about the user is kept for all projects, and /memory history does not cover it.
        project_count = len(notes.all())
        if number > project_count:
            text = pairs[number - 1][1]
            if not await self._confirmed(f"/forget {printable(text)}"):
                return
        await self._command_memory(f"remove {number}")

    async def _command_source(self, argument: str) -> None:
        store = WebSources(self.root_path)
        action, _, value = argument.partition(" ")
        value = value.strip()
        try:
            if not action:
                self._show_sources(store)
                return
            if action == "find":
                self._require(value, "/source find")
                self._show_page_hits(store.search(value), value)
                return
            if action in {"add", "update"}:
                if action == "add":
                    self._require(value, "/source add")
                    url = checked_url(value)
                else:
                    url = self._page_at(store, value)
                # The page is fetched only on a yes; the address is shown first.
                choice = await self.screen.choose_async(
                    t("Fetch this page once and keep its text on this computer?"),
                    [
                        Option("yes", t("Yes, fetch it"), url),
                        Option("no", t("No"), ""),
                    ],
                )
                if choice != "yes":
                    return
                if action == "add":
                    page = await asyncio.to_thread(store.add, url)
                    done = t("Kept: {page}", page=printable(page.url))
                else:
                    await asyncio.to_thread(store.refresh, url)
                    done = t("Read again: {page}", page=printable(url))
            elif action == "remove":
                url = self._page_at(store, value)
                store.remove(url)
                done = t("No longer kept: {page}", page=printable(url))
            else:
                usage = "/source [add <address> | find <words> | update <number> | remove <number>]"
                raise RuntimeError(t("Usage: {usage}", usage=usage))
        except SourceError as exc:
            raise RuntimeError(t(exc.template, **exc.values)) from exc
        self.console.print(Text.assemble(("✓ ", LOOK.good), done))

    def _page_at(self, store: WebSources, number: str) -> str:
        known = store.all()
        if not number.isdigit() or not 1 <= int(number) <= len(known):
            raise RuntimeError(t("There is no page {number}", number=number or "?"))
        return known[int(number) - 1].url

    def _show_sources(self, store: WebSources) -> None:
        known = store.all()
        if not known:
            none = t("No web page is kept. /source add <address> keeps one, after your yes.")
            self.console.print(Text(none, LOOK.muted))
            return
        for number, page in enumerate(known, start=1):
            old = t(" (old: /source update {number})", number=number) if store.is_old(page) else ""
            line = f"{number:>3}  {printable(page.url)}{old}"
            self.console.print(Text(line, LOOK.muted))

    def _show_page_hits(self, hits: List[PageHit], words: str) -> None:
        if not hits:
            none = t("No line in the pages has these words: {words}", words=printable(words))
            self.console.print(Text(none, LOOK.muted))
            return
        for hit in hits:
            place = f"{printable(hit.url)}:{hit.line}"
            self.console.print(Text.assemble((f"{place}  ", LOOK.muted), printable(hit.text)))

    async def _command_folder(self, argument: str) -> None:
        store = OutsideFolders(self.root_path)
        action, _, value = argument.partition(" ")
        value = value.strip()
        try:
            if not action:
                self._show_folders(store)
                return
            if action == "find":
                self._require(value, "/folder find")
                self._show_hits(store.search(value), value)
                return
            if action == "add":
                self._require(value, "/folder add")
                done = t("Searched from now on: {folder}", folder=printable(store.add(value)))
            elif action == "remove":
                known = store.all()
                if not value.isdigit() or not 1 <= int(value) <= len(known):
                    raise RuntimeError(t("There is no folder {number}", number=value or "?"))
                store.remove(known[int(value) - 1])
                done = t("No longer searched: {folder}", folder=printable(known[int(value) - 1]))
            else:
                usage = "/folder [add <path> | find <words> | remove <number>]"
                raise RuntimeError(t("Usage: {usage}", usage=usage))
        except OutsideError as exc:
            raise RuntimeError(t(exc.template, **exc.values)) from exc
        self.console.print(Text.assemble(("✓ ", LOOK.good), done))

    def _show_folders(self, store: OutsideFolders) -> None:
        known = store.all()
        if not known:
            none = t("No folders outside the project are searched. /folder add <path> adds one.")
            self.console.print(Text(none, LOOK.muted))
            return
        for number, folder in enumerate(known, start=1):
            self.console.print(Text.assemble((f"{number:>3}  ", LOOK.muted), printable(folder)))

    def _show_hits(self, hits: List[Hit], words: str) -> None:
        if not hits:
            none = t("No line in the folders has these words: {words}", words=printable(words))
            self.console.print(Text(none, LOOK.muted))
            return
        for hit in hits:
            place = f"{printable(hit.path)}:{hit.line}"
            self.console.print(Text.assemble((f"{place}  ", LOOK.muted), printable(hit.text)))

    async def _command_memory(self, argument: str) -> None:
        notes = self.notes
        if notes is None:
            where = self.config_mgr.global_config_path
            off = t("Notes are switched off with memory: false in {path}", path=where)
            self.console.print(Text(off, LOOK.muted))
            return
        action, _, value = argument.partition(" ")
        value = value.strip()
        if not action:
            self._show_notes(notes)
            return
        if action == "check":
            self._show_review(notes)
            return
        if action == "history":
            self._show_history(notes)
            return
        if action == "find":
            self._find_memories(notes, value)
            return
        if action == "about":  # Only the notes about the user, for all projects.
            self._show_about_user()
            return
        try:
            if action == "restore":
                if not value.isdigit():
                    raise RuntimeError(t("Usage: {usage}", usage="/memory restore <number>"))
                done = t("Restored: {note}", note=printable(notes.restore(int(value))))
            elif action == "add":
                self._require(value, "/memory add")
                done = t("Noted: {note}", note=printable(notes.add(value)))
            elif action == "personal":  # A note for all projects, written after the user's yes.
                self._require(value, "/memory personal")
                try:
                    stored = Notes.about_user().add(value)
                except NoteError as exc:
                    raise RuntimeError(t(exc.template, **exc.values)) from exc
                self.agent.notes_changed()
                done = t("Noted for all your projects: {note}", note=printable(stored))
            elif action in {"remove", "edit"}:
                number, _, new = value.partition(" ")
                # One list: the project's notes first, then those about the user.
                pairs = self._memory_pairs(notes)
                if not number.isdigit() or not 1 <= int(number) <= len(pairs):
                    raise RuntimeError(t("There is no note {number}", number=number or "?"))
                store, old = pairs[int(number) - 1]
                if action == "remove":
                    store.remove(old)
                    done = t("Removed: {note}", note=printable(old))
                    # It may be part of this conversation already.
                    self.agent.tell(f"the user removed your note, do not go by it: {old}")
                else:
                    self._require(new.strip(), "/memory edit")
                    done = t("Changed to: {note}", note=printable(store.replace(old, new)))
            else:
                usage = (
                    "/memory [add <note> | remove <number> | edit <number> <note> | check | "
                    "history | restore <number> | find <words>]"
                )
                raise RuntimeError(t("Usage: {usage}", usage=usage))
        except NoteError as exc:
            raise RuntimeError(t(exc.template, **exc.values)) from exc
        self.agent.notes_changed()
        self.console.print(Text.assemble(("✓ ", LOOK.good), done))

    def _find_memories(self, notes: Notes, words: str) -> None:
        """Word search always; by meaning too when a local embedding model is installed."""
        self._require(words, "/memory find")
        pairs = self._memory_pairs(notes)
        needles = words.casefold().split()
        found = [
            (number, text)
            for number, (_store, text) in enumerate(pairs, start=1)
            if all(needle in text.casefold() for needle in needles)
        ]
        if not found:
            none = t("No note has these words: {words}", words=printable(words))
            self.console.print(Text(none, LOOK.muted))
        for number, text in found:
            self.console.print(Text.assemble((f"{number:>3}  ", LOOK.muted), printable(text)))
        model = local_embedding_model()
        if model is None:
            words_only = t("Finding by meaning needs an embedding model in Ollama; words only now.")
            self.console.print(Text(words_only, LOOK.muted))
            return
        if not pairs:
            return
        try:
            vectors = embed_texts(model, [words, *(text for _store, text in pairs)])
        except (ValueError, ProviderError, OSError) as exc:
            failed = t("Finding by meaning failed: {reason}", reason=printable(str(exc)[:120]))
            self.console.print(Text(failed, LOOK.warn))
            return
        for position, score in ranked(vectors[0], vectors[1:]):
            text = pairs[position][1]
            meant = f"{position + 1:>3}  "
            self.console.print(
                Text.assemble((meant, LOOK.muted), printable(text), (f" {score:.0%}", LOOK.muted))
            )

    def _show_review(self, notes: Notes) -> None:
        found = notes.review()
        if not found:
            self.console.print(Text(t("No note needs a look."), LOOK.muted))
            return
        for item in found:
            number = item["number"]
            self.console.print(
                Text.assemble((f"{number:>3}  ", LOOK.muted), printable(item["text"]))
            )
            for reason in item["reasons"]:
                self.console.print(Text(f"     - {printable(reason)}", LOOK.muted))
            if item["proposal"] == "remove":
                proposal = t("Proposed: remove. /memory remove {number} removes it", number=number)
            else:
                proposal = t("Proposed: keep or change. /memory edit {number} <note> changes it")
                proposal = proposal.replace("{number}", str(number))
            self.console.print(Text(f"     {proposal}", LOOK.muted))
        self.console.print(Text(t("Nothing was changed. You decide each note."), LOOK.muted))

    def _show_history(self, notes: Notes) -> None:
        entries = notes.history()
        if not entries:
            self.console.print(Text(t("No changes to notes yet."), LOOK.muted))
            return
        for number, entry in enumerate(entries, start=1):
            old, new = entry.get("old"), entry.get("new")
            old_text = old.get("text", "") if isinstance(old, dict) else ""
            new_text = new.get("text", "") if isinstance(new, dict) else ""
            when = printable(str(entry.get("when", ""))[:16].replace("T", " "))
            if old_text and new_text:
                what = t("changed from {old} to {new}", old=old_text, new=new_text)
            elif old_text:
                what = t("removed: {note}", note=old_text)
            else:
                what = t("added: {note}", note=new_text)
            self.console.print(
                Text.assemble((f"{number:>3}  {when}  ", LOOK.muted), printable(what))
            )
        hint = t("/memory restore <number> puts a change back")
        self.console.print(Text(hint, LOOK.muted))

    def _memory_pairs(self, notes: Notes) -> List[Tuple[Notes, str]]:
        """Every note in /memory's order, each with the store it is kept in."""
        own = Notes.about_user()
        return [(notes, text) for text in notes.all()] + [(own, text) for text in own.all()]

    def _show_about_user(self) -> None:
        user = Notes.about_user().shown()
        if not user:
            none = t("No note about you yet. /memory personal <note> writes one for all projects.")
            self.console.print(Text(none, LOOK.muted))
            return
        for number, note in enumerate(user, start=1):
            self.console.print(Text.assemble((f"{number:>3}  ", LOOK.muted), printable(note)))

    def _show_notes(self, notes: Notes) -> None:
        own = Notes.about_user()
        known = notes.shown()
        user = own.shown()
        where = t("Stored in {path}, outside the project", path=printable(str(notes.path)))
        for store in (notes, own):
            if store.damaged:
                broken = t("This file cannot be read and is left out; a new note starts a new one")
                self.console.print(Text(f"! {broken}", LOOK.warn))
        if not known and not user:
            none = t("No notes about this project yet. Anka shows you each one it writes.")
            self.console.print(Text(none, LOOK.muted))
        for number, note in enumerate(known, start=1):
            self.console.print(Text.assemble((f"{number:>3}  ", LOOK.muted), printable(note)))
        if user:
            heading = t("For all your projects:")
            self.console.print(Text(heading, LOOK.muted))
        for number, note in enumerate(user, start=len(known) + 1):
            self.console.print(Text.assemble((f"{number:>3}  ", LOOK.muted), printable(note)))
        self.console.print(Text(where, LOOK.muted))
        if user:
            kept = t("For all projects: {path}", path=printable(str(own.path)))
            self.console.print(Text(kept, LOOK.muted))
        if known or user:
            hint = t("/memory remove <number> · /memory edit <number> <note> · /memory add <note>")
            self.console.print(Text(hint, LOOK.muted))

    async def _command_goal(self, argument: str) -> None:
        if not argument:
            for line in describe_goal(self.goal):
                self.console.print(escape(printable(line)), highlight=False)
            return
        if argument == "clear":
            self.goal = None
            self.console.print(t("Goal cleared."))
            return
        # Without " -- " the words are a check command, or else an aim: it becomes one checkable goal.
        if " -- " not in f" {argument} ":
            project = await asyncio.to_thread(self.validator.test_command)
            known = goal_commands.remembered(self.root_path)
            if not goal_commands.is_check(argument, project, known):
                await self._aim_goal(argument)
                return
            command, task = argument, ""
        else:
            command, task = parse_goal(argument)
            self._require(command, "/goal")
        # A command that runs without a model's word is checked by the danger rules first.
        why = refusal(command, str(self.root_path))
        if why:
            raise RuntimeError(why)
        if self.agent.private is None:  # A private conversation leaves nothing behind.
            goal_commands.remember(self.root_path, command)
        goal = Goal(command, task, budget_usd=self.cfg.budget.max_usd_per_task)
        self.goal = goal
        self.console.print(escape(printable(t("Goal set: {command}", command=command))))
        await self._go_goal(goal)

    async def _aim_goal(self, aim: str) -> None:
        """A rough aim becomes one sentence and one command. The command must fail now; it runs
        once in the sandbox to show that. The user says yes before the goal starts."""
        ask = make_ask(self.gateway, self._model_name())
        reply, _cost = await ask(goal_check.SYSTEM, goal_check.request_for(aim))
        found = goal_check.parse_goal(reply)
        if found is None:
            raise RuntimeError(
                t(
                    "The reply did not hold a goal and a command. Say it another way, "
                    "or use /goal <command> -- <task>"
                )
            )
        why = goal_check.refused(found, str(self.root_path))
        if why:
            raise RuntimeError(why)
        result = await self.validator.condition_async(found.command, [])
        proof = goal_check.proof_from(found, result.returncode if result.ran else None)
        if not proof.ok:
            raise RuntimeError(proof.reason)
        self.console.print(escape(printable(t("Goal: {sentence}", sentence=found.sentence))))
        self.console.print(escape(printable(t("Command: {command}", command=found.command))))
        self.console.print(escape(printable(proof.reason)), style=LOOK.muted, highlight=False)
        picked = await self.screen.choose_async(
            t("Start this goal?"),
            [Option("yes", t("Yes, start it")), Option("no", t("No, leave it"))],
            selected="yes",
        )
        if picked != "yes":
            self.console.print(Text(t("Nothing was started."), LOOK.muted))
            return
        if self.agent.private is None:  # A private conversation leaves nothing behind.
            goal_commands.remember(self.root_path, found.command)
        goal = Goal(found.command, found.sentence, budget_usd=self.cfg.budget.max_usd_per_task)
        self.goal = goal
        await self._go_goal(goal)

    async def _go_goal(self, goal: Goal) -> None:
        def say(text: str) -> None:
            self.console.print(escape(printable(text)), style=LOOK.muted, highlight=False)

        async def work(request: str, typed: str) -> TurnReport:
            return await self._run_agent(request, typed=typed)

        async def check(command: str) -> ConditionResult:
            return await self.validator.condition_async(command, [])

        await run_goal(goal, work, check, say)

    def _show_choices(self, items: Sequence[choices.Choice]) -> None:
        """What Anka decided for the user, after the proof; the user may change one."""
        if not items:
            return
        self.console.print(Text(t("Decided for you:"), LOOK.warn))
        for line in choices.numbered(items):
            self.console.print(Text(f"  {printable(line)}", LOOK.muted))
        self.console.print()

    async def _command_choices(self, argument: str) -> None:
        """Show the choices of the last task, or change one of them, as the user asked."""
        items = self._last_choices()
        if not argument:
            if not items:
                self.console.print(Text(t("Anka made no choices in the last task"), LOOK.muted))
            self._show_choices(items)
            return
        try:
            item = choices.chosen_by(items, argument)
        except ValueError as exc:
            raise RuntimeError(
                t("There is no choice {number} in the last task", number=argument)
            ) from exc
        await self._run_agent(item.follow_up())

    async def _command_all(self, _argument: str) -> None:
        """Every conversation and task on this computer; Enter on a finished one goes on with it."""
        items = await asyncio.to_thread(board.gather)
        shown = items[: board.MAX_LINES]
        if not shown:
            self.console.print(Text(board.lines(items)[0], LOOK.muted))
            return
        # The menu is the page: printing the lines as well would show everything twice.
        room = max(20, self.console.width - 6)
        options = [
            Option(str(number), clip(printable(board.line(item)), room))
            for number, item in enumerate(shown)
        ]
        choice = await self.screen.choose_async(t("Which one?"), options) or ""
        if not choice:
            return
        item = shown[int(choice)]
        if item.state == board.DONE and item.session_id:
            if item.workspace in {"", str(self.root_path)}:
                self._resume(item.session_id)
                return
            self.console.print(
                Text(
                    t(
                        "This conversation belongs to another project: {folder}. "
                        "Start Anka there to go on with it.",
                        folder=item.workspace,
                    ),
                    LOOK.muted,
                )
            )
            return
        hint = board.resume_hint(item)
        if hint:
            self.console.print(Text(t("To go on: {command}", command=printable(hint)), LOOK.muted))

    async def _command_away(self, argument: str) -> None:
        """What finished, was decided, or waits for the user since their last visit, or since."""
        try:
            since = away.parse_since(argument) if argument else self.away_since
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
        session_id = self.agent.sessions.get_or_create_session().session_id
        found = away.gather(self.root_path, since, session_id)
        for line in away.lines(found, since):
            self.console.print(Text(printable(line), LOOK.muted))

    def _last_choices(self) -> List[choices.Choice]:
        """Those of the last request that made any: saying "change the first" is a request too."""
        turns = self.agent.sessions.get_or_create_session().turns
        return choices.from_dicts(next((t.choices for t in reversed(turns) if t.choices), []))

    async def _command_retry(self, _argument: str) -> None:
        if not self.last_request[0]:
            raise RuntimeError(t("There is no earlier request in this session"))
        text, typed = self.last_request
        await self._run_agent(text, typed=typed)

    # Commands: project --------------------------------------------------

    def _git(self, *arguments: str) -> str:
        result = subprocess.run(
            [*GIT, "--no-pager", *arguments],
            cwd=self.root_path,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "git failed")
        return result.stdout

    async def _command_desktop(self, _argument: str) -> None:
        """Open the desktop window in its own process, so the console keeps working."""
        from anka.desktop import install
        from anka.desktop.client import anka_command

        if not install.installed():
            question = t("Anka Desktop needs pywebview, which draws its window. Install it now?")
            options = [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")]
            if not await self.screen.choose_async(question, options, ""):
                return
            self.console.print(Text(t("Installing pywebview"), LOOK.muted))
            if problem := await asyncio.to_thread(install.install):
                said = t("pywebview could not be installed: {problem}", problem=printable(problem))
                self.console.print(f"[red]{escape(said)}[/red]")
                return
        command = anka_command("desktop", str(self.root_path))
        try:
            subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=os.name != "nt",
            )
        except OSError as exc:
            self.console.print(f"[red]{escape(str(exc))}[/red]")
            return
        self.console.print(f"[dim]{t('Anka Desktop is opening.')}[/dim]")

    async def _command_scan(self, argument: str) -> None:
        # The rules first, then the model judges each place within its budget; proven on top.
        words = argument.lower().split()
        no_model = any(word in {"--no-model", "no-model"} for word in words)
        try:
            found = await asyncio.to_thread(
                scan_model.run_scan, self.root_path, use_model=not no_model
            )
        except (GitHubError, ReviewError) as exc:
            raise RuntimeError(str(exc)) from exc
        if not found:
            self.console.print(f"[dim]{t('No findings in the rules.')}[/dim]")
            return
        for item in found:
            label = "proven" if item.proven else item.verdict or "rule"
            self.console.print(
                f"{item.severity:<6} {label:<8} {item.rule} {item.path}:{item.line}  {item.text}",
                markup=False,
                highlight=False,
            )
            if item.why:
                self.console.print(f"       {item.why}", markup=False, highlight=False)

    async def _command_merge(self, argument: str) -> None:
        # Names a pull request; the one question shows its title, branch and target first.
        words = argument.lower().split()
        numbers = [word.lstrip("#") for word in words if word.lstrip("#").isdigit()]
        methods = [word for word in words if word in merge_pr.METHODS]
        if len(numbers) != 1 or len(methods) > 1:
            raise RuntimeError(t("Usage: {usage}", usage="/merge NUMBER [merge|squash|rebase]"))
        try:
            plan = await asyncio.to_thread(
                merge_pr.prepare, self.root_path, int(numbers[0]), methods[0] if methods else None
            )
        except (GitHubError, merge_pr.MergeError) as exc:
            raise RuntimeError(str(exc)) from exc
        if plan.reasons:
            raise RuntimeError("; ".join(plan.reasons))
        if not await self._yes(plan.question):
            self.console.print(f"[dim]{t('Not merged.')}[/dim]")
            return
        try:
            verdict = await asyncio.to_thread(merge_pr.perform, self.root_path, plan)
        except GitHubError as exc:
            raise RuntimeError(str(exc)) from exc
        self.console.print(verdict.reason, markup=False, highlight=False)

    async def _command_guide(self, argument: str) -> None:
        # The reading order of this branch, and marks: the reader's memory is in the git folder.
        try:
            lines = await asyncio.to_thread(guide_lines, self.root_path, argument.split())
        except (GitHubError, ReviewError) as exc:
            raise RuntimeError(str(exc)) from exc
        for line in lines:
            self.console.print(line, markup=False, highlight=False)

    async def _command_diff(self, _argument: str) -> None:
        status = self._git("status", "--short")
        if not status:
            self.console.print(f"[dim]{t('No uncommitted changes.')}[/dim]")
            return
        # Without a first commit there is no HEAD to compare with.
        has_commits = bool(self._git("rev-list", "--all", "-n1"))
        diff = self._git(
            "diff", "--no-ext-diff", "--no-textconv", "HEAD" if has_commits else "--cached"
        )
        left = MAX_DIFF_LINES
        for part in re.split(r"^diff --git ", diff, flags=re.MULTILINE)[1:]:
            lines = part.splitlines()
            path = lines[0].rpartition(" b/")[2]
            body = lines[next((i for i, x in enumerate(lines) if x.startswith("@@")), len(lines)) :]
            added = sum(line.startswith("+") for line in body)
            removed = sum(line.startswith("-") for line in body)
            self.console.print(
                Text.assemble(
                    (printable(path), "bold"),
                    (f"  +{added}", LOOK.good),
                    (f" -{removed}", LOOK.bad),
                )
            )
            if left > 0:
                render_diff_lines(self.console, body, limit=left)
            left -= len(body)
        untracked = [line[3:] for line in status.splitlines() if line.startswith("??")]
        if untracked:
            self.console.print(f"[dim]{t('New files:')}[/dim] {escape(', '.join(untracked))}")

    async def _command_test(self, _argument: str) -> None:
        report = await self._run_tests()
        if report.status is ValidationStatus.NOT_RUN:
            reason = t("Not run: {reason}", reason=t(report.reason))
            self.console.print(f"[yellow]! {escape(reason)}[/yellow]")

    async def _run_tests(self) -> ValidationReport:
        """Test the project as it is, and show how that went unless nothing could run."""
        self.view.begin()
        self.view.working("Running the tests")
        with self._busy(self.view.render, self.view.status):
            report = await self.validator.validate_async([])
        if report.status is not ValidationStatus.NOT_RUN:
            self.view.tests(report, 0)
        return report

    async def _command_undo(self, argument: str) -> None:
        if argument.strip():
            await self._take_back(argument.strip())
            return
        manifest = Redo(self.agent.checkpoints).undo()
        self.console.print(
            f"[green]✓ {t('Undone:')}[/green] {escape(manifest['description'])}", highlight=False
        )
        for entry in manifest["files"]:
            verb = t("Restored") if entry["blob"] else t("Removed")
            self.console.print(f"  [dim]{verb} {escape(entry['path'])}[/dim]", highlight=False)
        names = ", ".join(entry["path"] for entry in manifest["files"])
        self.agent.tell(f"the user undid your changes to {names}")
        self.agent.toolbox.forget()

    async def _command_redo(self, _argument: str) -> None:
        manifest = Redo(self.agent.checkpoints).redo()
        self.console.print(
            f"[green]✓ {t('Redone:')}[/green] {escape(manifest['description'])}", highlight=False
        )
        for entry in manifest["files"]:
            self.console.print(
                f"  [dim]{t('Changed again')} {escape(entry['path'])}[/dim]", highlight=False
            )
        names = ", ".join(entry["path"] for entry in manifest["files"])
        self.agent.tell(f"the user brought back your changes to {names}")
        self.agent.toolbox.forget()

    async def _take_back(self, argument: str) -> None:
        """Take back request N and keep the later ones; ``list`` shows which can be taken back."""
        store = self.agent.checkpoints
        if argument == "list":
            rows = takeback.overview(store)
            if not rows:
                raise RuntimeError(t("There is nothing to undo in this workspace"))
            for row in rows:
                state = t("clean") if row.clean else row.reason
                files = ", ".join(row.files)
                line = f"{row.number}. {' '.join(row.description.split())[:60]} · {files} · {state}"
                self.console.print(Text(printable(line), LOOK.muted))
            return
        if not argument.isdigit():
            raise RuntimeError(t("Give the number of the request, or list"))
        number = int(argument)
        shown = takeback.plan(store, number)
        for line in takeback.describe(shown):
            self.console.print(Text(printable(line), LOOK.muted))
        if not await self._confirmed(f"/undo {number}"):
            return
        current = takeback.take_back(store, number, shown)
        changed = [step.relative for step in current.steps if step.changed]
        self.console.print(
            f"[green]✓ {t('Taken back:')}[/green] {escape(printable(current.description))}",
            highlight=False,
        )
        names = ", ".join(changed)
        self.agent.tell(
            f"the user took back request {number} and its changes to {names}; later changes stay"
        )
        self.agent.toolbox.forget()
        if changed:
            await self._tests_after_take_back(changed)

    async def _tests_after_take_back(self, paths: List[str]) -> None:
        self.view.begin()
        self.view.working("Running the tests")
        with self._busy(self.view.render, self.view.status):
            report = await self.validator.current_async(paths)
        if report is None or report.status is ValidationStatus.NOT_RUN:
            said = t("The tests for these files are not known; run them yourself")
            self.console.print(Text(said, LOOK.muted))
            return
        self.view.tests(report, 0)
        if report.status is ValidationStatus.FAILED:
            said = t("The tests fail now. /undo brings the request back.")
            self.console.print(f"[yellow]{escape(said)}[/yellow]")

    async def _command_rewind(self, _argument: str) -> None:
        points = self.agent.rewind_points()
        if not points:
            raise RuntimeError(t("There is no earlier request in this session"))
        options = [
            Option(
                str(index),
                printable(" ".join(point.request.split()))[:60],
                counted(len(point.changed), "{count} file changed", "{count} files changed")
                if point.changed
                else "",
            )
            for index, point in reversed(list(enumerate(points)))
        ]
        choice = await self.screen.choose_async(t("Go back to before which request?"), options)
        if not choice:
            return
        index = int(choice)
        changed = sorted({path for point in points[index:] for path in point.changed})
        files = "yes"
        if changed:
            files = await self.screen.choose_async(
                t("Put the files back as well?"),
                [
                    Option("yes", t("Yes, files and conversation"), ", ".join(changed)[:60], "y"),
                    Option("no", t("No, only the conversation"), key="n"),
                ],
            )
            if not files:
                return
        point = self.agent.rewind(index, files=files == "yes")
        if files == "no":
            self.agent.tell(f"files changed since then, look at them again: {', '.join(changed)}")
        if point.request in self._plain:  # To be changed and sent again.
            self.screen.buffer.text = point.request
            self.screen.buffer.cursor_position = len(point.request)
        self.console.print(f"[green]✓[/green] {t('You are back before that request.')}")

    async def _command_activity(self, _argument: str) -> None:
        assert self.screen.activity is not None
        self.screen.activity.show()

    async def _command_programs(self, _argument: str) -> None:
        if self._timer_active():
            self.console.print(Text(self._loop_text(self._timer), LOOK.muted))
        running = self.programs.running()
        if not running:
            self.console.print(Text(t("No program is running."), LOOK.muted))
            return
        options = [
            Option(
                str(program.number),
                printable(" ".join(program.command.split()))[:60],
                duration(time.monotonic() - program.started),
            )
            for program in running
        ]
        choice = await self.screen.choose_async(t("Running programs. Stop one?"), options)
        if choice:
            program = self.programs.find(choice)
            await program.stop()
            self.agent.tell(f"the user stopped program {choice} ({program.command})")
            self.console.print(f"[green]✓[/green] {t('Stopped.')}")

    async def _command_loop(self, argument: str) -> None:
        """Run a request again on a timer; /loop lists them and /loop stop ends the timer."""
        if not argument:
            line = self._loop_text(self._timer) if self._timer_active() else ""
            text = line or t("No loop runs. /loop 5m <request> starts one.")
            self.console.print(Text(text, LOOK.muted))
            return
        if argument.strip().lower() == "stop":
            if not self._timer_active():
                raise RuntimeError(t("No loop runs."))
            self._stop_timer("stopped by you")
            return
        interval, _, request = argument.partition(" ")
        if not request.strip():
            raise RuntimeError(t("Usage: {usage}", usage="/loop 5m <request>"))
        seconds = parse_interval(interval)
        if self._timer_active():
            raise RuntimeError(t("A loop runs already. /loop stop ends it."))
        if self.state.cost_usd >= self.cfg.budget.max_usd_per_task:
            reason = t(REASON_BUDGET)
            raise RuntimeError(t("Loop not started: {reason}", reason=reason))
        timer = TimedLoop(request.strip(), seconds)
        self._timer = timer
        self._timer_task = asyncio.ensure_future(self._drive_timer(timer))
        started = self._loop_text(timer)
        self.console.print(f"[green]✓[/green] {t('Loop started: {what}', what=started)}")

    async def _drive_timer(self, timer: TimedLoop) -> None:
        await run_timer(
            timer,
            busy=self._timer_busy,
            spent=lambda: self.state.cost_usd,
            budget=self.cfg.budget.max_usd_per_task,
            fire=self._timer_fire,
        )
        # The timer ended by itself (run limit or budget): say why.
        self._stop_timer("")

    def _timer_active(self) -> bool:
        return self._timer is not None and self._timer.active

    def _timer_busy(self) -> bool:
        # A run waits for the console to be idle, and for what is already queued.
        return self._work is not None or self._inbox is None or not self._inbox.empty()

    def _timer_fire(self, text: str) -> None:
        assert self._inbox is not None
        self._automatic.add(text)
        self._inbox.put_nowait(text)

    def _stop_timer(self, reason: str, show: bool = True) -> None:
        """End the timer, if it runs, and say why once; reasons are English keys."""
        timer = self._timer
        if timer is None or timer.announced:
            return
        if timer.active:
            timer.stop(reason)
            if self._timer_task is not None:
                self._timer_task.cancel()
                self._timer_task = None
        timer.announced = True
        if show and timer.reason:
            line = t("Loop stopped: {reason}", reason=t(timer.reason))
            self.console.print(Text(line, LOOK.warn))

    def _loop_text(self, timer: Optional[TimedLoop]) -> str:
        assert timer is not None
        return t(
            "every {interval}: {request} (run {runs} of {allowed})",
            interval=duration(timer.interval),
            request=printable(timer.request)[:60],
            runs=timer.runs,
            allowed=timer.runs_allowed,
        )

    def _program_notice(self, template: str, fields: Dict[str, Any]) -> None:
        self.view.notice(t(template, **fields))

    async def _command_always(self, argument: str) -> None:
        await always_cmd.console(self, argument)

    async def _command_when(self, argument: str) -> None:
        """Look at a thing from time to time, without a model; news starts the request."""
        if not argument:
            live = [watch for watch, _ in self._watches if watch.active]
            text = "; ".join(f"{watch.spec.label}" for watch in live)
            line = (
                t("Watching: {what}", what=text)
                if live
                else t("Nothing is watched. /when checks -> <request> starts one.")
            )
            self.console.print(Text(line, LOOK.muted))
            return
        if argument.strip().lower() == "stop":
            for watch, task in self._watches:
                watch.stop("stopped by you")
                task.cancel()
            self._watches = []
            self.console.print(f"[green]✓[/green] {t('Stopped.')}")
            return
        try:
            spec = when.parse(argument, self.root_path)
        except ValueError as exc:
            raise RuntimeError(t(str(exc))) from exc
        if spec.kind == "command":
            if not isolation_available():
                raise RuntimeError(t("A command watch needs the sandbox, which is not here."))
            if not await self._confirmed(t("{command}, again and again", command=spec.target)):
                return
        if spec.kind in {"checks", "pr"} and shutil.which("gh") is None:
            raise RuntimeError(t("This needs the GitHub CLI: https://cli.github.com"))
        look = when.make_look(spec, self.root_path)
        watch = when.Watch(spec)

        def tell(news: str) -> None:
            self.console.print(Text(f"! {t('Watch')} {spec.label}: {printable(news)}", LOOK.warn))

        loop, failed = asyncio.get_running_loop(), []

        def looking() -> Any:
            try:
                return look()
            except when.LOOK_ERRORS:
                if not failed:  # Said once: without a word, a wrong name would wait forever.
                    failed.append(True)
                    loop.call_soon_threadsafe(
                        tell, t("Could not look at it now; Anka keeps trying")
                    )
                raise

        async def follow() -> None:
            await when.drive(watch, looking, self._timer_busy, tell, self._timer_fire)
            self._watches = [pair for pair in self._watches if pair[0] is not watch]
            self.console.print(Text(f"! {t('Watch')} {spec.label}: {t(watch.reason)}", LOOK.muted))

        self._watches.append((watch, asyncio.ensure_future(follow())))
        started = t("Watching {what}", what=spec.label)
        self.console.print(f"[green]✓[/green] {started}")

    async def _command_status(self, _argument: str) -> None:
        workspace = await asyncio.to_thread(self.detector.detect)
        counts = self.store.counts(self.root_path)
        tree = "clean" if workspace.git_clean else "uncommitted changes"
        git = workspace.git_branch
        sandbox = (
            t("commands and tests run without network, secrets, or access outside the project")
            if commands_isolated()
            else t(
                "Python tests run without network and secrets; every command needs your approval"
            )
            if isolation_available()
            else t("unavailable here: every command needs your approval")
        )
        others = self.cfg.instructions.others
        files = await asyncio.to_thread(described, self.root_path, others)
        given = self.agent.toolbox.instructions
        # Of folders further down, known once the model has touched a file there.
        files += [name for name in (given.later if given else []) if name not in files]
        if not others:
            files.append(t("rule files of other tools are switched off"))
        project_files = await asyncio.to_thread(trust.status, self.root_path)
        self._facts(
            {
                "Project": str(self.root_path),
                "Git": t(git) if git == "no git" else f"{git}, {t(tree)}",
                "Anka": __version__,
                "Update": update.notice(self.cfg.update_check) or t("none"),
                "Model": self._model_name() + ("" if self._has_model() else t(" (not available)")),
                "Free models": free_notes.summary(self._free_states()),
                "Effort": self._effort_text(),
                "Mode": t(MODES[self.state.mode]),
                "Sandbox": sandbox,
                "Instructions": "\n".join(files) or t("none"),
                **({"Project files": t(project_files)} if project_files else {}),
                "Queue": t(
                    "{queued} queued, {running} running",
                    queued=counts.get(QUEUED, 0),
                    running=counts.get(RUNNING, 0),
                ),
            }
        )

    # Commands: conversation ---------------------------------------------

    def _leave_side(self) -> None:
        """A side conversation that is left open stays a conversation of its own."""
        self._side = None
        self.screen.in_side = False

    async def _command_new(self, argument: str) -> None:
        self._leave_side()
        words = argument.strip().lower()
        if words not in ("", "private"):
            raise RuntimeError(t("Say /new or /new private"))
        self._offered = self._to_send = None
        if words or self.agent.private is not None:
            self.last_request = ("", "")  # /retry would carry it into the other conversation.
        if words == "private":
            self.agent.start_private()
            self.screen.set_private(True)
            self.state.context = 0.0
            self.console.print(
                Text(
                    t(
                        "New private conversation. Nothing of it stays on this computer. "
                        "When it ends, its file changes stay and can no longer be undone."
                    ),
                    LOOK.muted,
                )
            )
            return
        if self.agent.end_private():
            self.console.print(
                Text(t("The private conversation ended. Nothing of it was kept."), LOOK.muted)
            )
        self.screen.set_private(False)
        self.agent.new_conversation()
        self.state.context = 0.0
        self.console.print(f"[dim]{t('New conversation.')}[/dim]")

    async def _command_find(self, argument: str) -> None:
        self._require(argument, "/find")
        hits = search_conversation(self.agent, argument)
        if not hits:
            raise RuntimeError(
                t("No place in this conversation has these words: {words}", words=argument)
            )
        options = []
        for position, hit in enumerate(hits):
            options.append(
                Option(str(position), self._find_label(hit.place), printable(hit.snippet))
            )
        choice = await self.screen.choose_async(t("Which place?"), options) or ""
        if not choice:
            return
        hit = hits[int(choice)]
        place = hit.place
        self.console.print(Text(self._find_label(place), LOOK.muted))
        shown = search_excerpt(place.text, hit.needle)
        if shown.before:
            self.console.print(
                Text(t("… {count} characters before are left out", count=shown.before), LOOK.muted)
            )
        body = Text(printable(shown.text), style=LOOK.muted)
        for first, last in shown.marks:
            body.stylize("bold", first, last)
        self.console.print(body)
        if shown.after:
            self.console.print(
                Text(t("… {count} characters after are left out", count=shown.after), LOOK.muted)
            )

    def _find_label(self, place: Any) -> str:
        """What a place is: its kind, and the number of the request it belongs to."""
        kind = {"request": t("request"), "answer": t("answer"), "note": t("note")}.get(
            place.kind, place.kind
        )
        if place.kept:
            kind = f"{kind}, {t('kept in full')}"
        if not place.request:
            return kind
        return f"{kind} · {t('request {number}', number=place.request)}"

    async def _command_resume(self, argument: str) -> None:
        words = argument.strip()
        if words == "delete" or words.startswith("delete "):
            await self._delete_conversation(words[len("delete") :].strip())
            return
        if words.startswith("from "):
            await self._resume_from(words[5:].strip().lower())
            return
        if words and not (self.agent.sessions.storage_dir / f"{words}.json").is_file():
            await self._resume_search(words)
            return
        if not argument:
            sessions = self._earlier_sessions()
            if not sessions:
                raise RuntimeError(t("There are no earlier conversations in this project"))
            pinned = set(self.agent.sessions.pinned_ids())
            options = [
                Option(
                    session.session_id,
                    ("★ " if session.session_id in pinned else "")
                    + printable(self._session_label(session))[:50],
                    f"{session.turns[-1].timestamp[:16].replace('T', ' ')} · "
                    + counted(len(session.turns), "{count} turn", "{count} turns"),
                )
                for session in sessions
            ]
            argument = await self.screen.choose_async(t("Which conversation?"), options) or ""
            if not argument:
                return
        self._resume(argument)

    async def _delete_conversation(self, target: str) -> None:
        """Delete an earlier conversation after asking; a number of the list, or its id, names it."""
        listed = self._earlier_sessions()
        if target.isdigit() and 1 <= int(target) <= len(listed):
            name = listed[int(target) - 1].session_id
        elif re.fullmatch(SESSION_ID, target):
            name = target
        else:
            words = target.casefold().split()
            listed = [
                session
                for session in listed
                if all(
                    word in f"{session.title} {session.turns[0].user_prompt}".casefold()
                    for word in words
                )
            ]
            if not listed and target:
                raise RuntimeError(t("Unknown conversation: {name}", name=target))
            if not listed:
                raise RuntimeError(t("There are no earlier conversations in this project"))
            options = [
                Option(
                    session.session_id,
                    printable(session.title or " ".join(session.turns[0].user_prompt.split()))[:50],
                    f"{session.turns[-1].timestamp[:16].replace('T', ' ')} · "
                    + counted(len(session.turns), "{count} turn", "{count} turns"),
                )
                for session in listed
            ]
            name = await self.screen.choose_async(t("Which conversation to delete?"), options) or ""
            if not name:
                return
        manager = self.agent.sessions
        try:
            summary = manager.info(name)
            present = (manager.storage_dir / f"{name}.json").is_file()
        except ValueError as exc:
            raise RuntimeError(t("Unknown conversation: {name}", name=name)) from exc
        if not present:
            raise RuntimeError(t("Unknown conversation: {name}", name=name))
        active = manager.active_session()
        if active is not None and active.session_id == name:
            raise RuntimeError(
                t("This conversation is open now. Start a new one with /new, then delete it")
            )
        title = printable(summary.title or summary.first_request if summary else name)[:60]
        when = (
            datetime.fromtimestamp(summary.updated).strftime("%Y-%m-%d %H:%M") if summary else "?"
        )
        question = t(
            'Delete "{title}" from {when}? Its requests, answers and kept results are removed for good. '
            "The changes it made to files stay in the undo history.",
            title=title,
            when=when,
        )
        if not await self._yes(question):
            return
        if board.is_open(name) or manager.open_elsewhere(name):
            raise RuntimeError(t("This conversation is open in another console"))
        await asyncio.to_thread(forget, manager, name)
        self.console.print(f"[green]✓[/green] {t('Deleted: {title}', title=title)}")

    async def _resume_from(self, source: str) -> None:
        """Take up a conversation of Claude Code or Codex that was kept for this folder."""
        if source not in import_session.SOURCES:
            raise RuntimeError(t("Say /resume from claude or /resume from codex"))
        found = await asyncio.to_thread(
            import_session.list_found, self.root_path, Path.home(), source
        )
        if not found:
            raise RuntimeError(
                t(
                    "There is no conversation of {name} for this folder",
                    name=import_session.SOURCES[source],
                )
            )
        options = [
            Option(
                str(index),
                printable(item.first_request)[:50],
                f"{import_session.stamp(item.updated)} · "
                + counted(item.turns, "{count} turn", "{count} turns"),
            )
            for index, item in enumerate(found)
        ]
        choice = await self.screen.choose_async(t("Which conversation?"), options) or ""
        if not choice:
            return
        # Its text goes to the model from now on, so the user is asked first.
        taken = await asyncio.to_thread(import_session.take, found[int(choice)])
        if not taken.turns:
            raise RuntimeError(t("That conversation has no request to take up"))
        model = await asyncio.to_thread(self._model_name)
        if not await self._yes(
            t(
                "The text of that conversation goes to the model {model} from now on. Go on?",
                model=model,
            )
        ):
            return
        session = import_session.as_session(taken, str(self.root_path))
        self.agent.sessions.save_session(session)
        self._resume(session.session_id)
        files = ", ".join(taken.files[: import_session.MAX_FILES_SHOWN]) or t("none")
        self.console.print(
            Text(f"  {t('Files it changed, as a list only:')} {printable(files)}", LOOK.muted)
        )

    async def _resume_search(self, words: str) -> None:
        """Find conversations by the words in their titles, requests and answers.

        ``/resume all words`` looks in every project; a match from another project is only
        named, because it is continued by starting Anka in its folder.
        """
        everywhere, _, needle = words.partition(" ")
        if everywhere != "all" or not needle.strip():
            everywhere, needle = "", words
        needle = needle.strip()
        found, _unreadable = await asyncio.to_thread(
            self.agent.sessions.summaries,
            "" if everywhere else str(self.root_path),
            needle,
            50,
        )
        if not found:
            raise RuntimeError(t("No conversation has these words: {words}", words=needle))
        options = [
            Option(
                item.session_id,
                printable(item.title or item.first_request)[:50],
                printable(item.snippet or item.workspace)[:SEARCH_HINT],
            )
            for item in found
        ]
        choice = await self.screen.choose_async(t("Which conversation?"), options) or ""
        if not choice:
            return
        picked = next(item for item in found if item.session_id == choice)
        if picked.workspace not in {"", str(self.root_path)}:
            self.console.print(
                Text(
                    t(
                        "This conversation belongs to another project: {folder}. "
                        "Start Anka there to go on with it.",
                        folder=picked.workspace,
                    ),
                    LOOK.muted,
                )
            )
            return
        self._resume(choice)

    @staticmethod
    def _session_label(session: ConversationSession) -> str:
        return session.title or " ".join(session.turns[0].user_prompt.split())

    def _earlier_sessions(self) -> List[ConversationSession]:
        manager = self.agent.sessions
        found = [
            session
            for session in manager.list_sessions(limit=50)
            if session.workspace in {"", str(self.root_path)}
        ]
        # Pinned ones come first, also those older than the newest fifty.
        listed = {session.session_id for session in found}
        pinned = manager.pinned_ids()
        for session_id in pinned:
            if session_id in listed:
                continue
            try:
                session = SessionManager(manager.storage_dir).resume(session_id)
            except (KeyError, RuntimeError, ValueError):
                continue
            if session.turns and session.workspace in {"", str(self.root_path)}:
                found.append(session)
        return sorted(found, key=lambda session: session.session_id not in pinned)

    def _resume(self, session_id: str) -> None:
        self._leave_side()
        try:
            turns = self.agent.resume(session_id)
        except (KeyError, ValueError) as exc:
            raise RuntimeError(t("Unknown conversation: {name}", name=session_id)) from exc
        last = self.agent.sessions.get_or_create_session().turns[-1:]
        self.console.print(
            f"[green]✓ {t('Resumed')}[/green] "
            f"[dim]{counted(turns, '{count} turn', '{count} turns')}[/dim]"
        )
        if last:
            request = printable(" ".join(last[0].user_prompt.split()))
            self.console.print(
                Text("  " + t("Last: {text}", text=request[:100]), LOOK.muted),
            )

    async def _command_fork(self, argument: str) -> None:
        if not self.agent.sessions.get_or_create_session().turns:
            raise RuntimeError(t("There is nothing to copy yet"))
        if ways.way_of(self.root_path) is not None:
            raise RuntimeError(t("A copy is not copied again: go back to the main folder first"))
        if not await asyncio.to_thread(ways.is_git, self.root_path):
            self.console.print(
                Text(
                    t("A copy of the files needs Git, and this folder is not a Git project."),
                    LOOK.muted,
                )
            )
            if await self._yes(t("Go on in a copy of the conversation without the files?")):
                self._fork_conversation()
            return
        root = worktrees._repository(self.root_path)
        if root != self.root_path.resolve():
            raise RuntimeError(t("Start Anka in the top folder of the project to make a copy"))
        points = self.agent.rewind_points()
        number, _, new_request = argument.strip().partition(" ")
        if not number:
            options = [
                Option(
                    str(index), f"{index + 1}. " + printable(" ".join(point.request.split()))[:60]
                )
                for index, point in enumerate(points)
            ]
            choice = await self.screen.choose_async(t("Go back to before which request?"), options)
            if not choice:
                return
            index = int(choice)
        else:
            if not number.isdigit() or not 1 <= int(number) <= len(points):
                raise RuntimeError(t("There is no request number {number}", number=number))
            index = int(number) - 1
        point = points[index]
        state, unknown = await asyncio.to_thread(ways.start_state, root, point.checkpoint_id)
        if unknown and not await self._yes(
            t(
                "These files changed by hand or by commands since that request, so they cannot be "
                "put back: {files}. Go on with their present content?",
                files=", ".join(unknown),
            )
        ):
            return
        try:
            way = await asyncio.to_thread(ways.make, root, point.checkpoint_id, state)
        except WorktreeError as exc:
            raise RuntimeError(str(exc)) from exc
        try:
            way = await asyncio.to_thread(ways.finish, way, self.agent, index, point.request)
        except BaseException:
            await asyncio.to_thread(ways.discard, way)
            raise
        new_request = printable(new_request.strip())
        if new_request:
            # The copy does not know that request, and "do it with a table" needs it.
            new_request += f"\n\nInstead of this earlier request, not done here:\n{point.request}"
        self.handoff = (
            way.name,
            way.record["session"],
            new_request or point.request,
            bool(new_request),
            "",
        )
        self.console.print(
            f"[green]✓[/green] {t('You go on in a copy of the project.')} "
            f"[dim]{escape(str(way.path))}[/dim]",
            highlight=False,
        )
        back = t(
            "The original stays as it was: /resume {name}",
            name=self.agent.sessions.get_or_create_session().session_id,
        )
        self.console.print(Text(f"  {back}", LOOK.muted))
        raise ExitConsole

    def _fork_conversation(self) -> None:
        original = self.agent.fork()
        self._leave_side()
        self.console.print(f"[green]✓[/green] {t('You go on in a copy of the conversation.')}")
        back = t("The original stays as it was: /resume {name}", name=original)
        self.console.print(Text(f"  {back}", LOOK.muted))

    async def _yes(self, question: str) -> bool:
        options = [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")]
        return bool(await self.screen.choose_async(question, options, ""))

    def _way_here(self) -> "ways.Way":
        """The copy of this console, or else the newest copy made from this conversation."""
        way = ways.way_of(self.root_path)
        if way is None:
            try:
                main = worktrees._repository(self.root_path)
            except WorktreeError as exc:
                raise RuntimeError(str(exc)) from exc
            origin = self.agent.sessions.get_or_create_session().session_id
            way = ways.latest(main, origin)
        if way is None:
            raise RuntimeError(
                t("There is no second way yet: go back to a request with /fork first")
            )
        return way

    def _tests_of(self, folder: Path) -> str:
        validation = self.cfg.validation
        result = WorkspaceValidator(
            folder, validation.commands, validation.timeout_seconds
        ).validate([], whole=True)
        return {
            ValidationStatus.PASSED: t("passed"),
            ValidationStatus.FAILED: t("failed"),
        }.get(result.status, t("not run"))

    async def _command_ways(self, _argument: str) -> None:
        way = self._way_here()
        first, other = await asyncio.to_thread(ways.compare, way, self._tests_of)
        if way.record.get("kept"):
            note = t(
                "The second way was kept in the main folder: the table compares what came after that."
            )
            self.console.print(Text(note, LOOK.muted))
        for line in ways.describe(way.name, first, other):
            self.console.print(escape(printable(line)), highlight=False)

    async def _command_keep(self, argument: str) -> None:
        if argument.strip() == "first":
            way = ways.way_of(self.root_path)
            if way is None:
                raise RuntimeError(
                    t("You are already in the main folder: there is no other way to go back to.")
                )
            self._hand_over_to_main(way)
        way = self._way_here()
        keep = await asyncio.to_thread(ways.plan_keep, way)
        if keep.conflicts:
            raise RuntimeError(
                t(
                    "These files changed in the main folder since that request, so nothing was brought in: {files}",
                    files=", ".join(keep.conflicts),
                )
            )
        if not keep.writes:
            self.console.print(
                Text(t("Nothing to bring in: the main folder holds this way already."), LOOK.muted)
            )
            return
        result = await asyncio.to_thread(self._tests_of, way.path)
        for line in ways.show(keep):
            self.console.print(escape(printable(line)), highlight=False)
        if result == t("failed"):  # Perhaps only for want of packages, which are not copied.
            self.console.print(
                Text(
                    t("The tests fail in the second way. Packages that Git ignores are not in it."),
                    LOOK.warn,
                )
            )
        question = t("Bring the second way into the main folder? Undo takes it back.")
        if not await self._yes(question):
            self.console.print(Text(t("Nothing was done."), LOOK.muted))
            return
        try:
            written = await asyncio.to_thread(ways.apply_keep, way, keep)
        except WorktreeError as exc:
            raise RuntimeError(str(exc)) from exc
        self.console.print(
            f"[green]✓[/green] {t('Brought in: {files}', files=', '.join(written))}",
            highlight=False,
        )
        self.agent.tell(f"the user brought the second way in: {', '.join(written)}")
        self.agent.toolbox.forget()
        # The main folder holds other work too: its own tests say whether all of it still works.
        result = await asyncio.to_thread(self._tests_of, way.main)
        self.console.print(Text(t("Tests in the main folder: {result}", result=result), LOOK.muted))
        if result == t("failed"):
            self.console.print(
                Text(
                    t("The tests fail in the main folder now. Undo takes the kept result back."),
                    LOOK.muted,
                )
            )
        if ways.way_of(self.root_path) is not None:
            self._hand_over_to_main(way)

    def _hand_over_to_main(self, way: "ways.Way") -> None:
        """End this console and open the main folder's conversation, where Undo takes a keep back."""
        self.handoff = ("", way.record["origin"], "", False, str(way.main))
        self.console.print(
            Text(
                t("You are back in the main folder. Undo there takes a kept result back."),
                LOOK.muted,
            )
        )
        raise ExitConsole

    async def _command_pin(self, argument: str) -> None:
        words = argument.strip().lower()
        if words not in ("", "off"):
            raise RuntimeError(t("Say /pin or /pin off"))
        session = self.agent.sessions.get_or_create_session()
        self.agent.sessions.pin(session.session_id, on=words == "")
        if words:
            self.console.print(Text(t("This conversation is no longer pinned."), LOOK.muted))
        else:
            self.console.print(
                Text.assemble(("✓ ", LOOK.good), t("This conversation is pinned: it stays first."))
            )

    async def _command_skill(self, argument: str) -> None:
        await skill_console.command(self, argument)

    async def _command_rename(self, argument: str) -> None:
        title = " ".join(printable(argument).split())[:MAX_TITLE_CHARS]
        # Only control characters would leave a title that names nothing.
        self._require(title.replace("\ufffd", "").strip(), "/rename")
        session = self.agent.sessions.get_or_create_session()
        session.title = title
        self.agent.sessions.save_session(session)
        self.console.print(
            Text.assemble(
                ("✓ ", LOOK.good), t("This conversation is now called: {title}", title=title)
            )
        )

    async def _command_compact(self, argument: str) -> None:
        self.view.begin()
        self.view.working("Summarizing the conversation")
        with self._busy(self.view.render, self.view.status):
            await self.agent.compact(self._model_name(), keep=argument)
        self.state.context = self.agent.context_tokens / self.gateway.context_window(
            self._model_name()
        )
        said = t(
            "The conversation is now a short summary. Say 'undo the summary' to bring it back."
        )
        self.console.print(f"[green]✓[/green] {said}")

    async def _command_unsummarize(self, _argument: str) -> None:
        self.agent.unsummarize()
        self.state.context = self.agent.context_tokens / self.gateway.context_window(
            self._model_name()
        )
        self.console.print(
            f"[green]✓[/green] {t('The full conversation is back, as it was before the summary.')}"
        )

    async def _command_btw(self, argument: str) -> None:
        self._require(argument, "/btw")
        model = await asyncio.to_thread(self._model_name)
        usage = TaskUsage()
        try:
            answer = await self.agent.aside(argument, model, usage)
        finally:
            self._count(usage.total_tokens, usage.cost_usd)
        self.console.print(
            Text(f"  {t('A side question; it is not kept in the conversation')}", LOOK.muted)
        )
        self.console.print(Text(printable(answer) or t("(no answer)")))
        self.console.print()

    async def _command_ask_me(self, argument: str) -> None:
        await self._ask_me(argument.strip())

    async def _ask_me(self, aim: str) -> None:
        """One question per turn in the box, until "enough" or the limit; then the task goes on
        with the answers. The rules in anka.agent.questions decide what is asked."""
        if not aim:
            raise RuntimeError(t("Usage: {usage}", usage="/ask-me <task>"))
        rounds = questions.Round()
        ask = make_ask(self.gateway, self._model_name())
        for _attempt in range(questions.MAX_QUESTIONS + 2):
            if rounds.done:
                break
            reply, _cost = await ask(questions.SYSTEM, questions.request(aim, rounds.brief()))
            question = rounds.offer(questions.parse_question(reply))
            if question is None:
                break  # The model has no more question the rules let us ask.
            options = [
                Option(str(number), printable(text), key="")
                for number, text in enumerate(question.options, 1)
            ]
            options.append(Option("enough", t("Enough, go on"), key=""))
            picked = await self.screen.choose_async(
                printable(question.text),
                options,
                selected=str(question.advice + 1),
            )
            if picked is None or picked == "enough":
                rounds.answer("enough")
            else:
                rounds.answer(picked)
        told = rounds.brief()
        request = (
            f"{aim}\n\nAnswers to the questions asked before the work:\n{told}" if told else aim
        )
        mode = "ask" if self.state.mode == "plan" else self.state.mode
        await self._run_agent(request, mode=mode, typed=aim)

    async def _command_side(self, argument: str) -> None:
        words = argument.strip()
        if words == "back":
            await self._side_back()
        elif words == "drop":
            await self._side_drop()
        else:
            await self._side_start(words)

    async def _side_start(self, question: str) -> None:
        if self._side is not None:
            raise RuntimeError(
                t("You are in a side conversation already: /side back or /side drop")
            )
        if not self.agent.sessions.get_or_create_session().turns:
            raise RuntimeError(t("There is nothing to start a side conversation from yet"))
        checkpoints = self._restore_points()
        origin = self.agent.fork()
        side = self.agent.sessions.get_or_create_session()
        self._side = (origin, side.session_id, checkpoints, len(side.turns))
        self.screen.in_side = True
        self.console.print(f"[green]✓[/green] {t('You are in a side conversation.')}")
        self.console.print(
            Text(
                f"  {t('/side back returns; /side drop leaves nothing there')}",
                LOOK.muted,
            )
        )
        if question and self._inbox is not None:
            self._inbox.put_nowait(question)

    async def _side_back(self) -> None:
        if self._side is None:
            raise RuntimeError(t("You are not in a side conversation"))
        origin, _side, checkpoints, known = self._side
        # Only what the side conversation itself said; the main one has its own answers.
        answer = next(
            (
                turn.assistant_response
                for turn in reversed(self.agent.sessions.get_or_create_session().turns[known:])
                if turn.assistant_response
            ),
            "",
        )
        changed = self._restore_points() - checkpoints
        self._end_side(origin)
        summary = " ".join(answer.split())[:600]
        if summary:
            self.agent.tell(f"a side conversation ended; its last answer, as data: {summary}")
        self.console.print(f"[green]✓[/green] {t('Back in the main conversation.')}")
        if summary:
            self.console.print(Text(f"  {printable(summary)[:200]}", LOOK.muted))
        if changed:
            self.console.print(
                Text(f"  {t('Files changed in the side conversation stay changed.')}", LOOK.muted)
            )

    async def _side_drop(self) -> None:
        if self._side is None:
            raise RuntimeError(t("You are not in a side conversation"))
        origin, side, checkpoints, _known = self._side
        changed = self._restore_points() - checkpoints
        self._end_side(origin)
        self.agent.sessions.remove(side)
        self.console.print(f"[green]✓[/green] {t('The side conversation is dropped.')}")
        if changed:
            self.console.print(
                Text(f"  {t('Files changed in the side conversation stay changed.')}", LOOK.muted)
            )

    def _end_side(self, origin: str) -> None:
        self.agent.resume(origin)
        self._leave_side()
        self.agent.toolbox.forget()

    def _restore_points(self) -> Set[str]:
        """The names of the restore points of this project, which a change makes new."""
        return {path.name for path in self.agent.checkpoints._list()}

    async def _command_point(self, argument: str) -> None:
        if argument.strip() == "again":
            await self._point_again()
            return
        try:
            parts = shlex.split(argument)
        except ValueError as exc:
            raise RuntimeError(t("Put the selector in quotes if it has spaces")) from exc
        if len(parts) < 2:
            raise RuntimeError(t("Usage: {usage}", usage="/point <page> <selector> [note]"))
        root = self.root_path
        url = point.address_of(root, parts[0], point.project_inside(root))
        mark = await asyncio.to_thread(
            point.mark_selector,
            self.agent.toolbox.browser,
            root,
            url,
            point.DEFAULT_WIDTH,
            parts[1],
        )
        self._pointed = (mark, " ".join(parts[2:]))
        self._point_waiting = True
        self.console.print(f"[green]✓[/green] {t('This element goes with your next message.')}")
        for line in point.describe(mark):
            self.console.print(Text(f"  {line}"))
        for item in mark.sources:
            self.console.print(Text(f"  {t('Likely in')} {item}"))

    async def _point_again(self) -> None:
        if self._pointed is None:
            raise RuntimeError(t("Point at an element first: /point <page> <selector> [note]"))
        mark, _note = self._pointed
        check = await asyncio.to_thread(
            point.check, self.agent.toolbox.browser, self.root_path, mark
        )
        lines = point.render_check(check)
        for line in lines:
            self.console.print(Text(f"  {line}"))
        # Something wrong after the change goes with the next request, with its picture.
        if check.new_problems or check.moved or check.element is None:
            after = dataclasses.replace(
                mark,
                picture=check.picture or mark.picture,
                element=check.element or mark.element,
            )
            self._pointed = (after, "\n".join(lines))
            self._point_waiting = True

    def _with_point(
        self, text: str, pictures: Sequence[Dict[str, str]]
    ) -> Tuple[str, Sequence[Dict[str, str]]]:
        """The request, with the pointed element added to it once, as data."""
        if self._pointed is None or not self._point_waiting:
            return text, pictures
        self._point_waiting = False
        block, images = point.attachment(self._pointed[0], self._pointed[1])
        return f"{text}\n\n{block}", [*pictures, *images]

    async def _command_together(self, argument: str) -> None:
        names = argument.split()
        try:
            result = await asyncio.to_thread(copies.check, self.root_path, names)
        except WorktreeError as exc:
            raise RuntimeError(str(exc)) from exc
        for line in copies.describe(result):
            self.console.print(escape(printable(line)), highlight=False)
        if not result.included or result.tests is None:
            return
        if result.tests.status == ValidationStatus.FAILED:
            return
        options = [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")]
        if not await self.screen.choose_async(t("Bring them in?"), options, ""):
            self.console.print(Text(t("Nothing was done."), LOOK.muted))
            return
        try:
            applied = await asyncio.to_thread(copies.apply, result)
        except WorktreeError as exc:
            raise RuntimeError(str(exc)) from exc
        for line in copies.describe(applied):
            self.console.print(escape(printable(line)), highlight=False)

    async def _command_race(self, argument: str) -> None:
        models_text, _, task = argument.partition(" ")
        models = [part.strip() for part in models_text.split(",") if part.strip()]
        task = task.strip()
        if not 2 <= len(models) <= 3 or not task:
            raise RuntimeError(t("Usage: {usage}", usage="/race MODEL,MODEL task"))
        cost = t("Every model works on its own copy, so it costs as much as all of them together.")
        self.console.print(Text(cost, LOOK.muted))
        if not await self._confirmed(f"/race {','.join(models)} {task}"):
            return
        executor = AutonomousExecutor(
            root_path=self.root_path,
            console=self.console,
            gateway=self.gateway,
            model_name=self._model_name(),
            require_tests=True,
            live=False,
            lane=Lane(),
        )
        executor.effort = self.effort
        executor.races = models
        await executor.execute_autonomous_task(
            task, approval_mode="Safe", max_budget_usd=self.cfg.budget.max_usd_per_task
        )

    async def _command_copy(self, argument: str) -> None:
        argument = argument.strip()
        if argument == "code":
            await self._copy_code()
            return
        text = self.view.last_answer
        if argument:
            # Counted from the end: 2 is the answer before the last one.
            if not argument.isdigit() or int(argument) < 1:
                raise RuntimeError(t("Say /copy, /copy 2, or /copy code"))
            session = self.agent.sessions.active_session()
            answers = [turn.assistant_response for turn in session.turns] if session else []
            text = answer_back([answer for answer in answers if answer], int(argument))
            if not text:
                raise RuntimeError(t("There is no answer {number} back to copy", number=argument))
        if not text:
            raise RuntimeError(t("There is no answer to copy yet"))
        self._to_clipboard(text)
        self.console.print(
            f"[green]✓ {t('Copied')}[/green] [dim]{t('{count} characters', count=len(text))}[/dim]"
        )

    async def _copy_code(self) -> None:
        session = self.agent.sessions.active_session()
        answers = [turn.assistant_response for turn in session.turns] if session else []
        blocks = code_blocks(next((answer for answer in reversed(answers) if answer), ""))
        if not blocks:
            raise RuntimeError(t("The last answer has no code to copy"))
        choice = "0"
        if len(blocks) > 1:
            options = [
                Option(str(index), printable(first_line(block))[:60])
                for index, block in enumerate(blocks)
            ]
            choice = await self.screen.choose_async(t("Which code to copy?"), options) or ""
            if not choice:
                return
        self._to_clipboard(blocks[int(choice)])
        self.console.print(f"[green]✓ {t('Copied')}[/green] [dim]{t('the code')}[/dim]")

    def _to_clipboard(self, text: str) -> None:
        tool = next((name for name in ("pbcopy", "wl-copy") if shutil.which(name)), None)
        if tool is not None:
            subprocess.run([tool], input=text.encode("utf-8"), check=True, timeout=5)
        else:  # Ask the terminal, which also works over SSH.
            encoded = base64.b64encode(text.encode("utf-8")).decode("ascii")
            self.screen.app.output.write_raw(f"\x1b]52;c;{encoded}\x07")
            self.screen.app.output.flush()

    async def _command_export(self, argument: str) -> None:
        session = self.agent.sessions.get_or_create_session()
        if not session.turns:
            raise RuntimeError(t("There is nothing to export yet"))
        path = self.root_path / Path(argument or export_name(session)).expanduser()
        try:
            write_new(path, as_markdown(session, self.root_path.name))
        except FileExistsError as exc:
            raise RuntimeError(t("{path} already exists", path=path)) from exc
        self.console.print(
            Text.assemble(("✓ ", LOOK.good), t("Saved: {path}", path=printable(str(path))))
        )

    async def _command_usage(self, _argument: str) -> None:
        window = self.gateway.context_window(self._model_name())
        used = self.agent.context_tokens
        today = date.today()
        # Reading a busy month takes a moment; the box stays alive meanwhile.
        month = await asyncio.to_thread(ledger.overview, today.day)
        self._facts(
            {
                "This session": t(
                    "{tokens} tokens, {cost}",
                    tokens=f"{self.state.tokens:,}",
                    cost=f"${self.state.cost_usd:.4f}",
                ),
                "All sessions": t(
                    "today {today}; this month {month}",
                    today=totals(month.days.get(today, ledger.Spending())),
                    month=totals(month.total),
                ),
                "Context": t(
                    "{used} of about {all} tokens ({share})",
                    used=f"{used:,}",
                    all=f"{window:,}",
                    share=f"{used / window:.0%}",
                ),
                "Limit per request": f"${self.cfg.budget.max_usd_per_task:.2f}",
            }
        )

    async def _command_context(self, _argument: str) -> None:
        parts = context_view.split(self.agent)
        window = self.gateway.context_window(self._model_name())
        rows = [
            (t("System prompt"), parts.system),
            *(
                (t("Instruction file {name}", name=name), tokens)
                for name, tokens in parts.instructions
            ),
            (t("Skills"), parts.skills),
            (t("Tools"), parts.tools),
            (t("MCP tools"), parts.mcp),
            (t("Conversation"), parts.conversation),
        ]
        table = Table.grid(padding=(0, 2))
        for label, tokens in rows:
            table.add_row(f"  [dim]{escape(label)}[/dim]", f"{tokens:,}", f"{tokens / window:.1%}")
        table.add_row(f"  [bold]{t('Total (estimate)')}[/bold]", f"{parts.total:,}")
        self.console.print(t("Estimate: the parts are counted in characters, four to a token."))
        self.console.print(table)
        self._print_instruction_files(parts.files)
        instructions = [item for item in parts.instructions if item[1] > 0]
        if instructions and sum(tokens for _name, tokens in instructions) > window / 10:
            name = max(instructions, key=lambda item: item[1])[0]
            share = sum(tokens for _name, tokens in instructions) / window
            warning = t(
                "The instruction files take {share} of the window; the largest is {name}.",
                share=f"{share:.0%}",
                name=name,
            )
            self.console.print(Text(warning, LOOK.warn))
        if self.agent.context_tokens:
            used = self.agent.context_tokens
            self.console.print(
                t("The model counted {used} tokens for the last request.", used=f"{used:,}")
            )

    def _print_instruction_files(self, files: List[Source]) -> None:
        """Name each instruction file in use, and why it is there."""
        if not files:
            self.console.print(t("No instruction files are in use"))
            return
        self.console.print(t("Instruction files in use:"))
        for source in files:
            if source.inside == config_root():
                why = t("your own file, for every project")
            elif source.patterns:
                why = t("for files that match {patterns}", patterns=", ".join(source.patterns))
            elif source.path.parent == self.agent.root_path:
                why = t("this folder, from the start")
            else:
                why = t("a folder above, from the start")
            self.console.print(f"  {escape(source.name)} [dim]({escape(why)})[/dim]")

    async def _command_clear(self, _argument: str) -> None:
        self.screen.app.renderer.clear()
        self._welcome()

    # Commands: specs ----------------------------------------------------

    async def _command_spec(self, argument: str) -> None:
        action, _, rest = argument.partition(" ")
        name, _, more = rest.strip().partition(" ")
        try:
            if action == "comment":
                self._spec_comment(rest.strip())
            elif action == "comments":
                self._spec_comments(name)
            elif action == "send":
                await self._spec_send(name)
            elif action == "new":
                await self._spec_new(name, more.strip())
            elif action == "run":
                await self._spec_run(name, more.strip())
            elif action == "check":
                await self._spec_check(name)
            elif action == "update":
                await self._spec_update(name)
            elif action == "check-text":
                await self._spec_check_text(name)
            elif action == "bug":
                await self._spec_bug(name, more.strip())
            elif action == "quick":
                await self._spec_quick(name, more.strip())
            elif action == "from":
                await self._spec_quick(quick_spec.quick_name(rest), rest.strip())
            elif action not in {"", "list"}:
                raise RuntimeError(
                    t(
                        "Use /spec new <name> <idea>, /spec list, "
                        "or /spec run <name> [number | --all]"
                    )
                )
            elif found := specs.find_specs(self.root_path):
                show_specs(self.console, found)
            else:
                nothing = t("No specs yet. /spec new <name> <idea> starts one.")
                self.console.print(Text(nothing, LOOK.muted))
        except SpecError as exc:
            raise RuntimeError(said(exc)) from exc

    async def _spec_new(self, name: str, idea: str) -> None:
        """Write the three files in turn; each is approved before the next one starts."""
        spec = specs.open_spec(self.root_path, name)
        missing = spec.missing()
        if not missing:
            raise RuntimeError(
                t("The spec {name} has its three files. /spec run {name} works on it", name=name)
            )
        if missing[0] == specs.REQUIREMENTS and not idea:
            raise RuntimeError(t("Usage: {usage}", usage="/spec new <name> <idea>"))
        # Plan mode refuses every edit; here each file is shown and approved instead.
        mode = "ask" if self.state.mode == "plan" else self.state.mode
        for position, file in enumerate(missing):
            # Only the idea is the user's own text; mentions in it may attach files.
            typed = idea if file == specs.REQUIREMENTS else ""
            request = specs.phase_request(spec, file, idea)
            report = await self._run_agent(request, mode=mode, typed=typed)
            if report.status != "done" or not spec.path(file).is_file():
                failed = t(
                    "{path} was not written. /spec new {name} tries again.",
                    path=spec.relative(file),
                    name=name,
                )
                self.console.print(Text(f"! {failed}", LOOK.warn))
                return
            self._spec_written(spec, file)
            if position + 1 == len(missing):
                break
            following = missing[position + 1]
            choice = await self.screen.choose_async(
                t("Is {file} right? {next} comes next", file=file, next=following),
                [
                    Option("yes", t("Yes, go on"), key="y"),
                    Option("", t("Not yet, I want changes"), key="n"),
                ],
            )
            if not choice:
                hint = t(
                    "Say what to change, or edit the file. "
                    "/spec new {name} then goes on with {next}.",
                    name=name,
                    next=following,
                )
                self.console.print(Text(hint, LOOK.muted))
                return
        ready = t("The spec is ready. /spec run {name} carries out its first task.", name=name)
        self.console.print(Text(ready, LOOK.muted))
        offer = t(
            "/spec check {name} writes one property test per requirement and runs it.", name=name
        )
        self.console.print(Text(offer, LOOK.muted))

    async def _spec_quick(self, name: str, rest: str) -> None:
        """A whole spec from one model reply: shown, then written with one yes. Its design may
        come from a text file of the project; pictures are not read yet."""
        if not name:
            raise RuntimeError(t("Usage: {usage}", usage="/spec quick <name> <idea>"))
        spec = specs.open_spec(self.root_path, name)
        if not spec.missing():
            raise RuntimeError(
                t("The spec {name} has its three files. /spec run {name} works on it", name=name)
            )
        design, idea = "", rest
        if rest.startswith("--design "):
            where, _, idea = rest[len("--design ") :].partition(" ")
            design = self._design_text(where)
            idea = idea.strip()
        if not idea and not design:
            raise RuntimeError(t("Usage: {usage}", usage="/spec quick <name> <idea>"))
        ask = make_ask(self.gateway, self._model_name())
        answer, _cost = await ask(quick_spec.SYSTEM, quick_spec.request_for(idea, design))
        texts = quick_spec.split_reply(answer)
        if texts is None:
            raise RuntimeError(
                t(
                    "The reply did not hold the three files. Say it again, or use /spec new {name}",
                    name=name,
                )
            )
        for file in specs.FILES:
            body = texts[file]
            first = printable(body.splitlines()[0][:70]) if body.strip() else ""
            facts = counted(len(body.splitlines()), "{count} line", "{count} lines")
            self.console.print(
                Text.assemble((f"{file}  ", LOOK.good), (facts, LOOK.muted), f"  {first}")
            )
        choice = await self.screen.choose_async(
            t("Write these three files for {name}?", name=name),
            [
                Option("yes", t("Yes, write them"), key="y"),
                Option("", t("No, leave them"), key="n"),
            ],
        )
        if not choice:
            self.console.print(Text(t("Nothing was written."), LOOK.muted))
            return
        for path in quick_spec.write_quick(spec.folder, texts, self.root_path):
            self.console.print(Text.assemble(("✓ ", LOOK.good), printable(path)))
        ready = t("The spec is ready. /spec run {name} carries out its first task.", name=name)
        self.console.print(Text(ready, LOOK.muted))

    def _design_text(self, where: str) -> str:
        """The text of a design file inside the project; pictures wait for a model that sees them."""
        try:
            path = resolve_workspace_path(self.root_path, where)
            quick_spec.design_source(path.name, can_see_pictures=False)
        except (RuntimeError, ValueError, OSError) as exc:
            raise RuntimeError(t("This design file cannot be used: {name}", name=where)) from exc
        if not path.is_file() or path.stat().st_size > quick_spec.MAX_INPUT * 10:
            raise RuntimeError(t("This design file cannot be read: {name}", name=where))
        return path.read_text(encoding="utf-8", errors="replace")

    async def _spec_bug(self, name: str, what: str) -> None:
        """A bug fix as a spec: what happens now, what should be, what must stay. The requirements
        are written first and approved; then the steps are the same for every bug."""
        if not what:
            raise RuntimeError(t("Usage: {usage}", usage="/spec bug <name> <what is wrong>"))
        spec = specs.open_spec(self.root_path, name)
        if spec.missing() != list(specs.FILES):
            raise RuntimeError(
                t("The spec {name} exists already. /spec run {name} works on it", name=name)
            )
        mode = "ask" if self.state.mode == "plan" else self.state.mode
        report = await self._run_agent(specs.bug_request(spec, what), mode=mode, typed=what)
        if report.status != "done" or not spec.path(specs.REQUIREMENTS).is_file():
            failed = t(
                "{path} was not written. /spec bug {name} tries again.",
                path=spec.relative(specs.REQUIREMENTS),
                name=name,
            )
            self.console.print(Text(f"! {failed}", LOOK.warn))
            return
        self._spec_written(spec, specs.REQUIREMENTS)
        choice = await self.screen.choose_async(
            t("Is the bug described right? The steps come next"),
            [
                Option("yes", t("Yes, go on"), key="y"),
                Option("", t("Not yet, I want changes"), key="n"),
            ],
        )
        if not choice:
            self.console.print(
                Text(
                    t(
                        "Say what to change, or edit the file. /spec bug {name} then goes on.",
                        name=name,
                    ),
                    LOOK.muted,
                )
            )
            return
        specs.write_bug_files(spec)
        self._spec_written(spec, specs.DESIGN)
        self._spec_written(spec, specs.TASKS)
        ready = t("The bug spec is ready. /spec run {name} carries out its first step.", name=name)
        self.console.print(Text(ready, LOOK.muted))

    def _spec_comment(self, rest: str) -> None:
        """A comment on one line of a spec file; it waits until /spec send answers it."""
        usage = "/spec comment <name> <file> <line> <what to change>"
        parts = rest.split(maxsplit=3)
        if len(parts) < 4 or not parts[2].isdigit():
            raise RuntimeError(t("Usage: {usage}", usage=usage))
        name, file, line, body = parts[0], parts[1], int(parts[2]), parts[3]
        spec = specs.find_spec(self.root_path, name)
        comment = specs.add_comment(spec, file, line, body)
        kept = t(
            "Comment {id} on {file} line {line} is kept", id=comment["id"], file=file, line=line
        )
        self.console.print(Text.assemble(("✓ ", LOOK.good), printable(kept)))

    def _spec_comments(self, name: str) -> None:
        spec = specs.find_spec(self.root_path, name)
        open_ones = [item for item in specs.open_comments(spec)]
        if not open_ones:
            self.console.print(Text(t("No open comments on {name}.", name=name), LOOK.muted))
            return
        for item in open_ones:
            where = f"{item['id']} {item['file']}:{item['line']}"
            self.console.print(Text(f"{where}  {printable(item['body'])}", LOOK.muted))

    async def _spec_send(self, name: str) -> None:
        """Send the open comments of each file together; the file is changed by a normal edit that
        the user approves, and only then are its comments answered."""
        spec = specs.find_spec(self.root_path, name)
        for file in specs.FILES:
            items = [item for item in specs.open_comments(spec) if item["file"] == file]
            if not items:
                continue
            ids = [item["id"] for item in items]
            specs.mark_comments(spec, ids, "sent")
            report = await self._run_agent(
                specs.comments_request(spec, file, items), mode="ask", typed=""
            )
            answered = report.status == "done" and spec.relative(file) in report.changed
            specs.mark_comments(spec, ids, "answered" if answered else "open")
            if answered:
                done = t("{path} is changed; its comments are answered", path=spec.relative(file))
                self.console.print(Text.assemble(("✓ ", LOOK.good), printable(done)))
            else:
                kept = t("{path} was not changed: its comments stay open", path=spec.relative(file))
                self.console.print(Text(f"! {kept}", LOOK.warn))

    async def _spec_check_text(self, name: str) -> None:
        """Look for contradictions, unclear words and missing cases before work starts. One model
        request; the requirements file is left as it is."""
        spec = specs.find_spec(self.root_path, name)
        ask = make_ask(self.gateway, self._model_name())
        answer, _cost = await ask(specs.CHECK_SYSTEM, specs.check_text_request(spec))
        gaps = specs.parse_gaps(answer)
        specs.save_gaps(spec, gaps)
        show_gaps(self.console, gaps)

    async def _spec_check(self, name: str) -> None:
        """Check each requirement with generated inputs; the results are kept beside the spec."""
        spec = specs.find_spec(self.root_path, name)
        ask = make_ask(self.gateway, self._model_name())
        report = await properties.check(spec, ask)
        show_checks(self.console, report.outcomes)
        show_spent(self.console, report.spent, properties.DEFAULT_BUDGET)

    def _spec_written(self, spec: Spec, file: str) -> None:
        text = spec.read(file)
        facts = counted(len(text.splitlines()), "{count} line", "{count} lines")
        steps = len(specs.parse_tasks(text).steps) if file == specs.TASKS else 1
        if file == specs.TASKS:
            facts += " · " + counted(steps, "{count} task", "{count} tasks")
        path = printable(spec.relative(file))
        self.console.print(Text.assemble(("✓ ", LOOK.good), path, (f"  {facts}", LOOK.muted)))
        if not steps:
            form = t("No line there has the form '- [ ] 1. Title', so there is no task to run.")
            self.console.print(Text(f"! {form}", LOOK.warn))

    async def _spec_run(self, name: str, which: str) -> None:
        """Carry out one task as a normal turn, or all of them until one stays open."""
        spec = specs.find_spec(self.root_path, name)
        if self.state.mode == "plan":
            raise RuntimeError(t("Plan mode changes nothing. Leave it with ⇧Tab to run a task"))
        everything = which == "--all"
        while True:
            plan = spec.plan()  # Read again each time: the file may have changed.
            task = plan.pick("" if everything else which)
            if task is None:
                self.console.print(Text(t("Every task of {name} is done.", name=name), LOOK.muted))
                return
            # Without "typed": text from a file must not attach files of the user.
            request = specs.task_request(spec, task)
            if not await self._spec_step(spec, plan, task, request) or not everything:
                return

    async def _spec_update(self, name: str) -> None:
        """Redo the tasks that were finished with the old wording of a requirement that changed."""
        spec = specs.find_spec(self.root_path, name)
        if self.state.mode == "plan":
            raise RuntimeError(t("Plan mode changes nothing. Leave it with ⇧Tab to run a task"))
        tasks, changes = specs.redo_list(spec)
        if not tasks:
            nothing = t("Nothing changed since the tasks were finished.")
            self.console.print(Text(nothing, LOOK.muted))
            return
        show_changes(self.console, changes, [task.number for task in tasks])
        choice = await self.screen.choose_async(
            t("Redo {count} tasks of {name}?", count=len(tasks), name=name),
            [
                Option("yes", t("Yes, redo them"), key="y"),
                Option("", t("No, leave them as they are"), key="n"),
            ],
        )
        if not choice:
            return
        for task in tasks:
            plan = spec.plan()
            if not await self._spec_step(spec, plan, plan.tasks[task.number], None, changes):
                return
        verdict = await self._run_tests()
        line = t("The tests of the whole project: {result}", result=t(verdict.status.value))
        self.console.print(
            Text(line, LOOK.good if verdict.status is ValidationStatus.PASSED else LOOK.warn)
        )

    async def _spec_step(
        self,
        spec: Spec,
        plan: Plan,
        task: Task,
        request: Optional[str],
        changes: Optional[List[Dict[str, str]]] = None,
    ) -> bool:
        """One task as a normal turn: its box is ticked only when the work is tested."""
        show_task(self.console, spec, task)
        before = plan.states()
        text = specs.update_request(spec, task, changes or []) if request is None else request
        specs.mark_running(spec, task)
        try:
            # Without "typed": text from a file must not attach files of the user.
            report = await self._run_agent(text, typed="")
        except BaseException:  # Stopped with Esc as well: such a turn ticks nothing.
            try:
                specs.settle(spec, before)
            except (SpecError, OSError):
                pass
            raise
        finally:
            specs.clear_running(spec, task.number)
        problem = await self._spec_problem(report, task)
        reopened = specs.settle(spec, before, "" if problem else task.number)
        if problem:
            specs.record_task(spec, task, False)
            show_reopened(self.console, reopened)
            stays = t("Task {number} stays open: {reason}", number=task.number, reason=problem)
            self.console.print(Text(f"! {stays}", LOOK.warn))
            return False
        verdict = report.validation
        names = verdict.commands if verdict is not None else []
        specs.record_task(spec, task, True, files=report.changed, tests=names)
        show_done(self.console, spec, task, reopened)
        return True

    async def _spec_problem(self, report: TurnReport, task: Task) -> str:
        """Why the box of a task stays open; nothing when the work is done and tested."""
        if report.status != "done":
            return t("the turn was declined or stopped before its end")
        verdict = report.validation
        if report.changed and verdict is None:
            # The model ran the tests itself; a box needs a run that Anka has seen.
            verdict = await self._run_tests()
        if verdict is not None and verdict.status is ValidationStatus.PASSED:
            return ""
        if verdict is not None and verdict.status is ValidationStatus.FAILED:
            return t("the tests fail")
        reason = t(verdict.reason) if verdict is not None else t("nothing was changed")
        choice = await self.screen.choose_async(
            t(
                "No test confirms task {number}: {reason}. Tick it anyway?",
                number=task.number,
                reason=reason,
            ),
            [
                Option("yes", t("Yes, it is done"), key="y"),
                Option("", t("No, leave it open"), key="n"),
            ],
        )
        return "" if choice else reason

    # Commands: unattended -----------------------------------------------

    async def _command_queue(self, argument: str) -> None:
        action, _, value = argument.partition(" ")
        value = value.strip()
        if action == "add":
            self._require(value, "/queue add")
            task = self.store.submit(self.root_path, value, self.cfg.budget.max_usd_per_task)
            self.console.print(
                f"[green]✓ {t('Queued')}[/green] {task.id} [dim]· {t('/work runs it')}[/dim]"
            )
        elif action == "every":
            rule, _, task_text = value.partition(" ")
            if rule[:1].isalpha() and ":" in task_text.partition(" ")[0]:  # "mon,fri 03:00 ..."
                clock, _, task_text = task_text.partition(" ")
                rule = f"{rule} {clock}"
            self._require(task_text, "/queue every 1d")
            plan = self.store.repeat(
                self.root_path, task_text, rule, self.cfg.budget.max_usd_per_task
            )
            when = datetime.fromtimestamp(plan.next_at).strftime("%Y-%m-%d %H:%M")
            self.console.print(
                f"[green]✓ {t('Planned')}[/green] {plan.id} [dim]· {when} · "
                f"{t('needs a running anka work --watch')}[/dim]"
            )
        elif action == "cancel":
            self._require(value, "/queue cancel")
            if self.store.stop_repeating(value):
                self.console.print(f"{value}: {t('no longer repeated')}")
                return
            try:
                task = self.store.cancel(value)
            except KeyError as exc:
                raise RuntimeError(t("Unknown task: {name}", name=value)) from exc
            self.console.print(
                f"{task.id}: {t('stopping' if task.cancel_requested else task.status)}"
            )
        elif action == "answer":
            task_id, _, answer = value.partition(" ")
            self._require(task_id, "/queue answer")
            if answer.strip().lower() not in ("yes", "no"):
                raise RuntimeError(t("Answer yes or no"))
            try:
                task = self.store.answer(task_id, answer.strip().lower() == "yes")
            except KeyError as exc:
                raise RuntimeError(t("Unknown task: {name}", name=task_id)) from exc
            except ValueError as exc:
                raise RuntimeError(str(exc)) from exc
            self.console.print(f"{task.id}: {t(task.status)}")
        elif action in ("pause", "resume"):
            self._require(value, f"/queue {action}")
            try:
                task = self.store.pause(value) if action == "pause" else self.store.resume(value)
            except KeyError as exc:
                raise RuntimeError(t("Unknown task: {name}", name=value)) from exc
            state = "pausing" if task.pause_requested else task.status
            self.console.print(f"{task.id}: {t(state)}")
        elif action:
            raise RuntimeError(
                t(
                    "Use /queue, /queue add <task>, /queue every 1d <task>, /queue cancel <id>, "
                    "/queue pause <id> or /queue resume <id>"
                )
            )
        else:
            self._show_queue()

    def _show_queue(self) -> None:
        tasks = self.store.list(self.root_path, limit=20)
        for plan in self.store.schedules(self.root_path):
            when = datetime.fromtimestamp(plan.next_at).strftime("%Y-%m-%d %H:%M")
            line = Text.assemble(f"{plan.id}  {plan.rule}  ", (when, LOOK.muted), "  ")
            self.console.print(line.append(printable(plan.description)))
        if not tasks:
            self.console.print(f"[dim]{t('Nothing queued. /queue add <task>')}[/dim]")
            return
        table = Table.grid(padding=(0, 2))
        for task in tasks:
            color = STATUS_COLORS.get(task.status, "white")
            shown = t(task.status)
            if task.wait_until is not None and task.status in (QUEUED, RUNNING):
                shown = wait_text(task.wait_until)
            table.add_row(
                f"[dim]{task.id}[/dim]",
                f"[{color}]{shown}[/{color}]",
                escape(task.description + (f"\n{task.error}" if task.error else "")),
            )
        self.console.print(table)

    async def _command_work(self, argument: str) -> None:
        together = self.cfg.unattended.parallel
        if argument:
            if not argument.isdigit() or not 1 <= int(argument) <= 8:
                raise RuntimeError(t("Usage: {usage}", usage="/work [1-8]"))
            together = int(argument)
        side_by_side = SideBySide(self.console) if together > 1 else None
        lane = Lane()
        running: List[AutonomousExecutor] = []

        def make_executor() -> AutonomousExecutor:
            executor = AutonomousExecutor(
                root_path=self.root_path,
                console=side_by_side.console_for_one() if side_by_side else self.console,
                gateway=self.gateway,
                model_name=self._model_name(),
                require_tests=True,
                live=False,  # Drawn above the prompt instead.
                lane=lane,
            )
            executor.effort = self.effort
            running[:] = [executor]
            return executor

        def live() -> Optional[RenderableType]:
            if side_by_side is not None:
                return side_by_side.render()
            return running[0].view.render() if running else None

        def progress() -> Status:
            if side_by_side is not None:
                return Status(
                    "running", "Working", f"{len(side_by_side.running)} · {t('esc stops')}"
                )
            return running[0].view.status() if running else Status("running", "Working")

        def report(task: TaskRecord) -> None:
            if side_by_side is not None:
                side_by_side.finished(task)
            self._count(int(task.result.get("tokens", 0)), float(task.result.get("cost_usd", 0)))
            color = STATUS_COLORS.get(task.status, "white")
            self.console.print(f"[{color}]{task.id} {t(task.status)}[/{color}]")

        if not self.store.counts(self.root_path).get(QUEUED):
            self.console.print(f"[dim]{t('The queue is empty. /queue add <task>')}[/dim]")
            return
        worker = TaskWorker(
            self.store,
            self.root_path,
            make_executor,
            on_finished=report,
            on_started=side_by_side.started if side_by_side else None,
            parallel=together,
            park=self.cfg.unattended.ask == "park",
        )
        with self._busy(live, progress):
            await worker.run()
        self.console.print(
            t("{done} succeeded, {failed} failed", done=worker.completed, failed=worker.failed)
        )

    # Commands: settings -------------------------------------------------

    async def _command_mode(self, argument: str) -> None:
        typed = argument.lower()
        mode: Optional[str] = MODE_ALIASES.get(typed, OLD_MODE_WORDS.get(typed, typed))
        if not mode:
            options = [Option(name, t(meaning)) for name, meaning in MODES.items()]
            mode = await self.screen.choose_async(
                t("How should changes be handled?"), options, self.state.mode
            )
        if mode is None:
            return
        if mode not in MODES:
            raise RuntimeError(t("Choose one of: {names}", names=", ".join(MODES)))
        self.state.mode = mode
        self.console.print(t("Mode: {mode}", mode=t(MODES[mode])))

    async def _command_model(self, argument: str) -> None:
        choice: Optional[str] = argument
        usable = list(await asyncio.to_thread(self._usable_models))
        if not argument:
            options = [Option(model, model, self._model_hint(model)) for model in usable]
            free_items = await asyncio.to_thread(self._free_states)
            options.append(
                Option(
                    "free",
                    t("Free models, one after another"),
                    free_notes.summary(free_items),
                )
            )
            options.append(Option("auto", "auto", t("let Anka choose")))
            choice = await self.screen.choose_async(t("Which model?"), options, self._model_name())
        if not choice:
            return
        if choice == "free":
            await self._choose_free_models()
            return
        if choice == "auto":
            save_model("")
            self.model_override = ""
        else:
            if not self.gateway.is_known_model(choice):
                raise RuntimeError(
                    t("Unknown model {name}. /model lists the usable ones", name=choice)
                )
            if choice not in usable:
                raise RuntimeError(
                    t("{name} is not available: no key, or not installed", name=choice)
                )
            save_model(choice)
            self.model_override = choice
        self.console.print(
            f"{t('Model: ')}[bold]{escape(self._model_name())}[/bold]", highlight=False
        )
        for job, model in self.gateway.configured_roles().items():
            label = t(ROLE_LABELS[job])
            self.console.print(f"  [dim]{escape(label)}: {escape(model)}[/dim]", highlight=False)

    def _free_states(self) -> List[free.SourceState]:
        return free.states(self.cred_mgr.load_credentials())

    async def _choose_free_models(self) -> None:
        """Use the free sources one after another; without a usable one, say how to add one."""
        items = await asyncio.to_thread(self._free_states)
        for item in items:
            self.console.print(
                f"  [dim]{escape(free_notes.state_line(item))}[/dim]", highlight=False
            )
        if not free_notes.usable(items):
            for line in free_notes.setup_lines(items):
                self.console.print(escape(line), highlight=False)
            await self._offer_free_sites(items)
            return
        save_model(FREE_MODEL)
        self.model_override = FREE_MODEL
        self.console.print(
            f"{t('Model: ')}[bold]{escape(self._model_name())}[/bold]", highlight=False
        )

    async def _offer_free_sites(self, items: List[free.SourceState]) -> None:
        """Ask once, for the first source without a key, whether to open its site."""
        first = next((item for item in items if item.state == "no key"), None)
        site = free_notes.SITES.get(first.provider, "") if first is not None else ""
        if not site:
            return
        answer = await self.screen.choose_async(
            t("Open {site} in the browser?", site=site),
            [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")],
            "",
        )
        if answer == "yes":
            webbrowser.open(site)

    async def _command_effort(self, argument: str) -> None:
        choice: Optional[str] = argument.lower()
        if not choice:
            options = [Option(name, name) for name in EFFORTS]
            options.append(Option("off", "off", t("send nothing; the model decides")))
            choice = await self.screen.choose_async(
                t("How hard should the model think?"), options, self.effort or "off"
            )
        if not choice:
            return
        if choice not in (*EFFORTS, "off"):
            names = ", ".join((*EFFORTS, "off"))
            raise RuntimeError(t("Choose one of: {names}", names=names))
        self.effort = self.agent.effort = "" if choice == "off" else choice
        self.console.print(t("Effort: {effort}", effort=self._effort_text()))

    def _effort_text(self) -> str:
        """Say the effort, and whether the model of this session refused it."""
        if not self.effort:
            return t("not set; the model decides")
        refused = self._model_name() in self.gateway.no_effort
        return self.effort + (t(" (not taken by this model)") if refused else "")

    async def _command_theme(self, argument: str) -> None:
        """Colors, mascot and look: /theme dark, or /theme with a menu for each."""
        saved_look = LOOK.appearance
        if argument:
            LOOK.choose(argument.lower())
        else:
            before = LOOK.theme, LOOK.mascot, LOOK.appearance
            try:
                chosen = await self._try_on(t("Which colors?"), LOOK.theme, PALETTES_HINTS)
                chosen = chosen and await self._try_on(t("Which mascot?"), LOOK.mascot, MASCOTS)
                chosen = chosen and await self._try_on(
                    t("Which look?"), LOOK.appearance, APPEARANCE_HINTS
                )
            except BaseException:
                LOOK.theme, LOOK.mascot, LOOK.appearance = before
                raise
            if not chosen:
                LOOK.theme, LOOK.mascot, LOOK.appearance = before
                return
        LOOK.save()
        if LOOK.appearance != saved_look:
            try:
                look_setting.save(self.config_mgr.global_config_path, LOOK.appearance)
            except (
                OSError,
                file_settings.SettingsError,
            ) as exc:  # It holds for this console, and says why.
                self.console.print(Text(str(exc), LOOK.warn))
        apply_look(self.console)
        self.console.print(
            Text.assemble((t("Colors: "), LOOK.muted), (LOOK.theme, f"bold {LOOK.accent}"))
            + Text.assemble((t("  Mascot: "), LOOK.muted), (LOOK.mascot, f"bold {LOOK.accent}"))
            + Text.assemble((t("  Look: "), LOOK.muted), (LOOK.appearance, f"bold {LOOK.accent}"))
        )

    async def _command_language(self, argument: str) -> None:
        code: Optional[str] = argument.lower()
        if not code:
            options = [Option(code, name) for code, name in language.LANGUAGES.items()]
            code = await self.screen.choose_async(t("Which language?"), options, language.current())
        if code:
            language.use(code)
            language.save(code)
            self.console.print(t("Language: ") + language.LANGUAGES[code])

    async def _try_on(self, title: str, current: str, names: Dict[str, str]) -> bool:
        """Offer looks; the highlighted one is worn at once."""

        self.screen.trying_mascot = names is MASCOTS
        try:
            choice = await self.screen.choose_async(
                title,
                [Option(name, name, t(hint)) for name, hint in names.items()],
                current,
                on_move=LOOK.choose,
            )
        finally:
            self.screen.trying_mascot = False
        if choice:
            LOOK.choose(choice)
        return bool(choice)

    def _model_hint(self, model: str) -> str:
        provider = self.gateway.resolve_provider_for_model(model)
        if provider in self.gateway.endpoints:
            # The address without its query: a query may carry a key.
            return urlsplit(self.gateway.endpoints[provider].url)._replace(query="").geturl()
        if provider == "ollama":
            return t("on this computer, free")
        kept = retention.label(provider, self.cfg.privacy.providers)
        return (
            t("{provider}, free" if model == FREE_MODEL else "{provider}, paid", provider=provider)
            + f" · {t(kept)}"
        )

    async def _command_logout(self, argument: str) -> None:
        """Remove a saved key after a yes; an environment variable is named, never shown."""
        self._require(argument, "/logout")
        provider = argument.strip().lower()
        if provider not in self._login_providers():
            raise RuntimeError(
                t("Choose one of: {names}", names=", ".join(self._login_providers()))
            )
        if not self.cred_mgr.is_saved(provider):
            raise RuntimeError(
                t("No key of {provider} is saved on this computer", provider=provider)
            )
        question = t("Remove the saved {provider} key from this computer?", provider=provider)
        choice = await self.screen.choose_async(
            question, [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")], ""
        )
        if choice != "yes":
            self.console.print(f"[dim]{t('Nothing was removed.')}[/dim]")
            return
        still = self.cred_mgr.remove_saved(provider)
        self.console.print(
            f"[green]✓ {t('Removed the saved {provider} key.', provider=provider)}[/green]"
        )
        if still:
            where = ", ".join(still)
            message = t(
                "Still found in {where}: Anka removes only the saved key. Remove it there too.",
                where=where,
            )
            self.console.print(Text(message, LOOK.warn))

    async def _command_login(self, argument: str) -> None:
        provider = argument.lower()
        if not provider:
            options = [
                Option(
                    name,
                    name,
                    t("configured")
                    if name in self._configured()
                    or (name in SEARCH_SERVICES and self.cred_mgr.get_key(name))
                    else t("web search")
                    if name in SEARCH_SERVICES
                    else "",
                )
                for name in self._login_providers()
            ]
            provider = await self.screen.choose_async(t("Which provider?"), options) or ""
            if not provider:
                return
        if provider not in self._login_providers():
            raise RuntimeError(
                t("Choose one of: {names}", names=", ".join(self._login_providers()))
            )
        key = await self.screen.with_terminal(
            lambda: getpass.getpass(
                t("API key for {provider} (hidden): ", provider=provider)
            ).strip()
        )
        if not key:
            self.console.print(f"[dim]{t('Nothing was saved.')}[/dim]")
            return
        account = ""
        if provider == "cloudflare":
            account = await self.screen.with_terminal(
                lambda: input(free.account_question() + ": ").strip()
            )
            if not free.valid_account_id(account):
                raise RuntimeError(free.account_problem())
            self.cred_mgr.set_account_id(account)
        self.cred_mgr.set_key(provider, key)
        self.console.print(f"[green]✓ {t('Saved the {provider} key.', provider=provider)}[/green]")
        if provider in free.ASKED:
            answer = await self.screen.choose_async(
                free.consent_question(provider),
                [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")],
                "",
            )
            free.record_consent(provider, answer == "yes")

    async def _command_mcp(self, argument: str) -> None:
        if await mcp_console.command(self, argument):
            return
        if argument not in {"", "restart"}:
            raise RuntimeError(t("Usage: {usage}", usage="/mcp [add|list|remove|restart]"))
        if not self.mcp.servers:
            where = self.config_mgr.global_config_path
            self.console.print(
                Text(t("No MCP servers yet. Add them to {path}", path=where), LOOK.muted)
            )
            return
        if argument:
            await self.mcp.close()
        self.view.begin()
        self.view.working("Starting MCP servers")
        with self._busy(self.view.render, self.view.status):
            await self.mcp.start()
        for server in self.mcp.servers:
            good = server.running
            count = counted(len(server.tools), "{count} tool", "{count} tools")
            self.console.print(
                Text.assemble(
                    ("✓ " if good else "✗ ", LOOK.good if good else LOOK.bad),
                    (server.name, "bold"),
                    f"  {count}" if good else f"  {printable(server.error or t('ended'))}",
                )
            )
            for tool in server.tools if good else []:
                line = Text(f"    {printable(tool.name)}  ")
                line.append(printable(" ".join(tool.description.split())), LOOK.muted)
                self.console.print(line, no_wrap=True, overflow="ellipsis")

    async def _command_skills(self, _argument: str) -> None:
        skills = find_skills(self.root_path)
        if not skills:
            folder = self.root_path / ".anka" / "skills"
            self.console.print(
                Text(t("No skills yet. They go into {path}", path=folder), LOOK.muted)
            )
        for skill in skills.values():
            line = Text.assemble((f"/{skill.name}", "bold"), "  ")
            line.append(printable(skill.description), LOOK.muted)
            self.console.print(line, no_wrap=True, overflow="ellipsis")

    async def _command_agents(self, argument: str) -> None:
        words = argument.split()
        if words[:1] == ["stop"]:  # One sub-agent by its number; Esc stops all of them.
            self._stop_subagent(words[1:])
            return
        agents = find_specialists(self.root_path)
        if not agents:
            folder = self.root_path / ".anka" / "agents"
            self.console.print(
                Text(t("No agents yet. They go into {path}", path=folder), LOOK.muted)
            )
        for agent in agents.values():
            line = Text.assemble((f"/{agent.name}", "bold"), "  ")
            line.append(printable(agent.description), LOOK.muted)
            self.console.print(line, no_wrap=True, overflow="ellipsis")
        self._show_subagents()

    def _running_keys(self) -> List[str]:
        """The keys /agents stop takes for each helper that runs: "2" for a sub-agent, "b2" for a
        background helper."""
        keys = [
            f"#{item.number}" for item in self.agent.subagents.items if item.status == "running"
        ]
        keys += [f"b{item.number}" for item in self.agent.background.items if not item.task.done()]
        return keys

    def _stop_subagent(self, rest: List[str]) -> None:
        key = rest[0].lstrip("#") if rest else ""
        running = self._running_keys()
        if not key:  # "Stop the helpers": one that runs is stopped, several are asked about.
            if not running:
                self.console.print(Text(t("No helper is running now."), LOOK.muted))
            elif len(running) > 1:
                names = ", ".join(running)
                text = "Several helpers run: {names}. Which one? /agents stop 2"
                self.console.print(Text(t(text, names=names), LOOK.warn))
            else:
                self._stop_key(running[0].lstrip("#"))
            return
        if key.isdigit() and f"#{key}" not in running and f"b{key}" in running:
            key = f"b{key}"  # A number that is no sub-agent running: the background helper.
        self._stop_key(key)

    def _stop_key(self, key: str) -> None:
        try:
            if key.isdigit():
                said = self.agent.stop_subagent(int(key))
            else:  # A background helper: "b2" or its name.
                said = self.agent.stop_background(key)
        except LookupError as exc:
            self.console.print(Text(t(str(exc)), LOOK.warn))
            return
        self.console.print(Text(t(said), LOOK.good))

    def _show_subagents(self) -> None:
        items = self.agent.subagents.items
        self.console.print()
        background = [item for item in self.agent.background.items if not item.task.done()]
        for item in background:
            line = Text.assemble((f"b{item.number}", "bold"), "  ")
            line.append(f"background  {t('running')}  ", LOOK.muted)
            line.append(printable(item.name), "bold")
            self.console.print(line, no_wrap=True, overflow="ellipsis")
        if not items:
            text = "No sub-agents in this session yet. The model starts one with delegate"
            self.console.print(Text(t(text), LOOK.muted))
            return
        self.console.print(Text(t("Sub-agents of this session"), "bold"))
        for item in items:
            line = Text.assemble((f"#{item.number}", "bold"), "  ")
            line.append(f"{t(item.mode)}  {t(item.status)}  ", LOOK.muted)
            if item.status == "running" and item.started:
                seconds = int(time.monotonic() - item.started)
                line.append(
                    f"{seconds}s  {printable(item.step) or '-'}  ${item.cost:.4f}  ", LOOK.muted
                )
            if item.name or item.agent:
                line.append(f"{printable(item.name or item.agent)}  ", "bold")
            line.append(printable(item.task))
            if item.changed:
                names = ", ".join(printable(name) for name in item.changed)
                line.append(f"  [{names}]", LOOK.muted)
            self.console.print(line, no_wrap=True, overflow="ellipsis")

    async def _command_permissions(self, argument: str) -> None:
        verb, _, rest = argument.strip().partition(" ")
        if verb == "try":
            self._try_rule(rest.strip())
            return
        render_rules(self.console, self.policy, str(self.config_mgr.global_config_path))
        self.console.print()
        if not self.permissions.rules:
            self.console.print(
                Text(
                    t(
                        "Nothing is allowed for good. Anka asks for commands that leave the "
                        "sandbox, and for edits unless you switch with ⇧Tab."
                    ),
                    LOOK.muted,
                )
            )
            return
        meanings = {
            "write": t("may change project files"),
            "net": t("may reach allowed hosts"),
            "full": t("outside the sandbox"),
            "fetch": "web",
            "mcp": "MCP",
            "program": t("keeps running, outside the sandbox"),
            "format": t("formats changed files"),
            "search": t("web search"),
            "folder": t("files directly in this folder, without asking"),
            "sandbox": t("every command in the sandbox, without asking"),
        }
        options = [
            Option(rule, rule.partition(":")[2][:60], self._rule_hint(rule, meanings))
            for rule in self.permissions.rules
        ]
        rule = await self.screen.choose_async(t("Allowed without asking. Take one back?"), options)
        if rule:
            self.permissions.revoke(rule)
            self.console.print(f"[green]✓[/green] {t('Anka will ask again.')}")

    def _try_rule(self, rule: str) -> None:
        """Note a rule for a week before it counts: Anka still asks, and a yes after the week counts."""
        if not rule:
            self.console.print(
                Text(
                    t("Write the rule after it, for example: /permissions try write:pytest -q"),
                    LOOK.muted,
                )
            )
            return
        if rule.partition(":")[0] not in KINDS or ":" not in rule:
            self.console.print(
                Text(t("Anka does not know a rule called {rule}.", rule=rule), LOOK.warn)
            )
            return
        if self.permissions.for_good(rule):
            self.console.print(
                Text(
                    t(
                        "{rule} is already allowed for good; take it back first, then try it.",
                        rule=rule,
                    ),
                    LOOK.warn,
                )
            )
            return
        self.permissions.try_rule(rule)
        self.console.print(
            f"[green]✓[/green] {t('Try this rule for a week first: Anka notes it and still asks. After the week a yes makes it count; an always makes it count at once.')}"
        )

    def _rule_hint(self, rule: str, meanings: Dict[str, str]) -> str:
        """What a kept rule allows, and how long it has left if it is not for good."""
        hint = t(meanings.get(rule.partition(":")[0], ""))
        minutes = int(self.permissions.remaining(rule) // 60) + 1
        if self.permissions.remaining(rule):
            hint = f"{hint} · {t('{minutes} min left', minutes=minutes)}".strip(" ·")
        state = self.permissions.trial_state(rule)
        if state is not None:
            shadow, days = state
            trial = t(
                "on trial: {count} would have been allowed, {days} days left",
                count=shadow,
                days=int(days) + 1,
            )
            hint = f"{hint} · {trial}".strip(" ·")
        return hint

    async def _command_config(self, argument: str) -> None:
        words = argument.strip()
        if words == "undo":
            await self._config_undo_now()
            return
        if words == "outdated":
            lines, problems = await asyncio.to_thread(outdated.scan)
            for line in lines or [t("No saved setting holds an old default.")]:
                self.console.print(Text(printable(line)))
            for problem in problems:
                self.console.print(Text(printable(problem), style="red"))
            return
        if words:
            key, _, text = words.partition(" ")
        if words:
            key, _, text = words.partition(" ")
            if not text.strip():
                file_settings.check_key(key)
                self._facts({key: file_settings.current(self.cfg, key)})
                return
            await self._config_set(key, text.strip())
            return
        validation = self.cfg.validation
        self._facts(
            {
                "Global file": str(self.config_mgr.global_config_path),
                "Project file": str(self.config_mgr.workspace_config_path),
                "Own commands": f"{config_root() / 'commands'}, .anka/commands (*.md)",
                "Budget per request": f"${self.cfg.budget.max_usd_per_task:.2f}",
                "Test commands": ", ".join(validation.commands) or t("detected automatically"),
                "Test timeout": f"{validation.timeout_seconds:.0f}s",
                "Repair attempts": str(validation.max_repairs),
                "Providers": ", ".join([*self.gateway.endpoints, *self._configured()]) or t("none"),
            }
        )

    async def _config_set(self, key: str, text: str) -> None:
        path = self.config_mgr.global_config_path
        change, before, after = file_settings.plan(path, key, text)
        if change.question:
            choice = await self.screen.choose_async(
                change.question,
                [Option("", t("No"), key="n"), Option("yes", t("Yes"), key="y")],
                "",
            )
            if choice != "yes":
                self.console.print(Text(t("Nothing was changed."), LOOK.muted))
                return
        file_settings.write_text(path, after)
        self._config_undo = (path, before, after, key)
        live = self._reload_settings(key)
        self.console.print(
            Text.assemble(
                ("✓ ", LOOK.good),
                printable(f"{key}: {change.old} → {change.new}"),
                (
                    "  " + (t("Used now.") if live else t("Takes effect from the next start.")),
                    LOOK.muted,
                ),
            )
        )

    def _reload_settings(self, key: str) -> bool:
        """Read the file again; True when the running console uses the new value at once."""
        reloaded = copy.copy(self.config_mgr)
        reloaded._config = None
        self.cfg = reloaded.load_config()
        self.config_mgr = reloaded
        if key == "budget.max_usd_per_task":
            self.agent.max_budget_usd = self.cfg.budget.max_usd_per_task
        if key == "effort":
            self.effort = self.agent.effort = self.cfg.effort
        return key in file_settings.LIVE_SETTINGS

    async def _config_undo_now(self) -> None:
        if self._config_undo is None:
            raise RuntimeError(t("Nothing to undo: no setting was changed in this console"))
        path, before, after, key = self._config_undo
        if file_settings.read_text(path) != after:
            raise RuntimeError(
                t("The file changed since the last /config change, so nothing was taken back")
            )
        file_settings.write_text(path, before)
        self._config_undo = None
        self._reload_settings(key)
        self.console.print(Text(t("The setting is back as it was"), LOOK.muted))

    async def _command_doctor(self, _argument: str) -> None:
        render_checks(
            self.console, await asyncio.to_thread(run_checks, self.root_path, self.cred_mgr)
        )
        if news := update.notice(self.cfg.update_check):
            self.console.print(Text(news, LOOK.muted))

    async def _command_help(self, argument: str) -> None:
        self.console.print(
            t("Plain words are enough, e.g. “how much did I spend?”. Anka reads, edits, and tests.")
        )
        self.console.print()
        group = ""
        table = Table.grid(padding=(0, 2))
        everything = argument.lower() == "all"
        shown = [c for c in COMMAND_LIST if everything or c.name in COMMON]
        for command in shown:
            if command.group != group:
                group = command.group
                table.add_row(f"[cyan]{t(group)}[/cyan]")
            usage = f"[bold]{command.name}[/bold] [dim]{escape(command.usage)}[/dim]"
            table.add_row(f"  {usage}", f"[dim]{t(command.description)}[/dim]")
        own = self._own_command_names()
        if own:
            table.add_row(f"[cyan]{t('Your commands')}[/cyan]")
            for name, description in own.items():
                table.add_row(f"  [bold]{escape(name)}[/bold]", f"[dim]{escape(description)}[/dim]")
        table.add_row(f"[cyan]{t('Keys')}[/cyan]")
        for keys, meaning in KEYS:
            table.add_row(f"  [bold]{t(keys)}[/bold]", f"[dim]{t(meaning)}[/dim]")
        self.console.print(table)
        if not everything:
            more = len(COMMAND_LIST) - len(shown)
            self.console.print(
                t("{more} more: /help all, or type a word after / to find one", more=more),
                style="dim",
            )

    async def _command_exit(self, _argument: str) -> None:
        if await self._may_leave():
            raise ExitConsole

    # Helpers ------------------------------------------------------------

    def _own_command_names(self) -> Dict[str, str]:
        skills = find_skills(self.root_path).values()
        agents = find_specialists(self.root_path).values()
        return {
            **{f"/{agent.name}": agent.description[:80] for agent in agents},
            **{f"/{skill.name}": skill.description[:80] for skill in skills},
            **{name: own.description for name, own in own_commands(self.root_path).items()},
            **self.mcp.prompt_commands(),
        }

    def _facts(self, facts: Dict[str, Any]) -> None:
        table = Table.grid(padding=(0, 2))
        for name, value in facts.items():
            table.add_row(f"  [dim]{t(name)}[/dim]", escape(value))
        self.console.print(table)

    def _configured(self) -> Iterable[str]:
        return self.cred_mgr.list_configured_providers()

    @staticmethod
    def _login_providers() -> Iterable[str]:
        return [*sorted(SUPPORTED_PROVIDERS - {"ollama"}), *SEARCH_SERVICES]

    @staticmethod
    def _require(argument: Optional[str], command: str) -> None:
        if not argument:
            usage = COMMANDS[command.split()[0]].usage if " " not in command else "<value>"
            raise RuntimeError(t("Usage: {usage}", usage=f"{command} {usage}"))
