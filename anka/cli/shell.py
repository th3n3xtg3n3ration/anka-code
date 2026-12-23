"""Interactive console."""

from __future__ import annotations

import asyncio
import getpass
import logging
import subprocess
from pathlib import Path
from typing import Callable, Dict, Iterable, Optional

from rich.console import Console
from rich.markup import escape
from rich.syntax import Syntax
from rich.table import Table

from anka.cli.chat_engine import ChatEngine
from anka.cli.commands import COMMAND_LIST, COMMANDS, resolve_command, suggest_command
from anka.cli.config import ConfigManager
from anka.cli.context import WorkspaceDetector
from anka.cli.credentials import SUPPORTED_PROVIDERS, CredentialManager
from anka.cli.diagnostics import render_checks, run_checks
from anka.cli.ui import ComposerState, InteractionMode, TerminalComposer
from anka.conversation import ConversationTurn
from anka.conversation.tools import WorkspaceTools
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.checkpoint import CheckpointStore
from anka.execution.isolation import isolation_available
from anka.execution.validation import ValidationStatus
from anka.execution.worker import TaskWorker
from anka.gateway import AIGateway, resolve_default_model
from anka.intent import IntentCategory, IntentRouter
from anka.kernel.store import QUEUED, RUNNING, TaskRecord, TaskStore
from anka.models.adapters.local_ollama import list_local_models
from anka.workspace import config_root

logger = logging.getLogger("anka.cli.shell")

APPROVAL_MODES = {"safe": "Safe", "autonomous": "Autonomous"}
STATUS_COLORS = {"succeeded": "green", "failed": "red", "running": "cyan", "cancelled": "yellow"}


class ExitConsole(Exception):
    """Raised by /exit to leave the loop."""


