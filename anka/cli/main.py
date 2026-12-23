"""
Anka AIOS Production Typer CLI Application
"""

import asyncio
import json
import os
import signal
from dataclasses import asdict
from pathlib import Path
from typing import Optional

from rich.markup import escape

try:
    import typer

    HAS_TYPER = True
except ImportError:
    HAS_TYPER = False

from rich.table import Table

from anka.cli.config import ConfigManager
from anka.cli.context import WorkspaceDetector
from anka.cli.credentials import SUPPORTED_PROVIDERS, CredentialManager
from anka.cli.diagnostics import render_checks, run_checks
from anka.cli.shell import AnkaInteractiveShell
from anka.cli.ui import RichUIRenderer
from anka.execution.autonomous import AutonomousExecutor
from anka.execution.checkpoint import CheckpointStore
from anka.execution.worker import TaskWorker
from anka.kernel.store import TaskRecord, TaskStore

if HAS_TYPER:
    app = typer.Typer(
        name="anka",
        help="Anka AIOS - Autonomous Software Engineering Platform CLI",
        add_completion=True,
        no_args_is_help=False,
    )
    queue_app = typer.Typer(help="Manage tasks for unattended execution", no_args_is_help=True)
    app.add_typer(queue_app, name="queue")
    ROOT_OPTION = typer.Option(
        None, "--root", "-r", help="Workspace root directory (defaults to the current directory)"
    )

    def resolve_workspace(root: Optional[Path]) -> Path:
        workspace = (root or Path.cwd()).expanduser().resolve()
        if not workspace.is_dir():
            raise typer.BadParameter(f"Workspace does not exist: {workspace}")
        return workspace

else:
    app = None


def run_interactive_shell() -> None:
    """Launch interactive Anka REPL shell."""
    shell = AnkaInteractiveShell()
    shell.start()


