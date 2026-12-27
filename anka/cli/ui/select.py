# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small arrow-key menu."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence

from prompt_toolkit.application import Application
from prompt_toolkit.formatted_text import ANSI, StyleAndTextTuples, to_formatted_text
from prompt_toolkit.input.typeahead import clear_typeahead
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.layout import HSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.styles import Style
from rich.cells import cell_len

from anka.cli.language import t
from anka.cli.ui.palette import LOOK
from anka.cli.ui.style import clip, pad

VISIBLE = 10


@dataclass(frozen=True)
class Option:
    """One menu entry; ``key`` selects it directly.

    An option that is not ``listed`` is not drawn and cannot be moved to, but its key still answers.
    """

    value: str
    label: str
    hint: str = ""
    key: str = ""
    listed: bool = True


class MenuView:
    """Draws one question and turns keys into an answer.

    Escape and Ctrl+C mean "none". Without shortcut keys, typing filters.
    """

    def __init__(
        self,
        title: str,
        options: Sequence[Option],
        on_done: Callable[[Optional[str]], None],
        selected: Optional[str] = None,
        on_move: Callable[[str], None] = lambda _value: None,
        columns: Callable[[], int] = lambda: 0,
        inline: bool = False,
        preamble: str = "",
        numbered: bool = False,
    ) -> None:
        # Plain text: each choice has its number in front, as a list read line by line.
        self.numbered = numbered
        # Room for a line; zero keeps the shortcuts next to the labels.
        self.columns = columns
        # Terminal text drawn above the choices, in the same region: the question's own picture.
        self.preamble = preamble
        # The choices on one line when they fit, as a question about one thing asks for.
        self.inline = inline
        self.title = title
        # Told which option is highlighted, to show what it would do.
        self.on_move = on_move
        self.options: List[Option] = list(options)
        self.on_done = on_done
        self.filter = ""
        self.filterable = len(self.options) > 4 and not any(item.key for item in self.options)
        values = [option.value for option in self.options if option.listed]
        self.index = values.index(selected) if selected in values else 0
        self.window = Window(
            FormattedTextControl(
                self._render, focusable=True, show_cursor=False, key_bindings=self._bindings()
            ),
            dont_extend_height=True,
            wrap_lines=True,
        )

    @property
    def shown(self) -> List[Option]:
        words = self.filter.casefold().split()
        return [
            option
            for option in self.options
            if option.listed
            and all(word in f"{option.label} {option.hint}".casefold() for word in words)
        ]

    def _render(self) -> StyleAndTextTuples:
        options = self.shown
        parts: StyleAndTextTuples = (
            list(to_formatted_text(ANSI(self.preamble))) if self.preamble else []
        )
        if self.title or self.filter:
            parts.append(("class:title", self.title))
            parts.append(("class:hint", f"  {self.filter}\n" if self.filter else "\n"))
        line = self._inline_line(options) if self.inline else None
        if line is not None:
            parts += line
            parts.append(("class:hint", f"{t('↑↓ choose · Enter confirm · Esc cancel')}"))
            return parts
        first = min(max(0, self.index - VISIBLE // 2), max(0, len(options) - VISIBLE))
        # A label longer than the row is cut, so that its key stays on the same row.
        room = self.columns()
        labels = [
            clip(option.label, max(12, room - 6 - len(option.key) - cell_len(option.hint)))
            if room
            else option.label
            for option in options
        ]
        width = max((cell_len(label) for label in labels), default=0)
        for position in range(first, min(first + VISIBLE, len(options))):
            option = options[position]
            current = position == self.index
            style = "class:band class:current" if current else "class:option"
            number = f"{position + 1}. " if self.numbered else ""
            label = f"{'❯' if current else ' '} {number}{pad(labels[position], width)}"
            hint = f"   {option.hint}" if option.hint else ""
            gap = max(3, self.columns() - cell_len(label) - cell_len(hint) - len(option.key))
            band = "class:band " if current and self.columns() else ""
            parts.append((style, label))
            parts.append((f"{band}class:hint", f"{hint}{' ' * gap}{option.key}\n"))
        if not options:
            parts.append(("class:hint", t("  no match\n")))
        more = f"{self.index + 1}/{len(options)} · " if len(options) > VISIBLE else ""
        search = t(" · type to filter") if self.filterable else ""
        parts.append(("class:hint", f"{more}{t('↑↓ choose · Enter confirm · Esc cancel')}{search}"))
        return parts

    def _inline_line(self, options: List[Option]) -> Optional[StyleAndTextTuples]:
        """The choices in one row, or None when they do not fit that row or cannot be listed so."""
        room = self.columns()
        if not options or self.filterable or room <= 0 or len(options) > 4:
            return None
        width = sum(
            cell_len(f"❯ {option.label}  {option.hint}  {option.key}") + 3 for option in options
        )
        if width > room - 2:
            return None
        parts: StyleAndTextTuples = []
        for position, option in enumerate(options):
            current = position == self.index
            if position:
                parts.append(("class:hint", "   "))
            parts.append(
                (
                    "class:current" if current else "class:option",
                    f"{'❯' if current else ' '} {option.label}",
                )
            )
            if option.hint:
                parts.append(("class:hint", f" {option.hint}"))
            if option.key:
                parts.append(("class:hint", f"  {option.key}"))
        parts.append(("", "\n"))
        return parts

    def _bindings(self) -> KeyBindings:
        bindings = KeyBindings()

        def move(step: int) -> None:
            if self.shown:
                self.index = (self.index + step) % len(self.shown)
                self.on_move(self.shown[self.index].value)

        @bindings.add("up")
        @bindings.add("s-tab")
        def _up(_event) -> None:
            move(-1)

        @bindings.add("down")
        @bindings.add("tab")
        def _down(_event) -> None:
            move(1)

        @bindings.add("enter")
        def _confirm(_event) -> None:
            if self.shown:
                self.on_done(self.shown[self.index].value)

        @bindings.add("escape", eager=True)
        @bindings.add("c-c")
        @bindings.add("c-d")
        def _cancel(_event) -> None:
            self.on_done(None)

        if self.filterable:

            @bindings.add(Keys.Any)
            def _type(event) -> None:
                if event.data.isprintable():
                    self.filter, self.index = self.filter + event.data, 0

            @bindings.add("backspace")
            def _erase(_event) -> None:
                self.filter, self.index = self.filter[:-1], 0

        for option in self.options:
            for key in {option.key.lower(), option.key.upper()} - {""}:

                def _direct(_event, value: str = option.value) -> None:
                    self.on_done(value)

                bindings.add(key)(_direct)
        return bindings


def menu_style() -> Dict[str, str]:
    return {
        "title": "bold",
        "current": f"bold {LOOK.accent}",
        "hint": LOOK.muted,
        "option": "",
        "band": f"bg:{LOOK.band.partition(' on ')[2]}",
    }


class Menu:
    """Ask one question while no other prompt is on screen."""

    def __init__(
        self,
        title: str,
        options: Sequence[Option],
        *,
        selected: Optional[str] = None,
        prompt_input: Any = None,
        prompt_output: Any = None,
        inline: bool = False,
    ) -> None:
        self.view = MenuView(title, options, self._done, selected, inline=inline)
        self.app: Application[Optional[str]] = Application(
            layout=Layout(HSplit([self.view.window, Window()]), focused_element=self.view.window),
            style=Style.from_dict(menu_style()),
            erase_when_done=True,
            input=prompt_input,
            output=prompt_output,
        )
        self.app.ttimeoutlen = 0.05  # Escape should cancel at once.
        self.app.timeoutlen = 0.05

    def _done(self, value: Optional[str]) -> None:
        if not self.app.is_done:
            self.app.exit(result=value)

    def forget_keys(self) -> None:
        """Drop what was typed before: it cannot be an answer to what is shown only now."""
        clear_typeahead(self.app.input)
        try:
            import termios
        except ImportError:  # Windows
            return
        try:
            termios.tcflush(self.app.input.fileno(), termios.TCIFLUSH)
        except (OSError, ValueError, NotImplementedError, termios.error):
            pass  # No terminal.

    async def run_async(self) -> Optional[str]:
        return await self.app.run_async()
