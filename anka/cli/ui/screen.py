# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console's screen: output scrolls away above a prompt that never closes."""

from __future__ import annotations

import asyncio
import io
import re
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, List, Optional, Sequence, Tuple

from prompt_toolkit.application import in_terminal
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import ANSI, StyleAndTextTuples
from prompt_toolkit.key_binding import KeyBindings, merge_key_bindings
from prompt_toolkit.layout import (
    ConditionalContainer,
    DynamicContainer,
    HSplit,
    Window,
)
from prompt_toolkit.layout.controls import FormattedTextControl
from rich.console import Console, RenderableType
from rich.text import Text

from anka.agent.images import clipboard_image
from anka.cli import keys_console
from anka.cli.language import t
from anka.cli.ui.activity_view import ActivityPanel
from anka.cli.ui.composer import ComposerState, Status, TerminalComposer, rule
from anka.cli.ui.fullview import FullView
from anka.cli.ui.mascot import HEIGHT, idle_mood, picture
from anka.cli.ui.palette import LOOK
from anka.cli.ui.select import MenuView, Option
from anka.cli.ui.style import clip

FRAME_SECONDS = 0.1
# A reason for a refusal is a sentence, not a file.
MAX_REASON = 500
# Terminals that know this mode show a redraw at once instead of flickering.
BEGIN_SYNC, END_SYNC = "\x1b[?2026h", "\x1b[?2026l"
PASTE_LINES = 12
# Lines of the chat the full view can scroll back to; older ones stay in the scrollback.
FULL_LINES = 5000
# A question waits for a pause this long after the last key.
TYPING_PAUSE_SECONDS = 1.0


def _bottom_of(window: Window) -> int:
    info = window.render_info
    return max(0, info.content_height - info.window_height) if info else 0


class ScreenWriter(io.TextIOBase):
    """A file that prints above the prompt while it is on screen."""

    def __init__(self) -> None:
        self.screen: Optional[Screen] = None
        self._pending = ""
        self._lock = threading.Lock()
        # Lines printed above the prompt, for the full view.
        self.kept: Deque[str] = deque(maxlen=FULL_LINES)

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        with self._lock:
            self._pending += text
        return len(text)

    def flush(self) -> None:
        if self.screen is None or not self.screen.schedule_print():
            sys.stdout.write(self.take(everything=True))
            sys.stdout.flush()

    def take(self, everything: bool = False) -> str:
        """Return finished lines; the prompt can only be drawn below a whole line."""
        with self._lock:
            end = len(self._pending) if everything else self._pending.rfind("\n") + 1
            text, self._pending = self._pending[:end], self._pending[end:]
        return text

    def keep(self, printed: str) -> None:
        """Remember the lines that went above the prompt."""
        self.kept.extend(printed.split("\n")[:-1])

    def chat_lines(self) -> List[str]:
        """Every line so far, the ones not printed yet last; nothing is taken away."""
        with self._lock:
            rest = self._pending.split("\n")
        if rest and rest[-1] == "":
            rest.pop()
        return [*self.kept, *rest]