if HAS_TYPER:

    @app.callback(invoke_without_command=True)
    def main_callback(ctx: typer.Context) -> None:
        """Default callback: launch interactive shell if no subcommand given."""
        if ctx.invoked_subcommand is None:
            run_interactive_shell()

    @app.command("shell")
    def shell_cmd() -> None:
        """Launch interactive REPL chat shell."""
        run_interactive_shell()

    @app.command("login")
    def login_cmd(
        provider: str = typer.Option(
            "anthropic",
            "--provider",
            "-p",
            help="Provider (anthropic, openai, openrouter, gemini, deepseek)",
        ),
        api_key: Optional[str] = typer.Option(None, "--key", "-k", help="API Key for the provider"),
    ) -> None:
        """Configure provider API keys securely."""
        ui = RichUIRenderer()
        cred_mgr = CredentialManager()
        p = provider.lower().strip()

        if p not in SUPPORTED_PROVIDERS:
            ui.console.print(
                f"[bold red]Unknown provider '{provider}'. Supported: {', '.join(sorted(SUPPORTED_PROVIDERS))}[/bold red]"
            )
            return

        if not api_key:
            api_key = typer.prompt(f"Enter API Key for {p}", hide_input=True)

        try:
            cred_mgr.set_key(p, api_key.strip())
            ui.console.print(
                f"[bold green]✓ Securely saved API key for provider '{p}' [/bold green]"
            )
        except Exception as e:
            ui.console.print(f"[bold red]Failed to save API key for {p}: {e}[/bold red]")

    @app.command("config")
    def config_cmd() -> None:
        """Inspect all Anka AIOS configurations, paths, themes, and provider credentials."""
        ui = RichUIRenderer()
        config_mgr = ConfigManager()
        cfg = config_mgr.load_config()
        cred_mgr = CredentialManager()
        creds = cred_mgr.load_credentials()
        configured = cred_mgr.list_configured_providers()

        table = Table(title="⚙️ Anka AIOS Configuration & System Status", expand=True)
        table.add_column("Setting / Parameter", style="cyan", no_wrap=True)
        table.add_column("Active Value", style="bold green")

        table.add_row("Workspace Config File", str(config_mgr.workspace_config_path))
        table.add_row("Global Config File", str(config_mgr.global_config_path))
        table.add_row("Credentials Vault", str(cred_mgr.credentials_file))
        table.add_row("Active Theme", cfg.ui.theme)
        table.add_row("Default Model", cfg.models.default_model)
        table.add_row("Max USD Budget", f"${cfg.budget.max_usd_per_task:.2f}")
        table.add_row(
            "Configured Providers",
            ", ".join(configured) if configured else "None (Run `anka login`)",
        )
        table.add_row(
            "OpenRouter API Key", "Configured (0600)" if creds.openrouter_api_key else "Not Set"
        )
        table.add_row(
            "Anthropic API Key", "Configured (0600)" if creds.anthropic_api_key else "Not Set"
        )
        table.add_row("OpenAI API Key", "Configured (0600)" if creds.openai_api_key else "Not Set")
        table.add_row("Ollama Host", creds.ollama_host)

        ui.console.print(table)

    @app.command("run")
    def run_cmd(
        task: str = typer.Argument(..., help="Task description or natural language prompt"),
        budget: float = typer.Option(5.0, "--budget", "-b", help="Max budget in USD"),
        root: Optional[Path] = typer.Option(
            None,
            "--root",
            "-r",
            help="Workspace root directory (defaults to the current directory)",
        ),
        approval_mode: str = typer.Option("Safe", "--approval-mode", help="Safe or Autonomous"),
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID for this task"),
    ) -> None:
        """Run an autonomous software engineering task against a workspace."""
        ui = RichUIRenderer()

        if budget <= 0:
            raise typer.BadParameter("Budget must be greater than zero")
        normalized_mode = approval_mode.strip().capitalize()
        if normalized_mode not in {"Safe", "Autonomous"}:
            raise typer.BadParameter("Approval mode must be Safe or Autonomous")
        workspace = resolve_workspace(root)

        ui.console.print()
        ui.console.print("[bold cyan]Task[/bold cyan]")
        ui.console.print(f"  [bold white]{escape(task)}[/bold white]")
        ui.console.print(
            f"  [dim]{escape(str(workspace))} · {normalized_mode} mode · "
            f"${budget:.2f} budget[/dim]\n"
        )

        executor = AutonomousExecutor(root_path=workspace, console=ui.console, model_name=model)
        succeeded = asyncio.run(
            executor.execute_autonomous_task(
                task,
                approval_mode=normalized_mode,
                max_budget_usd=budget,
            )
        )
        if not succeeded:
            raise typer.Exit(code=1)

    @queue_app.command("add")
    def queue_add_cmd(
        task: str = typer.Argument(..., help="Task to run unattended"),
        budget: float = typer.Option(5.0, "--budget", "-b", help="Max budget in USD"),
        root: Optional[Path] = ROOT_OPTION,
    ) -> None:
        """Queue a task for `anka work`."""
        try:
            record = TaskStore().submit(resolve_workspace(root), task, budget)
        except ValueError as exc:
            raise typer.BadParameter(str(exc)) from exc
        RichUIRenderer().console.print(f"[green]✓ Queued[/green] {record.id}")

    @queue_app.command("list")
    def queue_list_cmd(root: Optional[Path] = ROOT_OPTION) -> None:
        """List recent tasks of a workspace."""
        console = RichUIRenderer().console
        records = TaskStore().list(resolve_workspace(root))
        if not records:
            console.print("[dim]No tasks have been queued for this workspace.[/dim]")
            return
        table = Table()
        for column in ("Task", "Status", "Tests", "Cost", "Description"):
            table.add_column(column, no_wrap=column != "Description")
        for record in records:
            table.add_row(
                record.id,
                record.status,
                record.result.get("validation") or "-",
                f"${record.result.get('cost_usd', 0.0):.4f}",
                escape(record.description),
            )
        console.print(table)

    @queue_app.command("show")
    def queue_show_cmd(task_id: str = typer.Argument(..., help="Task ID")) -> None:
        """Show the full record of one task as JSON."""
        try:
            record = TaskStore().get(task_id)
        except KeyError as exc:
            raise typer.BadParameter(f"Unknown task: {task_id}") from exc
        typer.echo(json.dumps(asdict(record), indent=2, ensure_ascii=False))

    @queue_app.command("cancel")
    def queue_cancel_cmd(task_id: str = typer.Argument(..., help="Task ID")) -> None:
        """Cancel a queued task or stop a running one."""
        try:
            record = TaskStore().cancel(task_id)
        except KeyError as exc:
            raise typer.BadParameter(f"Unknown task: {task_id}") from exc
        state = "stopping" if record.cancel_requested else record.status
        RichUIRenderer().console.print(f"{record.id}: {state}")

    @app.command("work")
    def work_cmd(
        root: Optional[Path] = ROOT_OPTION,
        watch: bool = typer.Option(False, "--watch", "-w", help="Keep waiting for new tasks"),
        total_budget: float = typer.Option(
            20.0, "--total-budget", help="Stop after spending this many USD in total"
        ),
        allow_untested: bool = typer.Option(
            False, "--allow-untested", help="Also apply changes that no test could check"
        ),
        model: Optional[str] = typer.Option(None, "--model", "-m", help="Model ID"),
    ) -> None:
        """Run queued tasks unattended, applying only changes whose tests pass."""
        if total_budget <= 0:
            raise typer.BadParameter("Total budget must be greater than zero")
        workspace = resolve_workspace(root)
        console = RichUIRenderer().console

        def make_executor() -> AutonomousExecutor:
            return AutonomousExecutor(
                root_path=workspace,
                console=console,
                model_name=model,
                require_tests=not allow_untested,
            )

        def report(record: TaskRecord) -> None:
            color = "green" if record.status == "succeeded" else "red"
            console.print(f"[{color}]{record.id} {record.status}[/{color}]")

        worker = TaskWorker(
            TaskStore(),
            workspace,
            executor_factory=make_executor,
            max_total_usd=total_budget,
            on_finished=report,
        )

        async def run_worker() -> None:
            running = asyncio.ensure_future(worker.run(watch=watch))
            if os.name == "posix":
                # Service managers stop with SIGTERM; treat it like Ctrl+C.
                asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, running.cancel)
            await running

        console.print(f"[bold cyan]Working[/bold cyan] [dim]{escape(str(workspace))}[/dim]")
        try:
            asyncio.run(run_worker())
        except (KeyboardInterrupt, asyncio.CancelledError):
            console.print("[yellow]Stopped.[/yellow] [dim]Unfinished work stays queued.[/dim]")
        console.print(
            f"{worker.completed} succeeded, {worker.failed} failed, ${worker.spent_usd:.4f} spent"
        )
        if worker.failed:
            raise typer.Exit(code=1)

    @app.command("undo")
    def undo_cmd(
        checkpoint: Optional[str] = typer.Argument(None, help="Checkpoint ID (default: latest)"),
        root: Optional[Path] = ROOT_OPTION,
    ) -> None:
        """Revert the files changed by the last applied task."""
        console = RichUIRenderer().console
        try:
            manifest = CheckpointStore(resolve_workspace(root)).undo(checkpoint)
        except RuntimeError as exc:
            console.print(f"[red]{escape(str(exc))}[/red]")
            raise typer.Exit(code=1) from exc
        console.print(f"[green]✓ Undone:[/green] {escape(manifest['description'])}")
        for entry in manifest["files"]:
            verb = "Restored" if entry["blob"] else "Removed"
            console.print(f"  {verb} {escape(entry['path'])}")

    @app.command("status")
    def status_cmd() -> None:
        """Show system runtime status and active processes."""
        detector = WorkspaceDetector()
        ctx = detector.detect()
        config_mgr = ConfigManager()
        cfg = config_mgr.load_config()

        ui = RichUIRenderer()
        ui.render_console_status_bar(
            ctx=ctx,
            model_name=cfg.models.default_model,
        )

    @app.command("doctor")
    def doctor_cmd() -> None:
        """Check system health, dependencies, and environment configuration."""
        render_checks(RichUIRenderer().console, run_checks(Path.cwd(), CredentialManager()))


def main() -> None:
    if HAS_TYPER and app is not None:
        app()
    else:
        run_interactive_shell()


if __name__ == "__main__":
    main()
