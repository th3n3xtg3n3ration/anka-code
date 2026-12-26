# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console's input box."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from prompt_toolkit.application import Application
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.completion import CompleteEvent, Completer, Completion, ThreadedCompleter
from prompt_toolkit.cursor_shapes import CursorShape, SimpleCursorShapeConfig
from prompt_toolkit.document import Document
from prompt_toolkit.enums import EditingMode
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import StyleAndTextTuples
from prompt_toolkit.history import FileHistory, History, InMemoryHistory
from prompt_toolkit.input.typeahead import clear_typeahead
from prompt_toolkit.key_binding import KeyBindings, merge_key_bindings
from prompt_toolkit.key_binding.bindings.auto_suggest import load_auto_suggest_bindings
from prompt_toolkit.key_binding.vi_state import InputMode
from prompt_toolkit.layout import AnyContainer, ConditionalContainer, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.processors import (
    AfterInput,
    AppendAutoSuggestion,
    ConditionalProcessor,
)
from prompt_toolkit.output import ColorDepth
from prompt_toolkit.styles import DynamicStyle, Style
from rich.cells import cell_len
from rich.console import Console
from rich.padding import Padding
from rich.rule import Rule
from rich.text import Text

from anka.cli.commands import COMMAND_LIST, COMMANDS, COMMON, KEYS, find_commands
from anka.cli.language import t
from anka.cli.ui import drafts
from anka.cli.ui.mascot import HEIGHT, WIDTH, picture
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import Menu, Option, menu_style
from anka.cli.ui.style import clip, gutter, pad, printable
from anka.workspace_index import WorkspaceIndex

# The box is drawn below the output and needs no cursor position. Asking for it
# delays the first prompt and prints a warning in terminals that do not answer.
os.environ.setdefault("PROMPT_TOOLKIT_NO_CPR", "1")


class InteractionMode(str, Enum):
    """Controls whether coding requests may apply changes."""

    PLAN = "Plan"
    ACT = "Act"


# Narrower windows keep their columns for text.
MASCOT_COLUMNS = 60
HINTS = (
    ("/", "commands"),
    ("@", "mention a file"),
    ("!", "run a shell command"),
    ("/theme", "colors and mascot"),
)
MODES = {
    "ask": "asks before edits",
    "auto": "edits without asking",
    "plan": "only plans, changes nothing",
}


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
    # How full the model's context is, from 0 to 1.
    context: float = 0.0

    @property
    def mode(self) -> str:
        """The single answer to "what happens to my files?"."""
        if self.interaction_mode == InteractionMode.PLAN:
            return "plan"
        return "auto" if self.approval_mode == "Autonomous" else "ask"

    @mode.setter
    def mode(self, value: str) -> None:
        self.interaction_mode = InteractionMode.PLAN if value == "plan" else InteractionMode.ACT
        self.approval_mode = "Autonomous" if value == "auto" else "Safe"

    def cycle_mode(self) -> str:
        order = list(MODES)
        self.mode = order[(order.index(self.mode) + 1) % len(order)]
        return self.mode