class AnkaInteractiveShell:
    """Read requests and commands until the user leaves."""

    def __init__(self) -> None:
        self.console = Console()
        self.root_path = Path.cwd().resolve()
        self.config_mgr = ConfigManager(workspace_path=self.root_path)
        self.cfg = self.config_mgr.load_config()
        self.cred_mgr = CredentialManager()
        self.gateway = AIGateway(credential_manager=self.cred_mgr)
        self.detector = WorkspaceDetector(self.root_path)
        self.intent_router = IntentRouter()
        self.store = TaskStore()
        self.model_override = ""
        self.last_request = ""
        self.composer = TerminalComposer(
            state=ComposerState(
                workspace_name=self.root_path.name,
                git_branch="",
                model_name="",
                max_budget_usd=self.cfg.budget.max_usd_per_task,
            ),
            root_path=self.root_path,
            console=self.console,
            arguments={
                "/model": self._usable_models,
                "/mode": lambda: APPROVAL_MODES,
                "/login": self._login_providers,
                "/queue": lambda: ("add", "cancel"),
                "/resume": self._session_ids,
            },
            history_path=config_root() / "history",
        )
        self.executor = AutonomousExecutor(
            root_path=self.root_path,
            console=self.console,
            gateway=self.gateway,
            input_reader=self.composer.read_async,
        )
        self.chat_engine = ChatEngine(
            self.console,
            gateway=self.gateway,
            credential_manager=self.cred_mgr,
            root_path=self.root_path,
            on_turn=self._count_turn,
        )
        self.handlers: Dict[str, Callable[[str], None]] = {
            name: getattr(self, f"_command_{name[1:]}") for name in COMMANDS
        }

    @property
    def state(self) -> ComposerState:
        return self.composer.state

    # Loop ---------------------------------------------------------------

    def start(self) -> None:
        """Run the console until /exit, Ctrl+D, or Ctrl+C on an empty prompt."""
        self._refresh_state()
        self._welcome()
        while True:
            try:
                text = self.composer.read().strip()
            except (KeyboardInterrupt, EOFError):
                break
            if not text:
                continue
            try:
                self.handle(text)
            except ExitConsole:
                break
            except KeyboardInterrupt:
                # Only the current work stops; the console itself stays open.
                self.console.print("\n[yellow]Interrupted.[/yellow]")
            except Exception as exc:
                logger.debug("Console command failed", exc_info=True)
                self.console.print(f"[red]✗ {escape(str(exc) or type(exc).__name__)}[/red]")
            self.console.print()
            self._refresh_state()
        self.console.print("[dim]Goodbye.[/dim]")

    def handle(self, text: str) -> None:
        """Dispatch one line of input."""
        if text.lower() in {"exit", "quit", ":q"}:
            raise ExitConsole
        if text.startswith("!"):
            self._run_shell(text[1:].strip())
            return
        name, _, argument = text.partition(" ")
        # "/usr/local/bin is missing" is a sentence, not a command.
        if name.startswith("/") and "/" not in name[1:]:
            command = resolve_command(name)
            if command is None:
                suggestion = suggest_command(name)
                hint = f" Did you mean {suggestion}?" if suggestion else " See /help."
                self.console.print(f"[yellow]Unknown command {escape(name)}.{hint}[/yellow]")
                return
            self.handlers[command.name](argument.strip())
            return
        if self.intent_router.classify(text).category is IntentCategory.CODING:
            self._run_task(text)
        else:
            self._run_chat(text)

    def _refresh_state(self) -> None:
        self.state.git_branch = self.detector.detect().git_branch
        self.state.model_name = self._model_name()
        self.state.queued = self.store.counts(self.root_path).get(QUEUED, 0)
        self.composer.refresh_files()

    def _welcome(self) -> None:
        notice = "" if self._has_model() else "No model yet: /login openrouter, or start Ollama."
        self.composer.render_welcome(notice)

    # Requests -----------------------------------------------------------

    def _run_task(self, text: str) -> None:
        self.last_request = text
        planning = self.state.interaction_mode == InteractionMode.PLAN
        self.executor.set_model(self._model_name())
        try:
            asyncio.run(
                self.executor.execute_autonomous_task(
                    text,
                    approval_mode="PlanOnly" if planning else self.state.approval_mode,
                    max_budget_usd=self.cfg.budget.max_usd_per_task,
                )
            )
        finally:
            self.executor.ux.activity.finish()
            outcome = self.executor.last_outcome
            if outcome is not None:
                self._count(outcome.usage.total_tokens, outcome.usage.cost_usd)
        if outcome is not None and outcome.status == "applied":
            self.console.print("[dim]/undo reverts this · /diff shows it[/dim]")

    def _run_chat(self, text: str) -> None:
        self.last_request = text
        asyncio.run(self.chat_engine.respond(text, model_name=self._model_name()))

    def _run_shell(self, command: str) -> None:
        if not command:
            self.console.print("[dim]Usage: !<shell command>[/dim]")
            return
        completed = subprocess.run(command, shell=True, cwd=self.root_path)
        if completed.returncode:
            self.console.print(f"[yellow]exit code {completed.returncode}[/yellow]")

    def _count_turn(self, turn: ConversationTurn) -> None:
        self._count(turn.tokens_used, turn.cost_usd)

    def _count(self, tokens: int, cost_usd: float) -> None:
        self.state.tokens += tokens
        self.state.cost_usd += cost_usd

    # Models -------------------------------------------------------------

    def _model_name(self) -> str:
        return self.model_override or resolve_default_model(self.cred_mgr.load_credentials())

    def _local_models(self) -> Iterable[str]:
        return list_local_models(self.cred_mgr.load_credentials().ollama_host)

    def _has_model(self) -> bool:
        return bool(self.cred_mgr.list_configured_providers() or self._local_models())

    def _usable_models(self) -> Iterable[str]:
        configured = set(self.cred_mgr.list_configured_providers()) - {"ollama"}
        remote = [
            model
            for model, provider in self.gateway.SUPPORTED_MODELS.items()
            if provider in configured
        ]
        return [*remote, *self._local_models()]

    # Commands -----------------------------------------------------------

    def _command_task(self, argument: str) -> None:
        self._require(argument, "/task")
        self._run_task(argument)

    def _command_ask(self, argument: str) -> None:
        self._require(argument, "/ask")
        self._run_chat(argument)

    def _command_retry(self, _argument: str) -> None:
        if not self.last_request:
            raise RuntimeError("There is no earlier request in this session")
        self.console.print(f"[dim]{escape(self.last_request)}[/dim]")
        self.handle(self.last_request)

    def _command_plan(self, _argument: str) -> None:
        self.composer.set_interaction_mode(InteractionMode.PLAN)
        self.console.print("[cyan]Plan mode.[/cyan] [dim]Tasks will not write files.[/dim]")

    def _command_act(self, _argument: str) -> None:
        self.composer.set_interaction_mode(InteractionMode.ACT)
        self.console.print("[cyan]Act mode.[/cyan]")

    def _command_mode(self, argument: str) -> None:
        if argument:
            mode = APPROVAL_MODES.get(argument.lower())
            if mode is None:
                raise RuntimeError("Choose safe or autonomous")
            self.composer.set_approval_mode(mode)
        meaning = {
            "Safe": "Every change waits for your approval.",
            "Autonomous": "Changes are written without asking, unless their tests fail.",
        }[self.state.approval_mode]
        self.console.print(f"[cyan]{self.state.approval_mode}.[/cyan] [dim]{meaning}[/dim]")

    def _command_diff(self, _argument: str) -> None:
        def git(*arguments: str) -> str:
            result = subprocess.run(
                ["git", "--no-pager", *arguments],
                cwd=self.root_path,
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
            )
            if result.returncode:
                raise RuntimeError(result.stderr.strip() or "git failed")
            return result.stdout

        status = git("status", "--short")
        if not status:
            self.console.print("[dim]No uncommitted changes.[/dim]")
            return
        # Without a first commit there is no HEAD to compare with.
        has_commits = bool(git("rev-list", "--all", "-n1"))
        diff = git("diff", "HEAD") if has_commits else git("diff", "--cached")
        if diff:
            self.console.print(Syntax(diff.rstrip(), "diff", background_color="default"))
        untracked = [line[3:] for line in status.splitlines() if line.startswith("??")]
        if untracked:
            self.console.print(f"[dim]New files:[/dim] {escape(', '.join(untracked))}")

    def _command_test(self, _argument: str) -> None:
        with self.console.status("[dim]Running tests in the sandbox[/dim]"):
            report = asyncio.run(self.executor.validator.validate_async([]))
        if report.status is ValidationStatus.FAILED:
            self.console.print(report.output.strip()[-4_000:], markup=False, highlight=False)
            self.console.print(f"[red]✗ {escape(report.reason)}[/red]")
        elif report.status is ValidationStatus.PASSED:
            commands = escape(", ".join(report.commands))
            self.console.print(
                f"[green]✓ Tests passed[/green] [dim]({commands}, "
                f"{report.duration_seconds:.1f}s)[/dim]"
            )
        else:
            self.console.print(f"[yellow]! Not run: {escape(report.reason)}[/yellow]")

    def _command_undo(self, _argument: str) -> None:
        manifest = CheckpointStore(self.root_path).undo()
        self.console.print(f"[green]✓ Undone:[/green] {escape(manifest['description'])}")
        for entry in manifest["files"]:
            verb = "Restored" if entry["blob"] else "Removed"
            self.console.print(f"  {verb} {escape(entry['path'])}")

    def _command_status(self, _argument: str) -> None:
        workspace = self.detector.detect()
        counts = self.store.counts(self.root_path)
        tree = "clean" if workspace.git_clean else "uncommitted changes"
        self._facts(
            {
                "Workspace": str(self.root_path),
                "Git": workspace.git_branch
                if workspace.git_branch == "no git"
                else f"{workspace.git_branch}, {tree}",
                "Model": self._model_name() + ("" if self._has_model() else " (not available)"),
                "Mode": f"{self.state.interaction_mode.value}, {self.state.approval_mode}",
                "Sandbox": "available" if isolation_available() else "unavailable",
                "Queue": f"{counts.get(QUEUED, 0)} queued, {counts.get(RUNNING, 0)} running",
            }
        )

    def _command_queue(self, argument: str) -> None:
        action, _, value = argument.partition(" ")
        value = value.strip()
        if action == "add":
            self._require(value, "/queue add")
            task = self.store.submit(self.root_path, value, self.cfg.budget.max_usd_per_task)
            self.console.print(f"[green]✓ Queued[/green] {task.id} [dim]· /work runs it[/dim]")
        elif action == "cancel":
            self._require(value, "/queue cancel")
            try:
                task = self.store.cancel(value)
            except KeyError as exc:
                raise RuntimeError(f"Unknown task: {value}") from exc
            self.console.print(f"{task.id}: {'stopping' if task.cancel_requested else task.status}")
        elif action:
            raise RuntimeError("Use /queue, /queue add <task>, or /queue cancel <id>")
        else:
            self._show_queue()

    def _show_queue(self) -> None:
        tasks = self.store.list(self.root_path, limit=20)
        if not tasks:
            self.console.print("[dim]Nothing queued. /queue add <task>[/dim]")
            return
        table = Table.grid(padding=(0, 2))
        for task in tasks:
            color = STATUS_COLORS.get(task.status, "white")
            table.add_row(
                f"[dim]{task.id}[/dim]",
                f"[{color}]{task.status}[/{color}]",
                escape(task.description + (f"\n{task.error}" if task.error else "")),
            )
        self.console.print(table)

    def _command_work(self, _argument: str) -> None:
        def make_executor() -> AutonomousExecutor:
            return AutonomousExecutor(
                root_path=self.root_path,
                console=self.console,
                gateway=self.gateway,
                model_name=self._model_name(),
                require_tests=True,
            )

        def report(task: TaskRecord) -> None:
            self._count(int(task.result.get("tokens", 0)), float(task.result.get("cost_usd", 0)))
            color = STATUS_COLORS.get(task.status, "white")
            self.console.print(f"[{color}]{task.id} {task.status}[/{color}]")

        if not self.store.counts(self.root_path).get(QUEUED):
            self.console.print("[dim]The queue is empty. /queue add <task>[/dim]")
            return
        worker = TaskWorker(self.store, self.root_path, make_executor, on_finished=report)
        asyncio.run(worker.run())
        self.console.print(f"{worker.completed} succeeded, {worker.failed} failed")

    def _command_model(self, argument: str) -> None:
        if argument:
            if not self.gateway.is_known_model(argument):
                raise RuntimeError(f"Unknown model {argument}. /models lists the usable ones")
            if argument not in self._usable_models():
                raise RuntimeError(f"{argument} is not available: no key, or not installed")
            self.model_override = argument
        self.console.print(f"[cyan]Model:[/cyan] {escape(self._model_name())}")

    def _command_models(self, _argument: str) -> None:
        active = self._model_name()
        usable = list(self._usable_models())
        for model in usable:
            mark = "[green]●[/green]" if model == active else " "
            provider = self.gateway.resolve_provider_for_model(model)
            label = "local" if provider == "ollama" else provider
            self.console.print(f"  {mark} {escape(model)} [dim]{label}[/dim]", highlight=False)
        if not usable:
            self.console.print("[yellow]No usable models.[/yellow]")
        missing = sorted(set(self._login_providers()) - set(self._configured()))
        if missing:
            self.console.print(f"[dim]/login adds: {', '.join(missing)}[/dim]")

    def _command_login(self, argument: str) -> None:
        provider = argument.lower()
        if provider not in self._login_providers():
            raise RuntimeError(f"Choose a provider: {', '.join(self._login_providers())}")
        key = getpass.getpass(f"API key for {provider} (hidden): ").strip()
        if not key:
            self.console.print("[dim]Nothing was saved.[/dim]")
            return
        self.cred_mgr.set_key(provider, key)
        self.console.print(f"[green]✓ Saved the {provider} key.[/green]")

    def _command_config(self, _argument: str) -> None:
        validation = self.cfg.validation
        self._facts(
            {
                "Global file": str(self.config_mgr.global_config_path),
                "Workspace file": str(self.config_mgr.workspace_config_path),
                "Budget per task": f"${self.cfg.budget.max_usd_per_task:.2f}",
                "Test commands": ", ".join(validation.commands) or "detected automatically",
                "Test timeout": f"{validation.timeout_seconds:.0f}s",
                "Repair attempts": str(validation.max_repairs),
                "Providers": ", ".join(self._configured()) or "none",
            }
        )

    def _command_tools(self, _argument: str) -> None:
        self.console.print("[bold]While answering questions[/bold] [dim](read-only)[/dim]")
        table = Table.grid(padding=(0, 2))
        for name, (_args, description) in WorkspaceTools.DESCRIPTIONS.items():
            table.add_row(f"  [cyan]{name}[/cyan]", description)
        self.console.print(table)
        sandbox = (
            "run your tests without network, secrets, or access outside a copy"
            if isolation_available()
            else "[yellow]unavailable: tests cannot run on this system[/yellow]"
        )
        writes = "after your approval" if self.state.approval_mode == "Safe" else "without asking"
        self.console.print("\n[bold]While working on tasks[/bold]")
        table = Table.grid(padding=(0, 2))
        table.add_row("  [cyan]sandbox[/cyan]", sandbox)
        table.add_row("  [cyan]write files[/cyan]", f"{writes}; /undo reverts")
        self.console.print(table)

    def _command_doctor(self, _argument: str) -> None:
        render_checks(self.console, run_checks(self.root_path, self.cred_mgr))

    def _command_new(self, _argument: str) -> None:
        self.chat_engine.conversation.session_mgr.start_new()
        self.console.print("[dim]New conversation.[/dim]")

    def _command_sessions(self, _argument: str) -> None:
        sessions = self.chat_engine.conversation.session_mgr.list_sessions()
        if not sessions:
            self.console.print("[dim]No earlier conversations.[/dim]")
            return
        table = Table.grid(padding=(0, 2))
        for session in sessions:
            first = " ".join(session.turns[0].user_prompt.split())
            table.add_row(
                f"[cyan]{escape(session.session_id)}[/cyan]",
                f"[dim]{session.turns[-1].timestamp[:16].replace('T', ' ')}[/dim]",
                f"[dim]{len(session.turns)}[/dim]",
                escape(first[:60]),
            )
        self.console.print(table)
        self.console.print("[dim]/resume <session-id> continues one.[/dim]")

    def _command_resume(self, argument: str) -> None:
        self._require(argument, "/resume")
        try:
            session = self.chat_engine.conversation.session_mgr.resume(argument)
        except (KeyError, ValueError) as exc:
            raise RuntimeError(f"Unknown conversation: {argument}") from exc
        self.console.print(f"[green]✓ Resumed[/green] [dim]{len(session.turns)} turns[/dim]")

    def _command_usage(self, _argument: str) -> None:
        self.console.print(
            f"{self.state.tokens:,} tokens, ${self.state.cost_usd:.4f} [dim]this session[/dim]"
        )

    def _command_clear(self, _argument: str) -> None:
        self.console.clear()
        self._welcome()

    def _command_help(self, _argument: str) -> None:
        group = ""
        table = Table.grid(padding=(0, 2))
        for command in COMMAND_LIST:
            if command.group != group:
                group = command.group
                table.add_row(f"[bold]{group}[/bold]")
            usage = f"[cyan]{command.name}[/cyan] [dim]{escape(command.usage)}[/dim]"
            table.add_row(f"  {usage}", command.description)
        table.add_row("[bold]Keys[/bold]")
        for keys, meaning in (
            ("Tab", "Plan / Act"),
            ("Shift+Tab", "Safe / Autonomous"),
            ("Ctrl+J, Esc Enter", "New line"),
            ("@path", "Mention a file"),
            ("!command", "Run a shell command yourself"),
            ("Ctrl+C", "Stop the current work"),
            ("Ctrl+D", "Leave"),
        ):
            table.add_row(f"  [cyan]{keys}[/cyan]", meaning)
        self.console.print(table)

    def _command_exit(self, _argument: str) -> None:
        raise ExitConsole

    # Helpers ------------------------------------------------------------

    def _facts(self, facts: Dict[str, str]) -> None:
        table = Table.grid(padding=(0, 2))
        for name, value in facts.items():
            table.add_row(f"  [dim]{name}[/dim]", escape(value))
        self.console.print(table)

    def _configured(self) -> Iterable[str]:
        return self.cred_mgr.list_configured_providers()

    @staticmethod
    def _login_providers() -> Iterable[str]:
        return sorted(SUPPORTED_PROVIDERS - {"ollama"})

    def _session_ids(self) -> Iterable[str]:
        sessions = self.chat_engine.conversation.session_mgr.list_sessions()
        return [session.session_id for session in sessions]

    @staticmethod
    def _require(argument: Optional[str], command: str) -> None:
        if not argument:
            usage = COMMANDS[command.split()[0]].usage if " " not in command else "<value>"
            raise RuntimeError(f"Usage: {command} {usage}")
