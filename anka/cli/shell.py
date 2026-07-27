"""
Interactive AI Operating System Console Shell Engine for Anka AIOS
"""

import asyncio
import os
import shutil
import subprocess
from datetime import datetime, timezone
from typing import Dict, List

from rich.console import Console
from rich.table import Table

from anka.cli.chat_engine import ChatEngine
from anka.cli.config import ConfigManager
from anka.cli.context import WorkspaceDetector
from anka.cli.credentials import CredentialManager
from anka.cli.ui import (
    ComposerState,
    InteractionMode,
    RichUIRenderer,
    TerminalComposer,
)
from anka.execution.autonomous import AutonomousExecutor
from anka.gateway import AIGateway
from anka.intent import IntentCategory, IntentRouter
from anka.kernel import ProcessManager


class AnkaInteractiveShell:
    """Interactive AI Operating System Console for Anka AIOS."""

    def __init__(self) -> None:
        self.console = Console()
        self.config_mgr = ConfigManager()
        self.cfg = self.config_mgr.load_config()
        self.cred_mgr = CredentialManager()
        self.gateway = AIGateway(credential_manager=self.cred_mgr)
        self.detector = WorkspaceDetector()
        self.approval_mode = "Safe"
        self.active_model_override = ""
        workspace = self.detector.detect()
        self.composer = TerminalComposer(
            state=ComposerState(
                workspace_name=workspace.root_path.name,
                git_branch=workspace.git_branch,
                model_name=self._resolve_active_model_name(),
                max_budget_usd=self.cfg.budget.max_usd_per_task,
                approval_mode=self.approval_mode,
            ),
            root_path=workspace.root_path,
            console=self.console,
            on_mode_change=self._on_interaction_mode_change,
            on_approval_change=self._on_approval_mode_change,
        )
        self._prompt_session = self.composer.session
        self.intent_router = IntentRouter(gateway=self.gateway)
        self.autonomous_executor = AutonomousExecutor(
            console=self.console,
            gateway=self.gateway,
            input_reader=self._read_input_async,
        )
        self.ui = RichUIRenderer(self.console)
        self.chat_engine = ChatEngine(
            self.console,
            gateway=self.gateway,
            credential_manager=self.cred_mgr,
            on_model_resolved=self.composer.set_model,
        )
        self.pm = ProcessManager()
        self.event_journal: List[Dict[str, str]] = []

    def _read_input(self, prompt: str) -> str:
        """Read top-level shell input."""
        if hasattr(self, "composer"):
            return self.composer.read()
        if self._prompt_session is not None:
            return self._prompt_session.prompt(prompt)
        return input(prompt)

    async def _read_input_async(self, prompt: str) -> str:
        """Read nested task input without starting another event loop."""
        if hasattr(self, "composer"):
            return await self.composer.read_async(prompt)
        if self._prompt_session is not None:
            return await self._prompt_session.prompt_async(prompt)
        return await asyncio.to_thread(input, prompt)

    def _on_interaction_mode_change(self, mode: InteractionMode) -> None:
        if hasattr(self, "event_journal"):
            self.log_event(f"Interaction mode changed to {mode.value}")

    def _on_approval_mode_change(self, approval_mode: str) -> None:
        self.approval_mode = approval_mode
        if hasattr(self, "event_journal"):
            self.log_event(f"Approval mode changed to {approval_mode}")

    def _resolve_active_model_name(self) -> str:
        if self.active_model_override:
            return self.active_model_override
        configured_model = os.environ.get("ANKA_MODEL", "").strip()
        if configured_model:
            return configured_model
        creds = self.cred_mgr.load_credentials()
        if creds.openrouter_api_key:
            return "openrouter/free"
        elif creds.anthropic_api_key:
            return "claude-3-5-sonnet"
        elif creds.openai_api_key:
            return "gpt-4o"
        elif creds.deepseek_api_key:
            return "deepseek-v3"
        return "llama3.3:70b"

    def log_event(self, event_text: str) -> None:
        now_str = datetime.now(timezone.utc).strftime("%H:%M:%S")
        self.event_journal.append({"time": now_str, "event": event_text})

    def start(self) -> None:
        """Start the interactive AIOS console loop."""
        os.system("clear" if os.name == "posix" else "cls")
        ws_ctx = self.detector.detect()

        self.log_event("Anka AIOS Kernel initialized")
        self.log_event("Workspace context indexed")
        self.composer.state.git_branch = ws_ctx.git_branch
        self.composer.state.model_name = self._resolve_active_model_name()
        self.composer.render_welcome()

        while True:
            try:
                user_input = self._read_input("Anka > ").strip()
                if not user_input:
                    continue

                if user_input in ("/exit", "exit", "quit", ":q"):
                    self.log_event("Console session terminated")
                    self.console.print("\n[dim]Disconnecting from Anka AIOS Kernel. Goodbye![/dim]")
                    break

                elif user_input == "/clear":
                    os.system("clear" if os.name == "posix" else "cls")
                    self.composer.render_welcome()
                    continue

                elif user_input in ("/status", "/info"):
                    self.ui.render_console_status_bar(
                        ctx=self.detector.detect(),
                        model_name=self._resolve_active_model_name(),
                    )
                    continue

                elif user_input == "/config":
                    self._show_config()
                    continue

                elif user_input == "/models":
                    self._show_models()
                    continue

                elif user_input == "/tools":
                    self._show_tools()
                    continue

                elif user_input == "/processes":
                    self._show_processes()
                    continue

                elif user_input == "/events":
                    self.ui.render_event_log(self.event_journal)
                    continue

                elif user_input == "/help":
                    self._show_help()
                    continue

                elif user_input == "/doctor":
                    self._run_doctor()
                    continue

                elif user_input == "/plan":
                    self.composer.set_interaction_mode(InteractionMode.PLAN)
                    self.console.print(
                        "[cyan]Plan mode[/cyan] [dim]No files will be changed.[/dim]\n"
                    )
                    continue

                elif user_input == "/act":
                    self.composer.set_interaction_mode(InteractionMode.ACT)
                    self.console.print(
                        f"[cyan]Act mode[/cyan] [dim]Approval policy: {self.approval_mode}.[/dim]\n"
                    )
                    continue

                elif user_input.startswith("/model"):
                    self._set_session_model(user_input)
                    continue

                elif user_input.startswith("/mode"):
                    parts = user_input.split()
                    if len(parts) > 1 and parts[1].capitalize() in (
                        "Interactive",
                        "Safe",
                        "Autonomous",
                        "Unrestricted",
                    ):
                        self.approval_mode = parts[1].capitalize()
                        self.composer.set_approval_mode(self.approval_mode)
                        self.console.print(
                            f"[bold green]✓ Approval Mode changed to: {self.approval_mode}[/bold green]\n"
                        )
                    else:
                        self.console.print(
                            "[yellow]Modes: Interactive, Safe, Autonomous, Unrestricted[/yellow]\n"
                        )
                    continue

                # Process task / prompt through Intent Router & Execution Engine
                self._process_user_request(user_input)

            except (KeyboardInterrupt, EOFError):
                self.console.print("\n[dim]Disconnecting from Anka AIOS Kernel. Goodbye![/dim]")
                break

    def _process_user_request(self, user_input: str) -> None:
        decision = asyncio.run(self.intent_router.classify_intent(user_input))
        self.log_event(f"Request: '{user_input}' (intent={decision.category.value})")

        if decision.category == IntentCategory.CODING:
            # Autonomous execution mode for file/directory generation & coding tasks
            approval_mode = (
                "PlanOnly"
                if self.composer.state.interaction_mode == InteractionMode.PLAN
                else self.approval_mode
            )
            asyncio.run(
                self.autonomous_executor.execute_autonomous_task(
                    user_input,
                    approval_mode=approval_mode,
                )
            )
        else:
            asyncio.run(
                self.chat_engine.respond(
                    user_input,
                    model_name=self._resolve_active_model_name(),
                )
            )
            self.console.print()

    def _show_config(self) -> None:
        table = Table(title="⚙️ Anka AIOS Configuration & Credentials Matrix", expand=True)
        table.add_column("Setting / Parameter", style="cyan", no_wrap=True)
        table.add_column("Active Value", style="bold green")

        creds = self.cred_mgr.load_credentials()
        configured = self.cred_mgr.list_configured_providers()

        table.add_row("Workspace Config File", str(self.config_mgr.workspace_config_path))
        table.add_row("Global Config File", str(self.config_mgr.global_config_path))
        table.add_row("Credentials Vault", str(self.cred_mgr.credentials_file))
        table.add_row("Active Theme", self.cfg.ui.theme)
        table.add_row("Default Model", self.cfg.models.default_model)
        table.add_row("Max USD Budget", f"${self.cfg.budget.max_usd_per_task:.2f}")
        table.add_row("Approval Mode", self.approval_mode)
        table.add_row(
            "Configured Providers",
            ", ".join(configured) if configured else "None (Run `anka login`)",
        )
        table.add_row(
            "OpenRouter Key", "Configured (0600)" if creds.openrouter_api_key else "Not Set"
        )
        table.add_row(
            "Anthropic Key", "Configured (0600)" if creds.anthropic_api_key else "Not Set"
        )
        table.add_row("OpenAI Key", "Configured (0600)" if creds.openai_api_key else "Not Set")
        table.add_row("Ollama Host", creds.ollama_host)

        self.console.print(table)
        self.console.print()

    def _set_session_model(self, user_input: str) -> None:
        parts = user_input.split(maxsplit=1)
        if len(parts) == 1:
            self.console.print(
                f"[cyan]Active model:[/cyan] {self._resolve_active_model_name()}\n"
                "[dim]Usage: /model <model-id>[/dim]\n"
            )
            return
        model_name = parts[1].strip()
        if model_name not in self.gateway.SUPPORTED_MODELS:
            self.console.print(
                f"[yellow]Unknown model:[/yellow] {model_name}\n"
                "[dim]Use /models to inspect supported model IDs.[/dim]\n"
            )
            return
        self.active_model_override = model_name
        self.composer.set_model(model_name)
        self.log_event(f"Session model changed to {model_name}")
        self.console.print(f"[green]Session model changed:[/green] {model_name}\n")

    def _show_models(self) -> None:
        table = Table(title="🤖 Anka AI Gateway Model Registry", expand=True)
        table.add_column("Model ID", style="cyan", no_wrap=True)
        table.add_column("Provider", style="yellow")
        table.add_column("Status", style="bold green")

        configured = set(self.cred_mgr.list_configured_providers())
        for model_id, provider in self.gateway.SUPPORTED_MODELS.items():
            if provider in configured:
                status_str = "[bold green]Configured[/bold green]"
            elif provider == "ollama":
                status_str = "[dim]Local endpoint not verified[/dim]"
            else:
                status_str = "[dim yellow]Requires `anka login`[/dim yellow]"
            table.add_row(model_id, provider, status_str)

        self.console.print(table)
        self.console.print()

    def _show_tools(self) -> None:
        table = Table(title="Available tools", expand=True)
        table.add_column("Tool Name", style="cyan", no_wrap=True)
        table.add_column("Category", style="magenta")
        table.add_column("Default policy", style="bold green")

        tools_info = [
            ("filesystem", "Workspace", "Reads allowed; writes require task approval"),
            ("git", "Version control", "Read-only; commits disabled"),
            ("terminal", "Process", "Disabled until explicitly authorized"),
            ("python_exec", "Interpreter", "Disabled until explicitly authorized"),
        ]

        for name, category, perm in tools_info:
            table.add_row(name, category, perm)

        self.console.print(table)
        self.console.print()

    def _show_help(self) -> None:
        p = self.ui.theme_engine.palette
        self.console.print(f"\n[bold {p.primary}]AIOS Console Commands:[/bold {p.primary}]")
        self.console.print(
            "  [cyan]/config[/cyan]    - Display system settings, credentials & active providers"
        )
        self.console.print(
            "  [cyan]/models[/cyan]    - List all supported LLM models & readiness status"
        )
        self.console.print(
            "  [cyan]/tools[/cyan]     - List available tools and their default policy"
        )
        self.console.print("  [cyan]/status[/cyan]    - Display workspace and model status")
        self.console.print("  [cyan]/processes[/cyan] - Inspect task processes")
        self.console.print("  [cyan]/events[/cyan]    - View session events")
        self.console.print(
            "  [cyan]/mode[/cyan]      - Change approval mode (Interactive | Safe | Autonomous | Unrestricted)"
        )
        self.console.print("  [cyan]/model[/cyan]     - Show or select the session model")
        self.console.print("  [cyan]/plan[/cyan]      - Plan without writing files")
        self.console.print("  [cyan]/act[/cyan]       - Enable approved workspace changes")
        self.console.print("  [cyan]/doctor[/cyan]    - Check system health & dependencies")
        self.console.print("  [cyan]/clear[/cyan]     - Clear screen and redraw console header")
        self.console.print("  [cyan]/help[/cyan]      - Show this help menu")
        self.console.print("  [cyan]/exit[/cyan]      - Disconnect from AIOS console\n")
        self.console.print(
            "  [dim]Tab Plan/Act · Shift+Tab approval · Ctrl+P commands · "
            "@ files · Esc+Enter newline[/dim]\n"
        )

    def _show_processes(self) -> None:
        procs = self.pm.list_processes(active_only=False)
        proc_list = [
            {
                "pid": p.pid,
                "ppid": p.ppid,
                "agent_type": p.agent_type,
                "state": p.state.name,
                "task": p.metadata.get("task", "Active Kernel Task"),
            }
            for p in procs
        ]
        if proc_list:
            self.ui.render_process_monitor_table(proc_list)
        else:
            self.console.print("[dim]No task processes have been created in this session.[/dim]\n")

    def _run_doctor(self) -> None:
        cred_mgr = CredentialManager()
        workspace = self.detector.detect().root_path
        self.console.print(f"[bold green]✓ Workspace:[/bold green] {workspace}")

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
            self.console.print("[bold green]✓ Git repository:[/bold green] Detected")
        elif git_path:
            self.console.print("[yellow]! Git repository:[/yellow] Not detected")
        else:
            self.console.print("[yellow]! Git:[/yellow] Not installed")

        configured = cred_mgr.list_configured_providers()
        if configured:
            self.console.print(
                f"[bold green]✓ Model providers:[/bold green] {', '.join(sorted(configured))}"
            )
        else:
            self.console.print(
                "[yellow]! Model providers:[/yellow] "
                "Not configured (run `anka login --provider openrouter`)"
            )
        self.console.print()
