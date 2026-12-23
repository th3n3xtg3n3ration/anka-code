"""Interactive terminal composer for the Anka shell."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Dict, Iterable, Optional

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import CompleteEvent, Completer, Completion
from prompt_toolkit.cursor_shapes import CursorShape, SimpleCursorShapeConfig
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import FileHistory, History, InMemoryHistory
from prompt_toolkit.input.typeahead import clear_typeahead
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.styles import Style
from rich.console import Console
from rich.markup import escape

from anka import __version__
from anka.cli.commands import COMMANDS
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
    tokens: int = 0
    cost_usd: float = 0.0
    queued: int = 0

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


class AnkaCompleter(Completer):
    """Complete slash commands, their arguments, and workspace files."""

    def __init__(
        self,
        file_paths: Iterable[str] = (),
        arguments: Optional[Dict[str, Callable[[], Iterable[str]]]] = None,
    ) -> None:
        self.set_files(file_paths)
        self.arguments = arguments or {}

    def set_files(self, file_paths: Iterable[str]) -> None:
        self.file_paths = tuple(sorted(dict.fromkeys(file_paths)))

    def get_completions(
        self,
        document: Document,
        complete_event: CompleteEvent,
    ) -> Iterable[Completion]:
        del complete_event
        text = document.text_before_cursor
        if text.startswith("/") and " " not in text:
            for command in COMMANDS.values():
                if command.name.startswith(text.lower()):
                    yield Completion(
                        command.name,
                        start_position=-len(text),
                        display=f"{command.name} {command.usage}".strip(),
                        display_meta=command.description,
                    )
            return

        name, _, argument = text.partition(" ")
        if name in self.arguments and " " not in argument:
            for value in self.arguments[name]():
                if value.lower().startswith(argument.lower()):
                    yield Completion(value, start_position=-len(argument))
            return

        token = text.rsplit(maxsplit=1)[-1] if text and not text[-1].isspace() else ""
        if not token.startswith("@"):
            return
        prefix = token[1:].lower()
        # Prefer names that start with the text over paths that merely contain it.
        matches = [path for path in self.file_paths if prefix in path.lower()]
        matches.sort(key=lambda path: not path.rsplit("/", 1)[-1].lower().startswith(prefix))
        for path in matches[:50]:
            yield Completion(path, start_position=-len(prefix), display=f"@{path}")


class TerminalComposer:
    """The prompt, its keys, and the status bar."""

    def __init__(
        self,
        state: ComposerState,
        root_path: Path,
        console: Optional[Console] = None,
        on_mode_change: Optional[Callable[[InteractionMode], None]] = None,
        on_approval_change: Optional[Callable[[str], None]] = None,
        *,
        arguments: Optional[Dict[str, Callable[[], Iterable[str]]]] = None,
        history_path: Optional[Path] = None,
        prompt_input=None,
        prompt_output=None,
    ) -> None:
        self.state = state
        self.root_path = root_path.resolve()
        self.console = console or Console()
        self.on_mode_change = on_mode_change
        self.on_approval_change = on_approval_change
        self.completer = AnkaCompleter(arguments=arguments)
        self.refresh_files()
        self.key_bindings = self._create_key_bindings()
        self.style = Style.from_dict(
            {
                "prompt": "bold #5cc8ff",
                "placeholder": "italic #6c7086",
                "continuation": "#45475a",
                "bottom-toolbar": "noreverse bg:#181825 #a6adc8",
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
        self._prompt_input = prompt_input
        self._prompt_output = prompt_output
        self.session: PromptSession[str] = PromptSession(
            message=FormattedText([("class:prompt", "❯ ")]),
            multiline=True,
            wrap_lines=True,
            completer=self.completer,
            complete_while_typing=True,
            complete_in_thread=True,
            reserve_space_for_menu=6,
            history=self._open_history(history_path),
            # History search would silently turn completion while typing off.
            enable_history_search=False,
            prompt_continuation=self._continuation_prompt,
            placeholder=FormattedText(
                [("class:placeholder", "Ask a question or describe a change · / for commands")]
            ),
            # A submitted prompt should leave one clean line in the scrollback.
            bottom_toolbar=self._bottom_toolbar,
            key_bindings=self.key_bindings,
            style=self.style,
            cursor=SimpleCursorShapeConfig(CursorShape.BLINKING_BEAM),
            input=prompt_input,
            output=prompt_output,
        )

    def refresh_files(self) -> None:
        """Re-read the workspace so new files can be mentioned."""
        self.completer.set_files(WorkspaceContextBuilder(self.root_path).list_files(limit=2_000))

    def _discard_typeahead(self) -> None:
        """Drop keys pressed before a question appeared, so they cannot answer it."""
        if self._prompt_input is not None or not sys.stdin.isatty():
            return
        clear_typeahead(self.session.app.input)
        try:
            import termios
        except ImportError:  # Windows
            return
        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)

    @staticmethod
    def _open_history(path: Optional[Path]) -> History:
        if path is None:
            return InMemoryHistory()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Prompts may quote private code, so nobody else may read them.
            os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        except OSError:
            return InMemoryHistory()
        return FileHistory(str(path))

    def render_welcome(self, notice: str = "") -> None:
        """Show where Anka is running, with what, and how to begin."""
        state = self.state
        home = str(Path.home())
        location = str(self.root_path)
        if location == home or location.startswith(home + os.sep):
            location = "~" + location[len(home) :]
        self.console.print()
        self.console.print(
            f"[bold cyan]◆ ANKA[/bold cyan] [dim]{__version__}[/dim]", highlight=False
        )
        self.console.print(
            f"  [dim]workspace[/dim]  {escape(location)} [dim]({escape(state.git_branch)})[/dim]",
            highlight=False,
        )
        self.console.print(f"  [dim]model[/dim]      {escape(state.model_name)}", highlight=False)
        if notice:
            self.console.print(f"  [yellow]{escape(notice)}[/yellow]")
        self.console.print(
            "\n  [dim]/ commands · @ files · ! shell · Tab plan/act · /help[/dim]\n",
            highlight=False,
        )

    def read(self) -> str:
        """Read one top-level request with the full composer."""
        return self.session.prompt()

    async def read_async(self, message: str) -> str:
        """Read nested input without starting another event loop.

        A separate session keeps "y" out of the history and, because prompt
        settings persist between calls, the main prompt's settings intact.
        """
        self._discard_typeahead()
        nested: PromptSession[str] = PromptSession(
            style=self.style, input=self._prompt_input, output=self._prompt_output
        )
        return await nested.prompt_async(
            message=FormattedText([("class:prompt", message)]),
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
                    # "/status" needs nothing more; "/model" and files may.
                    command = COMMANDS.get(buffer.text)
                    if command is None or command.usage:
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
            if buffer.text.startswith("/") or token.startswith("@"):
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

    def _bottom_toolbar(self) -> FormattedText:
        state = self.state
        width = shutil.get_terminal_size((120, 24)).columns
        muted, separator = "class:toolbar.muted", ("class:toolbar.muted", " · ")
        planning = state.interaction_mode == InteractionMode.PLAN
        unattended = state.approval_mode == "Autonomous"
        model = state.model_name
        if len(model) > 28:
            model = model[:27] + "…"
        parts = [
            ("class:toolbar.repo", " Plan" if planning else " Act"),
            (muted, " Tab") if width >= 90 else (muted, ""),
            separator,
            (
                "class:toolbar.autonomous" if unattended else "class:toolbar.safe",
                "autonomous: writes without asking"
                if unattended and width >= 90
                else state.approval_mode.lower(),
            ),
            (muted, " ⇧Tab") if width >= 90 else (muted, ""),
            separator,
            ("class:toolbar.model", model),
        ]
        if width >= 70:
            parts += [separator, (muted, f"{state.workspace_name} ({state.git_branch})")]
        if state.tokens:
            parts += [separator, (muted, f"{state.tokens:,} tok ${state.cost_usd:.4f}")]
        if state.queued:
            parts += [separator, ("class:toolbar.autonomous", f"{state.queued} queued")]
        return FormattedText(parts)