class Screen(TerminalComposer):
    """The input box, plus a live area, questions, and queued input above it."""

    def __init__(
        self, state: ComposerState, root_path: Path, console: Console, **options: Any
    ) -> None:
        # Set before the layout is built, which refers to them.
        self.menu: Optional[MenuView] = None
        # What Enter sent with the last question's answer ("No, and say why" takes it).
        self.reply_text = ""
        # The choice a key highlighted in a longer list that the answer opened.
        self.menu_highlight = ""
        # What runs now, above the box; set by the console.
        self.activity: Optional[ActivityPanel] = None
        # Typed while the agent works: for its next step, or for afterwards.
        self.waiting: List[str] = []
        self.later: List[str] = []
        # Told when a message moves from the work's next step to after it, or is reordered.
        self.on_defer: Optional[Callable[[str], None]] = None
        self.on_reorder: Optional[Callable[[List[str]], None]] = None
        # Three starts for an empty conversation: (words, request); a digit puts one in the box.
        self.starts: List[Tuple[str, str]] = []
        # Left and right in the empty box move between kept answers; False when there are none.
        self.answer_nav: Optional[Callable[[int], bool]] = None
        # Taken back for editing; the console skips them when its turn comes.
        self.withdrawn: List[str] = []
        # Why the user refuses something, typed in the box while the work waits for it.
        self._reason: Optional[asyncio.Future[str]] = None
        self.busy = False
        # Set for the plain_text setting: the live line is not animated, so screen readers hear it once.
        self.still = False
        # Return what to show while working; None shows nothing.
        self.live: Callable[[], Optional[RenderableType]] = lambda: None
        self.progress: Callable[[], Status] = lambda: Status("running", "Working")
        # True while the user chooses a mascot, which is then drawn above the list.
        self.trying_mascot = False
        # The chat on the whole screen (/full); the lines print again when it closes.
        self.full = FullView(self._chat_lines)
        # What the terminal's title says beside a question.
        self.asking_mood = "reading"
        self.on_submit: Callable[[str], None] = lambda _text: None
        self.on_interrupt: Callable[[], bool] = lambda: False
        # Ctrl+B with an empty box: the command that runs goes on in the background.
        self.on_background: Callable[[], bool] = lambda: False
        # F5 starts or stops the recording of /voice: a terminal cannot tell a key held down, so a press toggles.
        self.on_voice_key: Callable[[], None] = lambda: None
        # Enter in an empty box while a browser waits for a go: True when it went on.
        self.on_go_on: Callable[[], bool] = lambda: False
        self.browse_waiting: Callable[[], bool] = lambda: False
        self.on_mode: Callable[[], None] = lambda: None
        # A plan that waits for the user's comments or go; Esc leaves it.
        self.plan_open: Callable[[], bool] = lambda: False
        self.on_plan_leave: Callable[[], None] = lambda: None
        self.on_details: Callable[[], None] = lambda: None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._scheduled = False
        self._typed_at = float("-inf")
        super().__init__(state, root_path, console, **options)
        self.buffer.on_text_changed += self._note_typing
        # Mouse reporting is on only while the panel is open, so the terminal selects text otherwise.
        self.app.mouse_support = self.app.renderer.mouse_support = Condition(self._panel_open)
        self.app.key_bindings = merge_key_bindings([self.app.key_bindings, self._screen_keys()])
        writer = getattr(console, "file", None)
        if isinstance(writer, ScreenWriter):
            writer.screen = self
        self.writer = writer

    # Layout -------------------------------------------------------------

    def _layout(self) -> HSplit:
        asking = Condition(lambda: self.menu is not None)
        live = Window(FormattedTextControl(self._live_text), dont_extend_height=True)
        question = DynamicContainer(lambda: self.menu.window if self.menu else Window())
        portrait = ConditionalContainer(
            Window(
                FormattedTextControl(
                    lambda: picture(idle_mood(time.localtime().tm_hour), time.monotonic())
                ),
                height=HEIGHT // 2,
            ),
            Condition(lambda: self.trying_mascot and not self.still),
        )
        queued = Window(FormattedTextControl(self._waiting_text), dont_extend_height=True)
        panel = Window(FormattedTextControl(self._panel_text), dont_extend_height=True)
        activity = Window(FormattedTextControl(self._activity_line), height=1)
        # On /full the chat fills the screen; the box stays below it, and a question still shows.
        full_on = Condition(lambda: self.full.open)
        chat = ConditionalContainer(
            Window(
                FormattedTextControl(self._full_text),
                wrap_lines=False,
                # The newest lines stay in view whatever room the box leaves.
                get_vertical_scroll=_bottom_of,
            ),
            full_on & ~asking,
        )
        hint = ConditionalContainer(
            Window(FormattedTextControl(self._full_hint), height=1), full_on & ~asking
        )
        plain = ~full_on
        return HSplit(
            [
                chat,
                hint,
                ConditionalContainer(
                    live, plain & Condition(lambda: self.busy and self.menu is None)
                ),
                ConditionalContainer(
                    queued, plain & Condition(lambda: bool(self.waiting or self.later))
                ),
                ConditionalContainer(
                    panel, plain & Condition(lambda: self._panel_open() and not asking())
                ),
                ConditionalContainer(
                    activity, plain & Condition(lambda: self._line_shown() and not asking())
                ),
                ConditionalContainer(
                    HSplit(
                        [
                            # Plain text: no rule and no picture around a question.
                            ConditionalContainer(
                                rule("class:accent"), Condition(lambda: not self.still)
                            ),
                            portrait,
                            question,
                        ]
                    ),
                    asking,
                ),
                ConditionalContainer(
                    Window(FormattedTextControl(self._starts_text), dont_extend_height=True),
                    Condition(self._starts_showing),
                ),
                ConditionalContainer(super()._layout(), ~asking),
                # Takes the rest of the screen, so nothing above it is stretched.
                ConditionalContainer(Window(), asking),
            ]
        )

    def _full_text(self) -> Any:
        return self.full.text(self.app.output.get_size().rows - 2)

    def _full_hint(self) -> Any:
        return [("class:muted", t("Esc: back to the console · PgUp/PgDn: scroll") + "\n")]

    def _working(self) -> bool:
        return self.busy

    def _full_rows(self) -> int:
        return max(1, self.app.output.get_size().rows - 2)

    def rows(self) -> int:
        """Rows of the terminal; a question's picture must leave room below it."""
        return self.app.output.get_size().rows

    def _live_line_shown(self) -> bool:
        return self.busy and self.menu is None and self.live() is not None

    def _panel_open(self) -> bool:
        return self.activity is not None and self.activity.open and self.menu is None

    def _line_shown(self) -> bool:
        return self.activity is not None and self.activity.activity.has_line()

    def _activity_line(self) -> Any:
        return self.activity.line(self._columns()) if self.activity else []

    def _panel_text(self) -> Any:
        if self.activity is None:
            return []
        size = self.app.output.get_size()
        return self.activity.text(self._columns() - 1, max(4, size.rows // 2))

    def put_in_box(self, text: str) -> None:
        """Put a suggested request in the empty box, for the user to read, edit or send."""
        self.buffer.text = text
        self.buffer.cursor_position = len(text)
        self.app.invalidate()

    def defer_newest(self) -> bool:
        """Move the newest message for the work's next step to after the work; False when none."""
        if not self.waiting:
            return False
        text = self.waiting.pop()
        self.later.append(text)
        if self.on_defer is not None:
            self.on_defer(text)
        self.app.invalidate()
        return True

    def move_later(self, step: int) -> bool:
        """Move the newest message that waits for after the work up (-1) or down (1) in the order."""
        if len(self.later) < 2:
            return False
        index = len(self.later) - 1
        target = min(max(index + step, 0), len(self.later) - 1)
        if target == index:
            return False
        self.later[index], self.later[target] = self.later[target], self.later[index]
        if self.on_reorder is not None:
            self.on_reorder(list(self.later))
        self.app.invalidate()
        return True

    def take_back(self) -> bool:
        """Put the last queued request into the box for editing; False when none is queued."""
        if self.later:
            text = self.later.pop()
            self.withdrawn.append(text)
        elif self.waiting:
            text = self.waiting.pop()
        else:
            return False
        self.buffer.text = text
        self.buffer.cursor_position = len(text)
        self.app.invalidate()
        return True

    def status(self) -> Status:
        if self.menu is not None:
            return Status(self.asking_mood)
        if self.busy:
            return self.progress()
        status = super().status()
        # Set while a side conversation is open, so that the box says where the user is.
        return status._replace(title=t("Side conversation")) if self.in_side else status

    def _live_text(self) -> Any:
        renderable = self.live()
        if renderable is None:
            return ""
        size = self.app.output.get_size()
        canvas = Console(
            file=io.StringIO(),
            width=max(20, size.columns - 1),
            height=size.rows,
            force_terminal=True,
            color_system=self.console.color_system or None,  # type: ignore[arg-type]
            theme=None,
        )
        canvas.print(renderable, end="")
        lines = canvas.file.getvalue().rstrip("\n").split("\n")  # type: ignore[attr-defined]
        return ANSI("\n".join(lines[-max(4, size.rows - 9) :]) + "\n")

    def _starts_showing(self) -> bool:
        return bool(self.starts) and not self.buffer.text and not self.busy and self.menu is None

    def _starts_text(self) -> StyleAndTextTuples:
        rows: StyleAndTextTuples = []
        for number, (words, _request) in enumerate(self.starts, start=1):
            rows.append(("class:muted", f"  {number}  {clip(words, self._columns() - 8)}\n"))
        style, last = rows[-1][:2]
        return [*rows[:-1], (style, last.rstrip("\n"))]

    def _waiting_text(self) -> StyleAndTextTuples:
        """What waits, in one grey line: the next step's messages, then those after the work."""
        width = self._columns() - 6
        parts = [t("next: {text}", text=" ".join(text.split())) for text in self.waiting] + [
            t("then: {text}", text=" ".join(text.split())) for text in self.later
        ]
        line = " · ".join(parts)
        if self.waiting:  # The one key that moves the next-step messages to after the work.
            line += t("  ·  Tab: after this")
        return [("class:muted", f"  {clip(line, width)}")]

    # Printing -----------------------------------------------------------

    def schedule_print(self) -> bool:
        """Print soon; False when no prompt is on screen."""
        if self._loop is None or not self.app.is_running:
            return False
        if not self._scheduled:
            self._scheduled = True
            self._loop.call_soon_threadsafe(self._print_pending)
        return True

    def _print_pending(self) -> None:
        self._scheduled = False
        app = self.app
        if not app.is_running or self._loop is None:
            return
        if app._running_in_terminal:  # An editor or a shell command owns the screen.
            self._scheduled = True
            self._loop.call_later(0.1, self._print_pending)
            return
        if self.full.open:  # The full view shows the chat; the lines wait for its end.
            app.invalidate()
            return
        text = self.writer.take()
        if not text:
            return
        self.writer.keep(text)
        output = app.output
        output.write_raw(BEGIN_SYNC)
        app.renderer.erase()
        output.write_raw(text.replace("\n", "\r\n"))
        output.flush()
        app._redraw()
        output.write_raw(END_SYNC)
        output.flush()

    def _chat_lines(self) -> List[str]:
        return self.writer.chat_lines() if isinstance(self.writer, ScreenWriter) else []

    def toggle_full(self) -> None:
        """/full: the chat on the whole screen, and back. The normal scrollback is kept."""
        if not isinstance(self.writer, ScreenWriter):
            return
        self.app.renderer.erase()  # Hides the prompt on the normal screen first.
        self.full.toggle()
        self.app.renderer.full_screen = self.full.open
        if not self.full.open:
            self._print_pending()  # What was printed meanwhile goes to the scrollback now.
        self.app.invalidate()

    def set_title(self, text: str) -> None:
        self.app.output.set_title(text)
        self.app.output.flush()

    def ring(self) -> None:
        """Ask for attention; most terminals mark the tab or bounce the icon."""
        self.app.output.bell()

    # Running ------------------------------------------------------------

    async def run(self, main: Callable[[], Any]) -> None:
        """Show the prompt until :meth:`leave`; ``main`` runs beside it."""
        self._loop = asyncio.get_running_loop()

        def start() -> None:
            self.app.create_background_task(main())
            self.app.create_background_task(self._animate())
            if self.activity is not None:
                self.app.create_background_task(self.activity.watch())

        try:
            await self.app.run_async(pre_run=start)
        except EOFError:
            pass
        finally:
            self._loop = None
            self.console.file.flush()

    def leave(self) -> None:
        if self.app.is_running and not self.app.is_done:
            self.app.exit()

    async def _animate(self) -> None:
        shown = None
        while True:
            await asyncio.sleep(FRAME_SECONDS)
            if not (self.busy or self.menu is not None):
                shown = None
                continue
            if not self.still:
                self.app.invalidate()
                continue
            # A still screen (plain_text) redraws when the step changes, not every frame.
            title = self.status().title
            if title != shown:
                shown = title
                self.app.invalidate()

    async def choose_async(
        self,
        title: str,
        options: Sequence[Option],
        selected: Optional[str] = None,
        on_move: Callable[[str], None] = lambda _value: None,
        inline: bool = False,
        preamble: str = "",
    ) -> Optional[str]:
        """Ask in place of the input box. What was typed there is kept."""
        if not options:
            return None
        if self._loop is None:
            return await super().choose_async(title, options, selected, inline)
        answer: asyncio.Future[Optional[str]] = self._loop.create_future()

        def done(value: Optional[str]) -> None:
            # A key pressed before the question appeared must not answer it.
            if not answer.done() and time.monotonic() - shown > 0.25:
                answer.set_result(value)

        # One question at a time, and never under the user's fingers: the rest of a
        # sentence and its Enter would answer it.
        while self.menu is not None or self._is_typing():
            await asyncio.sleep(0.05)
        self.reply_text = ""
        self.menu = MenuView(
            title,
            options,
            done,
            selected,
            on_move,
            self._room,
            inline and not self.still,
            preamble,
            numbered=self.still,
            redraw=self.app.invalidate,
        )
        shown = time.monotonic()
        menu = self.menu
        self.app.layout.focus(menu.window)
        self.app.invalidate()
        try:
            return await answer
        finally:
            # What Enter sent with the answer, or text the menu left for the box.
            self.reply_text, self.menu_highlight, self.menu = menu.reply, menu.highlight, None
            if menu.kept:
                self.buffer.text = " ".join(filter(None, [self.buffer.text, menu.kept]))
                self.buffer.cursor_position = len(self.buffer.text)
            self.app.layout.focus(self.buffer)
            self.app.invalidate()

    def asking(self) -> bool:
        return self.menu is not None

    def _is_typing(self) -> bool:
        return time.monotonic() - self._typed_at < TYPING_PAUSE_SECONDS

    def _note_typing(self, _buffer: Any) -> None:
        self._typed_at = time.monotonic()

    async def ask_reason(self, title: str) -> str:
        """Let the user type a reason in the box; "" when none is typed or Escape is pressed."""
        if not self.app.is_running:
            return ""
        self._reason = asyncio.get_running_loop().create_future()
        # What was being typed for later is kept, as with any other question.
        typed, pastes = self.buffer.text, list(self._pastes)
        self.buffer.reset()
        self.console.print(Text(title, LOOK.warn))
        try:
            return await self._reason
        finally:
            self._reason = None
            self.buffer.reset()
            self.buffer.text, self._pastes[:] = typed, pastes
            self.buffer.cursor_position = len(typed)

    async def with_terminal(self, work: Callable[[], Any]) -> Any:
        """Hand the whole terminal to ``work``, which runs in a thread."""
        if self._loop is None:
            return work()
        async with in_terminal():
            return await asyncio.to_thread(work)

    # Keys ---------------------------------------------------------------

    def _submit(self) -> None:
        text = self.buffer.text
        if self._reason is not None and not self._reason.done():
            for label, paste in self._pastes:
                text = text.replace(label, paste)
            self._reason.set_result(" ".join(text.split())[:MAX_REASON])
            return
        if not text.strip():
            if self.plan_open():  # An empty Enter is the go of an open plan.
                self.on_submit("")
            return
        self.starts = []  # Sending the box is the answer to the starts.
        self.buffer.append_to_history()
        self.buffer.reset()
        self._sent()
        self._typed_at = float("-inf")  # Done typing.
        for label, paste in self._pastes:
            text = text.replace(label, paste)
        self._pastes.clear()
        self.on_submit(text.strip())

    def _screen_keys(self) -> KeyBindings:
        bindings = KeyBindings()
        listing = Condition(lambda: self.buffer.complete_state is not None)

        panel = Condition(self._panel_open)
        # Keys of the panel work only while the box is empty, so that typing is never lost.
        chosen = panel & Condition(lambda: not self.buffer.text)

        asking_reason = Condition(lambda: self._reason is not None and not self._reason.done())

        @bindings.add("escape", filter=asking_reason & ~listing)
        def _no_reason(_event) -> None:
            self._reason.set_result("")

        # On /full, Esc goes back to the console and does not stop the work.
        full_on = Condition(lambda: self.full.open and self.menu is None)
        stop_when = ~listing & Condition(lambda: self.busy) & ~panel & ~asking_reason & ~full_on

        @bindings.add("escape", filter=stop_when)
        def _stop(_event) -> None:
            self.on_interrupt()

        # Esc always stops; the user may add one key for it (anka.cli.keys_console).
        if self.keys.get("stop"):
            bindings.add(self.keys["stop"], filter=stop_when)(_stop)

        @bindings.add("escape", filter=full_on & ~listing & ~asking_reason)
        def _leave_full(_event) -> None:
            self.toggle_full()

        @bindings.add("pageup", filter=full_on)
        def _full_up(_event) -> None:
            self.full.move(-self._full_rows(), self._full_rows())
            self.app.invalidate()

        @bindings.add("pagedown", filter=full_on)
        def _full_down(_event) -> None:
            self.full.move(self._full_rows(), self._full_rows())
            self.app.invalidate()

        @bindings.add("up", filter=full_on & ~listing & Condition(lambda: not self.buffer.text))
        def _full_line_up(_event) -> None:
            self.full.move(-1, self._full_rows())
            self.app.invalidate()

        @bindings.add("down", filter=full_on & ~listing & Condition(lambda: not self.buffer.text))
        def _full_line_down(_event) -> None:
            self.full.move(1, self._full_rows())
            self.app.invalidate()

        @bindings.add("escape", filter=panel & ~listing & ~asking_reason & ~full_on)
        def _close_panel(_event) -> None:
            self.activity.close()

        plan_waiting = (
            Condition(lambda: self.plan_open() and not self.busy and self.menu is None)
            & ~listing
            & ~panel
            & ~asking_reason
            & ~full_on
        )

        @bindings.add("escape", filter=plan_waiting)
        def _leave_plan(_event) -> None:
            self.on_plan_leave()

        @bindings.add(
            "c-t", filter=Condition(lambda: self.activity is not None and self.menu is None)
        )
        def _activity(_event) -> None:
            self.activity.toggle()

        @bindings.add("up", filter=chosen)
        def _up(_event) -> None:
            self.activity.move(-1)

        @bindings.add("down", filter=chosen)
        def _down(_event) -> None:
            self.activity.move(1)

        @bindings.add("enter", filter=chosen)
        def _enter(_event) -> None:
            self.activity.enter()

        @bindings.add("c-c", filter=Condition(lambda: self.busy and not self.buffer.text))
        def _interrupt(_event) -> None:
            self.on_interrupt()

        @bindings.add(
            "enter",
            filter=Condition(
                lambda: (
                    self.busy
                    and not self.buffer.text
                    and self.menu is None
                    and self.browse_waiting()
                )
            ),
        )
        def _go_on(_event) -> None:
            self.on_go_on()

        @bindings.add("c-b", filter=Condition(lambda: self.busy and not self.buffer.text))
        def _background(_event) -> None:
            self.on_background()

        @bindings.add("f5", filter=Condition(lambda: self.menu is None))
        def _voice(_event) -> None:
            self.on_voice_key()

        for number in "123":

            @bindings.add(number, filter=Condition(self._starts_showing))
            def _start(_event, index=int(number) - 1) -> None:
                if index < len(self.starts):
                    self.buffer.text = self.starts[index][1]
                    self.buffer.cursor_position = len(self.buffer.text)
                    self.starts = []

        @bindings.add(
            "left",
            filter=Condition(
                lambda: (
                    not self.buffer.text
                    and not self.busy
                    and self.menu is None
                    and self.answer_nav is not None
                )
            ),
        )
        def _answer_before(_event) -> None:
            self.answer_nav(-1)

        @bindings.add(
            "right",
            filter=Condition(
                lambda: (
                    not self.buffer.text
                    and not self.busy
                    and self.menu is None
                    and self.answer_nav is not None
                )
            ),
        )
        def _answer_after(_event) -> None:
            self.answer_nav(1)

        # "[" and "]" in the empty box during work, not Esc+arrow: Esc stops the work.
        @bindings.add(
            "[",
            filter=Condition(lambda: self.busy and not self.buffer.text and len(self.later) > 1),
        )
        def _later_up(_event) -> None:
            self.move_later(-1)

        @bindings.add(
            "]",
            filter=Condition(lambda: self.busy and not self.buffer.text and len(self.later) > 1),
        )
        def _later_down(_event) -> None:
            self.move_later(1)

        @bindings.add(
            "up",
            filter=Condition(
                lambda: (
                    not self.buffer.text
                    and bool(self.later or self.waiting)
                    and self.menu is None
                    and not self._panel_open()
                    and not self.full.open
                )
            ),
        )
        def _take_back(_event) -> None:
            self.take_back()

        @bindings.add(
            "escape",
            "escape",
            filter=~listing & Condition(lambda: not self.busy and self.menu is None),
        )
        def _escape_twice(_event) -> None:
            # Twice clears the box; in the empty box it opens /rewind, as nothing runs.
            if self.buffer.text:
                self._clear_box()
            else:
                self.on_submit("/rewind")

        @bindings.add("s-tab")
        def _mode(_event) -> None:
            self.state.cycle_mode()
            self.on_mode()

        @bindings.add(keys_console.key_for(self.keys, "details"))
        def _details(_event) -> None:
            self.on_details()

        @bindings.add(keys_console.key_for(self.keys, "editor"))
        def _editor(event) -> None:
            event.current_buffer.open_in_editor()

        @bindings.add(keys_console.key_for(self.keys, "search"))
        def _history(event) -> None:
            event.app.create_background_task(self._search_history())

        @bindings.add("<bracketed-paste>")
        def _paste(event) -> None:
            text = event.data.replace("\r\n", "\n").replace("\r", "\n")
            if text.count("\n") >= PASTE_LINES:
                label = _paste_label(len(self._pastes) + 1, text)
                self._pastes.append((label, text))
                text = label
            self.buffer.insert_text(text)

        @bindings.add(keys_console.key_for(self.keys, "paste_image"))
        def _picture(event) -> None:
            event.app.create_background_task(self._paste_image())

        return bindings

    def _open_paste_at_cursor(self) -> bool:
        text, cursor = self.buffer.text, self.buffer.cursor_position
        for label, paste in self._pastes:
            if not label.startswith("[pasted text"):
                continue  # A picture stands for a file, not for its text.
            start = text.find(label)
            while start >= 0:
                if start <= cursor <= start + len(label):
                    self.buffer.text = text[:start] + paste + text[start + len(label) :]
                    self.buffer.cursor_position = start
                    self._pastes.remove((label, paste))
                    return True
                start = text.find(label, start + 1)
        return False

    async def _paste_image(self) -> None:
        path = await asyncio.to_thread(clipboard_image)
        if path is None:
            self.console.print(Text(t("There is no picture in the clipboard"), LOOK.muted))
            return
        label = f"[{t('picture')} {len(self._pastes) + 1}]"
        self._pastes.append((label, f"'{path}'"))
        self.buffer.insert_text(f"{label} ")

    async def _search_history(self) -> None:
        entries = list(dict.fromkeys(reversed(list(self.buffer.history.get_strings()))))[:500]
        options = [
            Option(entry, clip(" ".join(entry.split()), max(20, self._columns() - 8)))
            for entry in entries
        ]
        choice = await self.choose_async(t("Earlier requests"), options)
        if choice:
            self.buffer.text = choice
            self.buffer.cursor_position = len(choice)


def _paste_label(number: int, text: str) -> str:
    return f"[pasted text {number}: {text.count(chr(10)) + 1} lines]"


def plain(text: str) -> str:
    """Remove terminal control sequences from command output."""
    text = re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])", "", text)
    # A progress bar redraws its line; only its last state is of interest.
    return "\n".join(line.rstrip("\r").rsplit("\r", 1)[-1] for line in text.split("\n"))
