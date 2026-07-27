"""Interactive terminal composer for the Anka shell."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Iterable, Optional

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.cursor_shapes import CursorShape, SimpleCursorShapeConfig
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.styles import Style
from rich.align import Align
from rich.console import Console
from rich.text import Text

from anka.context.builder import WorkspaceContextBuilder


class InteractionMode(str, Enum):
    """Controls whether coding requests may apply changes."""

    PLAN = "Plan"
    ACT = "Act"


@dataclass
class ComposerState:
    """User-visible state rendered around the prompt."""

    workspace_name: str
    git_branch: str
    model_name: str
    max_budget_usd: float
    interaction_mode: InteractionMode = InteractionMode.ACT
    approval_mode: str = "Safe"

    def toggle_interaction_mode(self) -> InteractionMode:
        self.interaction_mode = (
            InteractionMode.PLAN
            if self.interaction_mode == InteractionMode.ACT
            else InteractionMode.ACT
        )
        return self.interaction_mode

    def cycle_approval_mode(self) -> str:
        self.approval_mode = "Autonomous" if self.approval_mode == "Safe" else "Safe"
        return self.approval_mode


COMMANDS = {
    "/help": "Commands and keyboard shortcuts",
    "/model": "Show or select the session model",
    "/models": "Available model providers",
    "/plan": "Inspect and plan without writing files",
    "/act": "Allow approved workspace changes",
    "/mode": "Set the approval policy",
    "/status": "Workspace and model status",
    "/config": "Resolved configuration",
    "/tools": "Available tools and policies",
    "/processes": "Task process state",
    "/events": "Session event journal",
    "/doctor": "Environment diagnostics",
    "/clear": "Clear and redraw the Anka console",
    "/exit": "End the session",
}


class AnkaCompleter(Completer):
    """Complete slash commands and repository file mentions."""

    def __init__(
        self,
        file_paths: Iterable[str] = (),
        commands: Optional[dict[str, str]] = None,
    ) -> None:
        self.file_paths = tuple(sorted(dict.fromkeys(file_paths)))
        self.commands = commands or COMMANDS

    def get_completions(
        self,
        document: Document,
        complete_event: CompleteEvent,
    ) -> Iterable[Completion]:
        del complete_event
        text = document.text_before_cursor

        if text.startswith("/") and " " not in text:
            prefix = text.lower()
            for command, description in self.commands.items():
                if command.startswith(prefix):
                    yield Completion(
                        command,
                        start_position=-len(text),
                        display=command,
                        display_meta=description,
                    )
            return

        token = text.rsplit(maxsplit=1)[-1] if text else ""
        if not token.startswith("@"):
            return

        prefix = token[1:]
        for path in self.file_paths:
            if prefix.lower() in path.lower():
                yield Completion(
                    path,
                    start_position=-len(prefix),
                    display=f"@{path}",
                    display_meta="workspace file",
                )


class TerminalComposer:
    """Cline-inspired prompt surface with Anka-specific controls."""

    WIDE_LOGO = (
        "          ╲       ╱",
        "       ╲   ╲  ◆  ╱   ╱",
        "        ╲___╲╱ ╲╱___╱",
        "            ╱ ╲",
        "         A  N  K  A",
    )

    def __init__(
        self,
        state: ComposerState,
        root_path: Path,
        console: Optional[Console] = None,
        on_mode_change: Optional[Callable[[InteractionMode], None]] = None,
        on_approval_change: Optional[Callable[[str], None]] = None,
        *,
        prompt_input=None,
        prompt_output=None,
    ) -> None:
        self.state = state
        self.root_path = root_path.resolve()
        self.console = console or Console()
        self.on_mode_change = on_mode_change
        self.on_approval_change = on_approval_change
        self.completer = AnkaCompleter(
            WorkspaceContextBuilder(self.root_path).list_files(limit=100)
        )
        self.key_bindings = self._create_key_bindings()
        self.style = Style.from_dict(
            {
                "prompt": "bold #5cc8ff",
                "placeholder": "italic #6c7086",
                "continuation": "#45475a",
                "rprompt.active": "bold #5cc8ff",
                "rprompt.inactive": "#6c7086",
                "rprompt.hint": "#585b70",
                "bottom-toolbar": "bg:#181825 #a6adc8",
                "toolbar.model": "bg:#181825 bold #89b4fa",
                "toolbar.repo": "bg:#181825 bold #f5f5f5",
                "toolbar.safe": "bg:#181825 #a6e3a1",
                "toolbar.autonomous": "bg:#181825 #f9e2af",
                "toolbar.muted": "bg:#181825 #6c7086",
                "completion-menu.completion": "bg:#1e1e2e #cdd6f4",
                "completion-menu.completion.current": "bg:#313244 bold #5cc8ff",
                "completion-menu.meta.completion": "bg:#1e1e2e #6c7086",
                "completion-menu.meta.completion.current": "bg:#313244 #a6adc8",
            }
        )
        self.session = PromptSession(
            message=FormattedText([("class:prompt", "❯ ")]),
            multiline=True,
            wrap_lines=True,
            completer=self.completer,
            complete_while_typing=True,
            complete_in_thread=True,
            reserve_space_for_menu=6,
            history=InMemoryHistory(),
            enable_history_search=True,
            prompt_continuation=self._continuation_prompt,
            placeholder=FormattedText(
                [("class:placeholder", "Ask Anka to build, explain, or fix…")]
            ),
            rprompt=self._mode_indicator,
            bottom_toolbar=self._bottom_toolbar,
            key_bindings=self.key_bindings,
            style=self.style,
            cursor=SimpleCursorShapeConfig(CursorShape.BLINKING_BEAM),
            input=prompt_input,
            output=prompt_output,
        )

    def render_welcome(self) -> None:
        """Render the responsive Anka wordmark and composer help."""
        self.console.print()
        if self.console.width < 64:
            self.console.print(Align.center(Text("◆  ANKA", style="bold cyan")))
        else:
            logo = Text("\n".join(self.WIDE_LOGO), style="bold cyan")
            self.console.print(Align.center(logo))
        self.console.print()
        self.console.print(Align.center(Text("What are we building today?", style="bold white")))
        self.console.print(
            Align.center(
                Text(
                    "/ commands   @ files   Ctrl+P menu   Esc+Enter newline",
                    style="dim",
                )
            )
        )
        self.console.print()

    def read(self) -> str:
        """Read one top-level request with the full composer."""
        return self.session.prompt()

    async def read_async(self, message: str) -> str:
        """Read nested input without starting another event loop."""
        return await self.session.prompt_async(
            message=FormattedText([("class:prompt", message)]),
            multiline=False,
            placeholder=None,
            rprompt=None,
        )

    def set_model(self, model_name: str) -> None:
        self.state.model_name = model_name

    def set_approval_mode(self, approval_mode: str) -> None:
        self.state.approval_mode = approval_mode

    def set_interaction_mode(self, mode: InteractionMode) -> None:
        self.state.interaction_mode = mode
        if self.on_mode_change is not None:
            self.on_mode_change(mode)

    def _create_key_bindings(self) -> KeyBindings:
        bindings = KeyBindings()

        @bindings.add("enter")
        def submit(event) -> None:
            buffer = event.current_buffer
            if buffer.complete_state is not None:
                completion = buffer.complete_state.current_completion
                if completion is not None:
                    buffer.apply_completion(completion)
                    return
                buffer.cancel_completion()
            buffer.validate_and_handle()

        @bindings.add("escape", "enter")
        @bindings.add("c-j")
        def insert_newline(event) -> None:
            event.current_buffer.insert_text("\n")

        @bindings.add("tab")
        def toggle_mode_or_complete(event) -> None:
            buffer = event.current_buffer
            if buffer.complete_state is not None:
                buffer.complete_next()
                return
            token = buffer.document.get_word_before_cursor(WORD=True)
            if token.startswith(("/", "@")):
                buffer.start_completion(select_first=False)
                return
            mode = self.state.toggle_interaction_mode()
            if self.on_mode_change is not None:
                self.on_mode_change(mode)
            event.app.invalidate()

        @bindings.add("s-tab")
        def cycle_approval(event) -> None:
            approval_mode = self.state.cycle_approval_mode()
            if self.on_approval_change is not None:
                self.on_approval_change(approval_mode)
            event.app.invalidate()

        @bindings.add("c-p")
        def open_command_menu(event) -> None:
            buffer = event.current_buffer
            if not buffer.text:
                buffer.insert_text("/")
            buffer.start_completion(select_first=False)

        @bindings.add("c-l")
        def clear_display(event) -> None:
            event.app.renderer.clear()

        @bindings.add("c-c")
        def clear_or_interrupt(event) -> None:
            if event.current_buffer.text:
                event.current_buffer.reset()
            else:
                event.app.exit(exception=KeyboardInterrupt())

        @bindings.add("c-d")
        def delete_or_exit(event) -> None:
            if event.current_buffer.text:
                event.current_buffer.delete()
            else:
                event.app.exit(exception=EOFError())

        return bindings

    @staticmethod
    def _continuation_prompt(width: int, line_number: int, is_soft_wrap: bool):
        del line_number, is_soft_wrap
        return FormattedText([("class:continuation", "·".rjust(width))])

    def _mode_indicator(self):
        plan_style = (
            "class:rprompt.active"
            if self.state.interaction_mode == InteractionMode.PLAN
            else "class:rprompt.inactive"
        )
        act_style = (
            "class:rprompt.active"
            if self.state.interaction_mode == InteractionMode.ACT
            else "class:rprompt.inactive"
        )
        return FormattedText(
            [
                (
                    plan_style,
                    "● Plan" if self.state.interaction_mode == InteractionMode.PLAN else "○ Plan",
                ),
                ("class:rprompt.hint", "  "),
                (
                    act_style,
                    "● Act" if self.state.interaction_mode == InteractionMode.ACT else "○ Act",
                ),
                ("class:rprompt.hint", "  Tab"),
            ]
        )

    def _bottom_toolbar(self):
        width = shutil.get_terminal_size((120, 24)).columns
        approval_style = (
            "class:toolbar.autonomous"
            if self.state.approval_mode == "Autonomous"
            else "class:toolbar.safe"
        )
        if width < 90:
            return FormattedText(
                [
                    ("class:toolbar.model", f" {self.state.model_name}"),
                    ("class:toolbar.muted", " · "),
                    ("class:toolbar.repo", self.state.git_branch),
                    ("class:toolbar.muted", " · "),
                    (approval_style, self.state.approval_mode),
                    ("class:toolbar.muted", " ⇧Tab "),
                ]
            )
        return FormattedText(
            [
                ("class:toolbar.model", f" {self.state.model_name} "),
                ("class:toolbar.muted", " • "),
                (
                    "class:toolbar.repo",
                    f"{self.state.workspace_name} ({self.state.git_branch})",
                ),
                ("class:toolbar.muted", " • "),
                ("class:toolbar.muted", f"budget ≤ ${self.state.max_budget_usd:.2f}"),
                ("class:toolbar.muted", " • "),
                (approval_style, self.state.approval_mode),
                ("class:toolbar.muted", " (Shift+Tab) "),
            ]
        )
