# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A small arrow-key menu."""

from __future__ import annotations

import asyncio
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
# A key answers only if nothing more is typed within this many seconds; otherwise it is text.
HOLD_SECONDS = 0.5
REPLY_HINT = "Enter sends this as your answer, Esc goes back to the choices"
MAX_REPLY = 2000


def _later(seconds: float, action: Callable[[], None]) -> Any:
    return asyncio.get_running_loop().call_later(seconds, action)


@dataclass(frozen=True)
class Option:
    """One menu entry; ``key`` selects it directly.

    An option that is not ``listed`` is not drawn and cannot be moved to, but its key still answers.
    ``widens`` marks an answer that lasts longer than this one: its key only moves the highlight.
    ``takes_text`` marks the answer that a typed text goes with, as "No, and say why" does.
    """

    value: str
    label: str
    hint: str = ""
    key: str = ""
    listed: bool = True
    widens: bool = False
    takes_text: bool = False
    # Its key opens the choices that are not listed yet, with the key's own choice highlighted.
    reveals: bool = False


@dataclass
class _Held:
    option: Option
    char: str
    timer: Any = None


class MenuView:
    """Draws one question and turns keys into an answer.

    Escape and Ctrl+C mean "none". Without shortcut keys, typing filters.
    With shortcut keys, a key answers only when nothing else is typed after it (see HOLD_SECONDS);
    what is typed otherwise is text, sent with Enter or kept for the input box.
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
        redraw: Callable[[], None] = lambda: None,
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
        self.redraw = redraw
        self.options: List[Option] = list(options)
        self.on_done = on_done
        self.filter = ""
        self.filterable = len(self.options) > 4 and not any(item.key for item in self.options)
        # Text typed at a question, not yet sent; a key waiting to see whether more follows.
        self.text = ""
        self.held: Optional[_Held] = None
        # What Enter sent with the answer (for an option that takes text), or left for the box.
        self.reply = ""
        self.kept = ""
        # The hidden choice whose key opened the list that shows it ("reveals"), if any.
        self.highlight = ""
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
        if self.text and not self.filterable:
            # What is typed stands under the question as it is written; the choices wait.
            parts: StyleAndTextTuples = []
            if self.preamble:
                parts += list(to_formatted_text(ANSI(self.preamble)))
            if self.title:
                parts.append(("class:title", self.title + "\n"))
            parts.append(("class:option", f"  {self.text}\n"))
            parts.append(("class:hint", t(REPLY_HINT)))
            return parts
        options = self.shown
        parts = list(to_formatted_text(ANSI(self.preamble))) if self.preamble else []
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

    # Keys ---------------------------------------------------------------

    def _move(self, step: int) -> None:
        if self.shown:
            self.index = (self.index + step) % len(self.shown)
            self.on_move(self.shown[self.index].value)

    def _option_for(self, char: str) -> Optional[Option]:
        if len(char) != 1:
            return None
        for option in self.options:
            if option.key and option.key.lower() == char.lower():
                return option
        return None

    def _answer(self, option: Option) -> None:
        self._drop_hold()
        self.on_done(option.value)

    def _drop_hold(self) -> Optional[_Held]:
        held, self.held = self.held, None
        if held is not None and held.timer is not None:
            held.timer.cancel()
        return held

    def _held_expired(self) -> None:
        """The hold ran out with nothing more typed: the key answers."""
        held = self.held
        if held is not None:
            self._answer(held.option)

    def _press(self, char: str) -> None:
        """One printable key, when the choices are not filtered."""
        held = self.held
        if held is not None:
            # More is typed before the key answered: it was the start of a text. A busy computer
            # may bring this late; no answer is given for a person who is still writing.
            self._drop_hold()
            self.text = held.char + char
            self._changed()
            return
        if self.text:
            self.text += char
            self._changed()
            return
        option = self._option_for(char)
        if option is None:
            self.text = char
            self._changed()
            return
        if option.widens:
            # Lasts longer than this answer: the highlight goes there, Enter confirms.
            if option in self.shown:
                self.index = self.shown.index(option)
                self.on_move(option.value)
                self._changed()
                return
            opener = next((item for item in self.options if item.reveals), None)
            if opener is not None:  # Not listed yet: the key opens the list that shows it.
                self.highlight = option.value
                self.on_done(opener.value)
            return
        self.held = _Held(option, char)
        self.held.timer = _later(HOLD_SECONDS, self._held_expired)

    def _paste(self, data: str) -> None:
        held = self._drop_hold()
        self.text = (held.char if held else self.text) + data
        self._changed()

    def _enter(self) -> None:
        held = self._drop_hold()
        if held is not None:
            self.on_done(held.option.value)
            return
        if self.text and not self.filterable:
            takes = next((item for item in self.options if item.takes_text), None)
            reply = " ".join(self.text.split())[:MAX_REPLY]
            if takes is not None:
                self.reply = reply
                self.on_done(takes.value)
            else:
                self.kept = self.text  # Not an answer: the box gets it when the menu closes.
                self.on_done(None)
            return
        if self.shown:
            self.on_done(self.shown[self.index].value)

    def _escape(self) -> None:
        if self._drop_hold() is None and not self.text:
            self.on_done(None)
            return
        self.text = ""  # Back to the choices; nothing is answered.
        self._changed()

    def _erase(self) -> None:
        if self.filterable:
            self.filter, self.index = self.filter[:-1], 0
            return
        if self._drop_hold() is not None:
            return
        self.text = self.text[:-1]
        self._changed()

    def _changed(self) -> None:
        self.redraw()

    def _bindings(self) -> KeyBindings:
        bindings = KeyBindings()

        @bindings.add("up")
        @bindings.add("s-tab")
        def _up(_event) -> None:
            self._move(-1)

        @bindings.add("down")
        @bindings.add("tab")
        def _down(_event) -> None:
            self._move(1)

        @bindings.add("enter")
        def _confirm(_event) -> None:
            self._enter()

        @bindings.add("escape", eager=True)
        def _escape_key(_event) -> None:
            self._escape()

        @bindings.add("c-c")
        @bindings.add("c-d")
        def _cancel(_event) -> None:
            self._drop_hold()
            self.on_done(None)

        @bindings.add("backspace")
        def _erase_key(_event) -> None:
            self._erase()

        @bindings.add(Keys.BracketedPaste)
        def _paste_key(event) -> None:
            if self.filterable:
                self.filter, self.index = self.filter + event.data, 0
            else:
                self._paste(event.data)

        @bindings.add(Keys.Any)
        def _type(event) -> None:
            if not event.data.isprintable():
                return
            if self.filterable:
                self.filter, self.index = self.filter + event.data, 0
            else:
                self._press(event.data)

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
        self.view = MenuView(
            title,
            options,
            self._done,
            selected,
            inline=inline,
            redraw=lambda: self.app.invalidate(),
        )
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
