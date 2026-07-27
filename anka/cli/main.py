"""
Anka AIOS Production Typer CLI Application
"""

import asyncio
import shutil
import subprocess
import sys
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
from anka.cli.shell import AnkaInteractiveShell
from anka.cli.ui import RichUIRenderer
from anka.execution.autonomous import AutonomousExecutor

if HAS_TYPER:
    app = typer.Typer(
        name="anka",
        help="Anka AIOS - Autonomous Software Engineering Platform CLI",
        add_completion=True,
        no_args_is_help=False,
    )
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
                f"[bold green]✓ Securely saved API key for provider '{p}' to ~/.anka/credentials.json (mode 0600)[/bold green]"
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
    ) -> None:
        """Run an autonomous software engineering task against a workspace."""
        ui = RichUIRenderer()

        if budget <= 0:
            raise typer.BadParameter("Budget must be greater than zero")
        normalized_mode = approval_mode.strip().capitalize()
        if normalized_mode not in {"Safe", "Autonomous"}:
            raise typer.BadParameter("Approval mode must be Safe or Autonomous")
        workspace = (root or Path.cwd()).expanduser().resolve()
        if not workspace.is_dir():
            raise typer.BadParameter(f"Workspace does not exist: {workspace}")

        ui.console.print()
        ui.console.print("[bold cyan]Task[/bold cyan]")
        ui.console.print(f"  [bold white]{escape(task)}[/bold white]")
        ui.console.print(
            f"  [dim]{escape(str(workspace))} · {normalized_mode} mode · "
            f"${budget:.2f} budget[/dim]\n"
        )

        executor = AutonomousExecutor(root_path=workspace, console=ui.console)
        succeeded = asyncio.run(
            executor.execute_autonomous_task(
                task,
                approval_mode=normalized_mode,
                max_budget_usd=budget,
            )
        )
        if not succeeded:
            raise typer.Exit(code=1)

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
        ui = RichUIRenderer()
        cred_mgr = CredentialManager()
        workspace = Path.cwd()
        ui.console.print(
            f"[bold green]✓ Python:[/bold green] "
            f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        )
        ui.console.print(f"[bold green]✓ Workspace:[/bold green] {workspace}")

        git_path = shutil.which("git")
        in_repository = False
        if git_path:
            result = subprocess.run(
                [git_path, "rev-parse", "--is-inside-work-tree"],
                cwd=workspace,
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            in_repository = result.returncode == 0
        if in_repository:
            ui.console.print("[bold green]✓ Git repository:[/bold green] Detected")
        elif git_path:
            ui.console.print("[yellow]! Git repository:[/yellow] Not detected in this workspace")
        else:
            ui.console.print("[yellow]! Git:[/yellow] Not installed")

        configured_providers = cred_mgr.list_configured_providers()
        if configured_providers:
            ui.console.print(
                "[bold green]✓ Model providers:[/bold green] "
                f"{', '.join(sorted(configured_providers))}"
            )
        else:
            ui.console.print(
                "[yellow]! Model providers:[/yellow] "
                "Not configured (run `anka login --provider openrouter`)"
            )


def main() -> None:
    if HAS_TYPER and app is not None:
        app()
    else:
        run_interactive_shell()


if __name__ == "__main__":
    main()