class AnkaCompleter(Completer):
    """Complete slash commands, their arguments, and workspace files."""

    def __init__(
        self,
        file_paths: Iterable[str] = (),
        arguments: Optional[Dict[str, Callable[[], Iterable[str]]]] = None,
        extra_commands: Callable[[], Dict[str, str]] = dict,
        resource_names: Callable[[], Iterable[str]] = tuple,
    ) -> None:
        self.set_files(file_paths)
        # The user's own commands: name -> description.
        self.extra_commands = extra_commands
        # "server:uri" of the resources that a request may name as @server:uri.
        self.resource_names = resource_names
        self.arguments = arguments or {}

    def set_files(self, file_paths: Iterable[str]) -> None:
        self.file_paths = tuple(sorted(dict.fromkeys(file_paths)))
        # "@" finds folders too: the folders of the files, each with a slash at its end.
        folders = {
            "/".join(parts[:depth]) + "/"
            for path in self.file_paths
            for parts in [path.split("/")[:-1]]
            for depth in range(1, len(parts) + 1)
        }
        self.folder_paths = tuple(sorted(folders))

    def get_completions(
        self,
        document: Document,
        complete_event: CompleteEvent,
    ) -> Iterable[Completion]:
        del complete_event
        text = document.text_before_cursor
        if text.startswith("/") and " " not in text:
            for command in find_commands(text[1:]):
                yield Completion(
                    command.name,
                    start_position=-len(text),
                    display=f"{command.name} {command.usage}".strip(),
                    display_meta=t(command.description),
                )
            if text != "/":  # The bare slash shows the common ones and says how many more.
                for own_name, description in self.extra_commands().items():
                    if own_name.startswith(text.lower()):
                        yield Completion(
                            own_name, start_position=-len(text), display_meta=description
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
        if ":" in prefix:
            for name in self.resource_names():
                if name.lower().startswith(prefix):
                    yield Completion(name, start_position=-len(prefix), display=f"@{name}")
        # Prefer names that start with the text over paths that merely contain it.
        matches = [
            path for path in (*self.file_paths, *self.folder_paths) if prefix in path.lower()
        ]
        matches.sort(
            key=lambda path: (
                path.lower() != prefix,
                not path.rstrip("/").rsplit("/", 1)[-1].lower().startswith(prefix),
            )
        )
        for path in matches[:50]:
            yield Completion(path, start_position=-len(prefix), display=f"@{path}")


@lru_cache(maxsize=None)
def _style(_theme: str) -> Style:
    """Return the styles for the palette in use."""
    return Style.from_dict(
        {
            "rule": LOOK.faint,
            "prompt": f"bold {LOOK.accent}",
            "placeholder": LOOK.faint,
            "auto-suggestion": LOOK.faint,
            "muted": LOOK.muted,
            "warn": LOOK.warn,
            "entry.current": f"bold {LOOK.accent}",
            "entry.name": "",
            "title": "bold",
            "good": f"bold {LOOK.good}",
            "bad": f"bold {LOOK.bad}",
            "accent": LOOK.accent,
            "faint": LOOK.faint,
            **menu_style(),
        }
    )


def request_band(text: str) -> Padding:
    """What the user said, set apart from everything Anka prints."""
    body = gutter(Text(printable(text), style="bold"), "❯")
    return Padding(body, (0, 1), style=LOOK.band)


class Status(NamedTuple):
    """What the box says above the input line, and how the mascot looks."""

    mood: str = "idle"
    title: str = "Ready"
    detail: str = ""
    # Steps finished, all steps, and the name of the current one.
    done: int = 0
    steps: int = 0
    step: str = ""
    # Replaces the line about the mode.
    hint: str = ""


def rounded(body: AnyContainer, style: str = "class:rule") -> HSplit:
    """Draw a thin frame with round corners."""

    def line(left: str, right: str) -> VSplit:
        return VSplit(
            [
                Window(width=1, height=1, char=left, style=style),
                Window(height=1, char="─", style=style),
                Window(width=1, height=1, char=right, style=style),
            ]
        )

    side = Window(width=2, char="│ ", style=style), Window(width=2, char=" │", style=style)
    return HSplit([line("╭", "╮"), VSplit([side[0], body, side[1]]), line("╰", "╯")])


class TerminalComposer:
    """The input box, its keys, its completion list, and the status line."""

    MENU_ROWS = 8

    def __init__(
        self,
        state: ComposerState,
        root_path: Path,
        console: Optional[Console] = None,
        *,
        extra_commands: Callable[[], Dict[str, str]] = dict,
        arguments: Optional[Dict[str, Callable[[], Iterable[str]]]] = None,
        history_path: Optional[Path] = None,
        resource_names: Callable[[], Iterable[str]] = tuple,
        prompt_input: Any = None,
        prompt_output: Any = None,
        vim: bool = False,
    ) -> None:
        self.state = state
        self.vim = vim
        self.root_path = root_path.resolve()
        self.console = console or Console()
        self.completer = AnkaCompleter(
            arguments=arguments, extra_commands=extra_commands, resource_names=resource_names
        )
        self.refresh_files()
        self._prompt_input = prompt_input
        self._prompt_output = prompt_output
        self._exit_armed_until = 0.0
        # "?" in the empty box lists the keys in place of the commands; any key closes it.
        self.keys_open = False
        # What stands for a long text or a picture, and what it stands for.
        self._pastes: List[Tuple[str, str]] = []
        # The text that Ctrl+C or Esc Esc cleared; Up in the empty box brings it back.
        self._cleared: Optional[Tuple[str, List[Tuple[str, str]]]] = None
        # Whether the box holds what Ctrl+S brought back; it is dropped once that is sent.
        self._from_draft = False
        # The outcome of the last request, until the next one.
        self.outcome = Status()
        # True while a side conversation is open; the box then says so.
        self.in_side = False
        self.buffer = Buffer(
            multiline=True,
            completer=ThreadedCompleter(self.completer),
            complete_while_typing=True,
            auto_suggest=AutoSuggestFromHistory(),
            history=self._open_history(history_path),
        )
        self.app: Application[str] = Application(
            layout=Layout(self._layout(), focused_element=self.buffer),
            key_bindings=merge_key_bindings([load_auto_suggest_bindings(), self._bindings()]),
            style=DynamicStyle(lambda: _style(LOOK.theme)),
            # By default all colors are rounded to the nearest of 256.
            color_depth=(
                ColorDepth.TRUE_COLOR if self.console.color_system == "truecolor" else None
            ),
            cursor=SimpleCursorShapeConfig(CursorShape.BLINKING_BEAM),
            editing_mode=EditingMode.VI if vim else EditingMode.EMACS,
            erase_when_done=True,
            input=prompt_input,
            output=prompt_output,
        )
        # A lone Escape closes the list; the default wait feels broken.
        self.app.ttimeoutlen = 0.05
        self.app.key_processor.before_key_press += self._close_keys

    def _layout(self) -> HSplit:
        placeholder = ConditionalProcessor(
            AfterInput(lambda: [("class:placeholder", t("Ask anything, or say what to do"))]),
            Condition(lambda: not self.buffer.text),
        )
        text = Window(
            BufferControl(
                self.buffer,
                input_processors=[placeholder, AppendAutoSuggestion("class:auto-suggestion")],
            ),
            wrap_lines=True,
            dont_extend_height=True,
            height=Dimension(min=1, max=12),
            get_line_prefix=lambda line, wrap: [
                ("class:prompt", "❯ " if line == 0 and wrap == 0 else "  ")
            ],
        )
        listing = Condition(lambda: bool(self._completions()))
        lines = HSplit(
            [
                Window(FormattedTextControl(self._title_line), height=1),
                text,
                Window(FormattedTextControl(self._status_line), height=1),
            ]
        )
        return HSplit(
            [
                rounded(VSplit([self._mascot(), lines])),
                ConditionalContainer(
                    Window(FormattedTextControl(self._menu), dont_extend_height=True), listing
                ),
                ConditionalContainer(
                    Window(FormattedTextControl(self._keys_text), dont_extend_height=True),
                    Condition(lambda: self.keys_open),
                ),
                # Takes the rest of the screen, so the box stays below the output.
                Window(),
            ]
        )

    def _mascot(self) -> ConditionalContainer:
        """The mascot's place at the left of the box."""

        def draw() -> StyleAndTextTuples:
            return picture(self.status().mood, time.monotonic())

        window = Window(
            FormattedTextControl(draw), width=WIDTH + 2, height=HEIGHT // 2, dont_extend_height=True
        )
        return ConditionalContainer(window, Condition(lambda: self.mascot_visible))

    # Drawing ------------------------------------------------------------

    def status(self) -> Status:
        """What the box shows at the moment."""
        return self.outcome

    def _room(self) -> int:
        """Columns for text inside the box."""
        return self._columns() - 4 - (WIDTH + 2 if self.mascot_visible else 0)

    def _title_line(self) -> StyleAndTextTuples:
        status, room = self.status(), self._room()
        right: StyleAndTextTuples = []
        if status.steps and room >= 50:
            cells = 10
            filled = round(cells * status.done / status.steps)
            step = f"{clip(status.step, room // 3)}  " if status.step and room >= 70 else ""
            right = [
                ("class:muted", step),
                ("class:accent", "━" * filled),
                ("class:faint", "━" * (cells - filled)),
                ("class:muted", f" {min(status.done + 1, status.steps)}/{status.steps}"),
            ]
        used = sum(cell_len(part[1]) for part in right)
        title = clip(
            t(status.title), max(8, room - used - min(cell_len(status.detail), room // 3) - 4)
        )
        detail = clip(status.detail, max(0, room - used - cell_len(title) - 4))
        gap = max(0, room - used - cell_len(title) - cell_len(detail) - 2)
        style = {"happy": "class:good", "sad": "class:bad"}.get(status.mood, "class:title")
        return [(style, title), ("class:muted", f"  {detail}{' ' * gap}"), *right]

    def _completions(self) -> List[Completion]:
        state = self.buffer.complete_state
        return state.completions if state is not None else []

    def _columns(self) -> int:
        return self.app.output.get_size().columns

    def _menu(self) -> StyleAndTextTuples:
        completions = self._completions()
        state = self.buffer.complete_state
        index = (state.complete_index if state is not None else None) or 0
        first = min(max(0, index - self.MENU_ROWS // 2), max(0, len(completions) - self.MENU_ROWS))
        shown = completions[first : first + self.MENU_ROWS]
        name_width = min(36, max(cell_len(item.display_text) for item in completions) + 2)
        room = self._columns() - name_width - 4
        rows: StyleAndTextTuples = []
        for position, item in enumerate(shown, start=first):
            style = "class:entry.current" if position == index else "class:entry.name"
            rows.append((style, f"  {pad(clip(item.display_text, name_width), name_width)}"))
            rows.append(("class:muted", f"{clip(item.display_meta_text, max(0, room))}\n"))
        if self.buffer.text == "/":
            more = len(COMMAND_LIST) - len(COMMON)
            line = t(
                "{shown} shown; {more} more: type a word to find them", shown=len(COMMON), more=more
            )
        else:
            line = t(
                "{number}/{count} · Tab inserts · Esc closes",
                number=index + 1,
                count=len(completions),
            )
        rows.append(("class:muted", f"  {line}"))
        return rows

    def _keys_text(self) -> StyleAndTextTuples:
        rows: StyleAndTextTuples = [("class:title", f"  {t('Keys')}\n")]
        for keys, meaning in KEYS:
            rows.append(("class:entry.name", f"  {t(keys):<24}"))
            rows.append(("class:muted", f"{t(meaning)}\n"))
        rows.append(("class:muted", f"  {t('Any key goes back to the box')}"))
        return rows

    def _status_line(self) -> StyleAndTextTuples:
        if time.monotonic() < self._exit_armed_until:
            return [("class:warn", t("Press Ctrl+C again to leave"))]
        state, width = self.state, self._columns()
        hint = self.status().hint
        mode = t(MODES[state.mode])
        left = hint or mode + ("  ⇧Tab" if width >= 60 else "")
        if self.vim and not hint:
            inserting = self.app.vi_state.input_mode == InputMode.INSERT
            left = f"{t('INSERT') if inserting else t('NORMAL')}  {left}"
        right_parts = [clip(state.model_name, 32)]
        if width >= 90 and state.git_branch not in {"", "no git"}:
            right_parts.insert(0, clip(state.git_branch, 28))
        if state.queued:
            right_parts.insert(0, t("{count} queued", count=state.queued))
        if state.context >= 0.01 and width >= 60:
            right_parts.append(t("{share} context", share=f"{state.context:.0%}"))
        if state.cost_usd >= 0.0001 and width >= 60:
            right_parts.append(f"${state.cost_usd:.4f}")
        right = " · ".join(right_parts)
        gap = self._room() - cell_len(left) - cell_len(right)
        if gap < 1:
            right, gap = "", 0
        return [
            ("class:warn" if state.mode == "auto" and not hint else "class:muted", left),
            ("class:muted", " " * gap + right),
        ]

    @property
    def mascot_visible(self) -> bool:
        """The mascot needs colors and some room."""
        return (
            LOOK.mascot != "none"
            and self.console.color_system is not None
            and self.console.width >= MASCOT_COLUMNS
        )

    def render_welcome(self, notice: str = "", news: str = "") -> None:
        """Say where Anka is, what it uses, and how to begin."""
        state = self.state
        home = str(Path.home())
        location = str(self.root_path)
        if location == home or location.startswith(home + os.sep):
            location = "~" + location[len(home) :]
        branch = "" if state.git_branch in {"", "no git"} else f"  {state.git_branch}"
        model, width = state.model_name, self.console.width
        room = width - len(model) - len("anka code") - 4
        if len(location) + len(branch) > room:
            branch = ""
        if len(location) > room:
            location = f"…{location[-max(8, room - 1) :]}"
        head = Text.assemble(
            ("anka code", f"bold {LOOK.accent}"), f"  {location}", (branch, LOOK.muted)
        )
        head.append(f"{model:>{max(len(model) + 2, width - head.cell_len)}}", LOOK.muted)
        self.console.print()
        self.console.print(head, no_wrap=True, overflow="ellipsis")
        self.console.print(Rule(style=LOOK.faint))
        if notice:
            self.console.print(Text(notice, LOOK.warn))
        if news:
            self.console.print(Text(news, LOOK.muted))
        self.console.print()
        self.console.print(
            Text(t("Plain words are enough, e.g. “how much did I spend?”"), LOOK.muted)
        )
        for key, meaning in HINTS:
            self.console.print(Text.assemble((f"{key:<10}", LOOK.accent), (t(meaning), LOOK.muted)))
        self.console.print()

    def echo(self, text: str) -> None:
        """Leave the submitted request in the scrollback, set apart from answers."""
        self.console.print(request_band(text))

    # Reading ------------------------------------------------------------

    def refresh_files(self) -> None:
        """Re-read the workspace so new files can be mentioned."""
        self.completer.set_files(WorkspaceIndex(self.root_path).list_files(limit=2_000))

    async def read_async(self) -> str:
        """Read one request."""
        self.buffer.reset()
        return await self.app.run_async()

    async def choose_async(
        self, title: str, options: Sequence[Option], selected: Optional[str] = None
    ) -> Optional[str]:
        """Show a menu."""
        if not options:
            return None
        self._discard_typeahead()
        return await self._make_menu(title, options, selected).run_async()

    def _make_menu(self, title: str, options: Sequence[Option], selected: Optional[str]) -> Menu:
        return Menu(
            title,
            options,
            selected=selected,
            prompt_input=self._prompt_input,
            prompt_output=self._prompt_output,
        )

    def _discard_typeahead(self) -> None:
        """Drop keys pressed before a question appeared, so they cannot answer it."""
        if self._prompt_input is not None or not sys.stdin.isatty():
            return
        clear_typeahead(self.app.input)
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

    # Keys ---------------------------------------------------------------

    def _submit(self) -> None:
        text = self.buffer.text
        if not text.strip():
            return
        self.buffer.append_to_history()
        self._sent()
        self.app.exit(result=text)

    def _clear_box(self) -> None:
        """Empty the box; what was in it comes back with Up."""
        if self.buffer.text:
            self._cleared = (self.buffer.text, list(self._pastes))
        self.buffer.reset()
        self._pastes.clear()

    def _sent(self) -> None:
        """Only the draft that was sent is dropped; one still put aside waits."""
        if self._from_draft:
            drafts.forget(self.root_path)
        self._from_draft = False

    def _put_aside(self) -> None:
        """Ctrl+S: keep the text for later, or bring back what was kept when the box is empty."""
        if not self.buffer.text:
            kept = drafts.load(self.root_path)
            if kept is None:
                self.console.print(Text(t("No request is put aside"), LOOK.muted))
                return
            self.buffer.text = kept[0]
            self.buffer.cursor_position = len(kept[0])
            self._pastes[:] = kept[1]
            self._from_draft = True
            return
        if drafts.keep(self.root_path, self.buffer.text, self._pastes, again=self._from_draft):
            self._from_draft = False
            self.console.print(
                Text(t("Put aside. Ctrl+S in the empty box brings it back"), LOOK.muted)
            )
            self._clear_box()
        else:
            self.console.print(Text(t("Not kept: it looks like it holds a secret"), LOOK.warn))

    def _open_paste_at_cursor(self) -> bool:
        """Show the text of a long paste again, in place of its label; the composer keeps none."""
        return False

    def _accept_completion(self) -> bool:
        """Insert the highlighted entry; return whether that changed the text."""
        state = self.buffer.complete_state
        if state is None or not state.completions:
            return False
        before = state.original_document.text
        self.buffer.apply_completion(state.completions[state.complete_index or 0])
        return self.buffer.text != before

    def _bindings(self) -> KeyBindings:
        bindings = KeyBindings()
        buffer = self.buffer

        @bindings.add("enter")
        def _enter(_event) -> None:
            if not self._accept_completion():
                self._submit()
                return
            name, separator, _argument = buffer.text.partition(" ")
            command = COMMANDS.get(name)
            if command is None:  # A file mention: the sentence goes on.
                buffer.insert_text(" ")
            elif not command.usage or (separator and "…" not in command.usage):
                self._submit()
            else:
                buffer.insert_text(" ")

        @bindings.add("tab")
        def _tab(_event) -> None:
            if self._open_paste_at_cursor():
                return
            if buffer.complete_state is None:
                buffer.start_completion(select_first=False)
            elif self._accept_completion():
                buffer.insert_text(" ")

        @bindings.add("escape", "enter")
        @bindings.add("c-j")
        def _newline(_event) -> None:
            buffer.insert_text("\n")

        @bindings.add("escape", filter=Condition(lambda: buffer.complete_state is not None))
        def _close_list(_event) -> None:
            buffer.cancel_completion()

        @bindings.add("?", filter=Condition(lambda: not buffer.text and not self.keys_open))
        def _keys(_event) -> None:
            self.keys_open = True

        @bindings.add("s-tab")
        def _mode(_event) -> None:
            self.state.cycle_mode()

        @bindings.add("c-l")
        def _clear(event) -> None:
            event.app.renderer.clear()

        @bindings.add("c-s")
        def _draft(_event) -> None:
            self._put_aside()

        if os.name == "posix":  # Windows has no such thing as a suspended program.

            @bindings.add("c-z")
            def _suspend(event) -> None:
                event.app.suspend_to_background()
                # Back from "fg", the box is drawn again on a clean screen.
                event.app.renderer.clear()

        @bindings.add("up", filter=Condition(lambda: not buffer.text and self._cleared is not None))
        def _cleared_back(_event) -> None:
            if self._cleared is not None:
                text, self._pastes[:] = self._cleared
                self._cleared = None
                buffer.text = text
                buffer.cursor_position = len(text)

        @bindings.add("c-c")
        def _interrupt(event) -> None:
            if buffer.text:
                self._clear_box()
            elif time.monotonic() < self._exit_armed_until:
                event.app.exit(exception=EOFError())
            else:
                # Ctrl+C also stops work; one press too many must not end the session.
                self._exit_armed_until = time.monotonic() + 2.0
                event.app.create_background_task(self._disarm_exit())

        @bindings.add("c-d")
        def _leave(event) -> None:
            if buffer.text:
                buffer.delete()
            else:
                event.app.exit(exception=EOFError())

        return bindings

    def _close_keys(self, _sender: Any) -> None:
        # Runs before the key itself, which still does its own work.
        if self.keys_open:
            self.keys_open = False
            self.app.invalidate()

    async def _disarm_exit(self) -> None:
        await asyncio.sleep(2.05)
        self.app.invalidate()
