# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""How the agent's work looks in the console."""

from __future__ import annotations

import asyncio
import io
import json
import re
import time
from dataclasses import replace
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

from rich.console import Console, Group, RenderableType
from rich.text import Text

from anka.agent import answer_page, hidden
from anka.agent.events import AgentEvents, Approval, Decision, FileChange
from anka.agent.for_people import for_people
from anka.agent.mcp import PREFIX
from anka.agent.tools import ToolOutcome
from anka.cli.free_notes import show_move
from anka.cli.language import counted, t
from anka.cli.ui.activity import Activity, PlanNote
from anka.cli.ui.composer import Status, request_band
from anka.cli.ui.diff import diff_lines, diff_stats, render_diff_lines
from anka.cli.ui.palette import LOOK
from anka.cli.ui.screen import Screen, plain
from anka.cli.ui.select import Option
from anka.cli.ui.style import (
    AnswerMarkdown,
    duration,
    gutter,
    printable,
    seconds_text,
    split_complete_blocks,
)
from anka.execution.validation import ValidationStatus

QUIET_SECONDS = 8.0
# The answers that keep an approval for a while; see Permissions.grant.
SPANS_BY_ANSWER = {"hour": "hour", "day": "day", "chat": "chat"}
# A question's picture stays only where at least this many rows of the screen stay free.
EMPTY_ROWS = 8
MENU_ROWS = 3
DIFF_LINES = 12
OUTPUT_LINES = 6
PREVIEW_LINES = 4
# How long the mascot shows a result before it returns to work.
FEELING_SECONDS = 2.0
MOODS = {
    "list_files": "reading",
    "read_file": "reading",
    "search": "searching",
    "fetch_url": "searching",
    "research": "searching",
    "web_search": "searching",
    "edit_file": "writing",
    "edit_files": "writing",
    "rewrite_code": "writing",
    "write_file": "writing",
    "delete_file": "writing",
    "rename_symbol": "writing",
    "run_command": "running",
    "start_program": "running",
    "read_program": "running",
    "update_plan": "planning",
    "remember": "writing",
    "forget": "writing",
}
# A reply that starts like this may be a tool call or reasoning written as text.
HIDDEN_START = re.compile(
    r"\A\s*(?:```\w*\s*)?(?:T|TO|TOO|TOOL\b.*)?\Z|\A\s*<think>(?:(?!</think>).)*\Z|"
    r"\A\s*<(?:t(?:h(?:i(?:n(?:k)?)?)?)?)?\Z",
    re.DOTALL,
)
REASONING = re.compile(r"\A\s*<think>.*?</think>\s*", re.DOTALL)
TEXT_CALL = re.compile(
    r"^\s*(?:```\w*\s*)?TOOL\s*:?\s*\{.*|<tool_call>.*|^\s*<[\u200b\s]*\uff5cDSML\uff5c.*",
    re.DOTALL | re.MULTILINE,
)
EDITING = {
    "edit_file": "Editing",
    "edit_files": "Editing",
    "write_file": "Writing",
    "delete_file": "Deleting",
}
KEPT = ("passed", "failed", "not run")
PROGRAM_VERBS = {
    "start_program": "Started",
    "read_program": "Looked at program",
    "stop_program": "Stopped program",
}
BUSY_LABELS = {
    "list_files": "Listing files",
    "read_file": "Reading",
    "search": "Searching",
    "run_command": "Preparing a command",
    "fetch_url": "Fetching",
    "web_search": "Searching the web",
    "update_plan": "Planning",
    "ask_user": "Asking",
    "research": "Researching",
    "use_skill": "Reading a skill",
    "code_map": "Looking at the code",
    "rename_symbol": "Renaming",
    "ask_agent": "Asking an agent",
    "start_program": "Starting a program",
    "read_program": "Looking at a program",
    "stop_program": "Stopping a program",
    "remember": "Noting",
    "forget": "Removing a note",
    "use_console": "Choosing a console command",
}


def _counted_note(note: str) -> str:
    """Translate notes such as "3 files"."""
    count, _, what = note.partition(" ")
    return t(f"{{count}} {what}", count=count) if count.isdigit() else note


# Tools that may change files without saying which.
CHANGES_UNSEEN = {"run_command", "apply_delegated", "delegate"}


class AgentView(AgentEvents):
    """Print finished steps above the prompt and draw the current one live."""

    # Set by the console for plain_text: no bar drawn beside a diff or a question.
    plain = False

    def bar(self) -> str:
        return "  " if self.plain else "  │ "

    # What the user can do meanwhile; empty where it does not apply.
    STOP_HINT = "esc stops"
    SWITCH_HINT = "/model switches"
    DETAILS_HINT = "Ctrl+O shows all"
    # One line per step that went well; what it printed waits behind Ctrl+O and Ctrl+T.
    QUIET = True
    # After a command has run this long, the one line that says it can go on in the background.
    BACKGROUND_HINT = "ctrl+b runs it in the background"
    BACKGROUND_HINT_SECONDS = 10.0

    def __init__(
        self,
        console: Console,
        screen: Screen,
        on_always: Callable[[], None] = lambda: None,
        on_waiting: Optional[Callable[[str, str], Awaitable[None]]] = None,
    ) -> None:
        self.console = console
        # Whether the user said no to a change or a command in the request that is the last one.
        self.refused = False
        self.screen = screen
        # Called when the user allows all further edits.
        self.on_always = on_always
        # Runs while a question is on screen, with its kind and what it is about.
        self.on_waiting = on_waiting
        # The complete text of recent results, for Ctrl+O.
        self.details: List[str] = []
        self.last_answer = ""
        # What runs now, and what the activity line and its panel show.
        self.activity = Activity()
        self.begin()
        # A failed check stays failed across turns, so that a later pass can say it is mended.
        self.failed_check = False

    def begin(self) -> None:
        """Start showing a new turn."""
        self.started = self.step_started = self.last_output = time.monotonic()
        self.activity.begin_turn()
        self.label, self.subject = "Thinking", ""
        self.progress = ""
        self.model = ""
        # Everything the model wrote to the user in this turn.
        self.said: List[str] = []
        self.steps: List[Dict[str, str]] = []
        # The path of a file that was read, or else a sentence.
        self.explored: List[Tuple[str, str]] = []
        self.output = ""
        self._hidden: Optional[List[str]] = None  # The keys a command must not show; see hidden.py.
        self.mood = "thinking"
        # The files changed in this turn (path -> added, removed, binary), and the tests' verdict.
        self.turn_files: Dict[str, Tuple[int, int, bool]] = {}
        self.turn_tests: Tuple[str, str] = ("", "")
        # Whether the person said no to a change in this turn, and whether anything may have changed
        # all the same: if not, the answer's words ("updated") must not be the last word.
        self.turn_declined = self.turn_touched = False
        # Asked at the end of a turn for the step to offer on its line: (label, request) or None.
        self.pick_step: Optional[Callable[[bool, bool], Optional[Tuple[str, str]]]] = None
        self.feeling, self.feeling_until = "", 0.0
        # A quiet mood chosen by an event (done, mended), only while the user has moods on.
        self.event, self.event_until = "", 0.0
        self._shown_change = self._shown_note = False
        self._first = True
        self._after_step = False  # Steps that follow each other stand close together.
        self._clear_reply()

    def _clear_reply(self) -> None:
        self.raw = self.reasoning = ""
        self.committed = 0
        self.tool, self.tool_input = "", ""

    def end(self) -> None:
        """Print what is still held back, and the line that sums up the turn."""
        self._flush_explored()
        if self.QUIET:
            self._summary()
        if self.turn_declined and not self.turn_touched:
            self.console.print(Text(t("Nothing was changed: you said no."), LOOK.warn))
        self._event("done", t("Done."))
        self.activity.end_turn()

    def _summary(self) -> None:
        """One grey line under the answer: the files with their lines, the tests, the time."""
        parts: List[Tuple[str, str]] = []
        for path, (added, removed, binary) in self.turn_files.items():
            if parts:
                parts.append((", ", LOOK.muted))
            parts.append((printable(path), LOOK.muted))
            if binary:
                parts.append((f" {t('binary file')}", LOOK.muted))
            else:
                parts += [(f" +{added}", LOOK.good), (f" -{removed}", LOOK.bad)]
        tests, color = self.turn_tests
        if not self.turn_files and not tests:
            return  # An answer with nothing changed or tested needs no line of its own.
        if tests:
            parts += [(" · ", LOOK.faint), (t(tests), color or LOOK.muted)]
        step = self.pick_step(bool(self.turn_files), bool(tests)) if self.pick_step else None
        if step:  # Tab takes the request behind the label.
            parts += [(" · ", LOOK.faint), (t("Tab: {step}", step=step[0]), LOOK.muted)]
        parts += [(" · ", LOOK.faint), (duration(time.monotonic() - self.started), LOOK.muted)]
        self.console.print(Text.assemble(*parts), no_wrap=True, overflow="ellipsis")

    # Printing -----------------------------------------------------------

    def _block(self, *lines: RenderableType) -> None:
        """Print a piece of the conversation, with room around it."""
        self._flush_explored()
        self._space(False)
        for line in lines:
            self.console.print(line, highlight=False)

    def _step(self, line: Text) -> None:
        """Print a step that is over, in one line below the step before it."""
        if not self.QUIET:
            self._block(line)
            return
        self._flush_explored()
        self._space(True)
        self.console.print(line, no_wrap=True, overflow="ellipsis", highlight=False)

    def _space(self, step: bool) -> None:
        if not self._first and not (step and self._after_step):
            self.console.print()
        self._first, self._after_step = False, step

    def _line(self, *parts: Any) -> None:
        """Print one line, cut off rather than wrapped."""
        text = Text.assemble(*parts)
        self.console.print(text, no_wrap=True, overflow="ellipsis", highlight=False)

    def _headline(
        self, verb: str, subject: str = "", note: str = "", color: str = "", limit: int = 0
    ) -> Text:
        subject = printable(subject)
        if limit and len(subject) > limit:
            subject = f"{subject[: limit - 1]}…"
        if self.QUIET:  # A sign for how it went; the dot is for what Anka says.
            sign = {LOOK.bad: "✗", LOOK.muted: "·"}.get(color, "✓")
            text = Text.assemble(
                (f"  {sign} ", color or LOOK.good), (t(verb), LOOK.muted if subject else "")
            )
        else:
            text = Text.assemble(("● ", color or LOOK.accent), (t(verb), "bold"))
        if subject:
            text.append(f" {subject}")
        if note:
            text.append(f"  {note}", style=LOOK.muted)
        return text

    @staticmethod
    def _wish(title: str, subject: str = "") -> Text:
        """The first line of something that Anka asks the user."""
        text = Text.assemble(("● ", LOOK.accent), (printable(title), "bold"))
        return text.append(f" {printable(subject)}") if subject else text

    def _flush_explored(self) -> None:
        """Reading is routine: many steps share one entry."""
        if not self.explored:
            return
        merged = self._explored_lines()
        self.explored = []
        if self.QUIET:  # Folded: Ctrl+T shows what was read.
            return
        if not self._first:
            self.console.print()
        self._first = False
        shown = (
            merged
            if len(merged) <= 8
            else [*merged[:7], t("… {count} more steps", count=len(merged) - 7)]
        )
        self.console.print(self._headline("Explored", color=LOOK.muted))
        for item in shown:
            self._line((f"  ⎿ {item}", LOOK.muted))

    def _explored_lines(self) -> List[str]:
        """Describe what was looked at; files read in a row share a line."""
        lines: List[str] = []
        files: List[str] = []
        for path, text in [*self.explored, ("", "")]:
            if path:
                if path not in files:
                    files.append(path)
                continue
            if files:
                names = ", ".join(files)
                lines.append(names if self.QUIET else t("Read {files}", files=names))
                files = []
            if text and text not in lines:
                lines.append(text)
        return lines

    def _record(self, change: FileChange) -> None:
        added, removed = diff_stats(change)
        self.turn_files[printable(change.path)] = (added, removed, change.is_binary)

    def _change_thing(self, change: FileChange) -> Callable[[Console], None]:
        """The full diff of a change a question is about; Ctrl+O keeps it after the answer."""
        if change.is_binary:
            return lambda console: console.print(Text(f"  {t('binary file')}", style=LOOK.muted))
        lines = diff_lines(change)
        self._remember("\n".join(lines))
        return lambda console: render_diff_lines(console, lines, limit=0)

    def _picture(self, build: Callable[[Console], None]) -> str:
        """What ``build`` prints, as terminal text with its colors, at the console's width."""
        stream = io.StringIO()
        canvas = Console(
            file=stream,
            width=self.console.width,
            color_system=self.console.color_system,  # type: ignore[arg-type]
            force_terminal=True,
        )
        build(canvas)
        return stream.getvalue()

    def _change(self, change: FileChange, color: str = "", limit: int = DIFF_LINES) -> None:
        if self.QUIET:  # Folded into the line after the answer; the diff is behind Ctrl+O.
            self._record(change)
            self._remember("\n".join(diff_lines(change)))
            return
        if change.is_binary:
            self._step(self._headline(change.verb, change.path, t("binary file"), color))
            return
        added, removed = diff_stats(change)
        head = self._headline(change.verb, change.path, color=color)
        head.append(f"  +{added}", style=LOOK.good)
        if removed:
            head.append(f" -{removed}", style=LOOK.bad)
        lines = diff_lines(change)
        self._step(head)
        # A long change that needs no approval now is behind Ctrl+O.
        if not (self.QUIET and limit and len(lines) > limit):
            render_diff_lines(self.console, lines, limit=limit)
            self._after_step = False
        self._remember("\n".join(lines))

    def _remember(self, text: str) -> None:
        # What a person reads: the words written for the model are left out.
        self.details = [*self.details[-9:], for_people(text)]

    def show_details(self) -> None:
        """Print the last shortened result in full."""
        if not self.details:
            return
        text = self.details.pop()
        self.console.print()
        self.console.print(Text(printable(text), style=LOOK.muted))

    # The model's reply --------------------------------------------------

    @property
    def text(self) -> str:
        """The part of the reply that is meant for the user."""
        if HIDDEN_START.match(self.raw):
            return ""
        return TEXT_CALL.sub("", REASONING.sub("", self.raw))

    def stream(self, kind: str, fragment: str) -> None:
        if show_move(kind, fragment, self.notice):
            return
        if kind == "progress":  # What a local model's server says now; not output, so no quiet.
            self.progress = fragment
            return
        now = self.last_output = time.monotonic()
        if kind == "start":
            self.progress = ""
            if self.model and fragment != self.model:
                self.notice(
                    t(
                        "{model} did not answer, switched to {other}",
                        model=self.model,
                        other=fragment,
                    )
                )
            self.model, self.label, self.step_started = fragment, "Thinking", now
            self.subject = ""
            self.mood = "thinking"
            self._clear_reply()
        elif kind == "reasoning":
            self.reasoning = (self.reasoning + fragment)[-2_000:]
        elif kind == "tool":
            self.tool, self.tool_input, self.subject = fragment, "", ""
            self.label = EDITING.get(fragment, BUSY_LABELS.get(fragment, "Working"))
            self.mood = MOODS.get(fragment, "thinking")
        elif kind == "tool_input":
            self.tool_input += fragment
        elif kind == "text":
            self.raw += fragment
            self.label = "Writing"
            self.mood = "writing"
            text = self.text
            end = split_complete_blocks(text)
            if end > self.committed:
                block, first = text[self.committed : end], self.committed == 0
                self.committed = end
                self._print_text(block, first)

    def message(self, text: str) -> None:
        self.last_answer = text
        self.activity.say(text)
        self.said.append(text)
        streamed = self.text[: self.committed].lstrip()
        rest = text[len(streamed) :] if streamed and text.startswith(streamed) else text
        if streamed and rest is text and self.committed:
            rest = self.text[self.committed :]
        self._print_text(rest, not streamed)
        self._clear_reply()

    def _print_text(self, block: str, first: bool) -> None:
        if not block.strip():
            return
        if answer_page.has_page(block):  # A page is shown with /page, not printed as code.
            block = answer_page.without_pages(block, t("This answer has a page: /page opens it"))
        if self.QUIET:
            rendered: RenderableType = AnswerMarkdown(block.strip("\n"))
        else:
            rendered = gutter(AnswerMarkdown(block.strip("\n")), "●" if first else " ", "bold")
        if first:
            self._block(rendered)
        else:
            self.console.print()
            self.console.print(rendered)

    # Tools --------------------------------------------------------------

    def tool_started(self, name: str, args: Dict[str, Any]) -> None:
        self.activity.action_started(name, args)
        self.step_started = self.last_output = time.monotonic()
        self.output = ""
        self.tool, self.tool_input = "", ""
        self._shown_change = self._shown_note = False
        subject = str(args.get("command") or args.get("path") or args.get("pattern") or "")
        verb = "Running" if name == "run_command" else EDITING.get(name, BUSY_LABELS.get(name, ""))
        self.label, self.subject = verb, " ".join(subject.split())
        self.mood = MOODS.get(name, "thinking")

    def tool_output(self, fragment: str) -> None:
        if self._hidden is None:
            self._hidden = hidden.known_values()
        # Masked again as a whole: a key cut in two by one fragment shows once the next one lands.
        self.output = hidden.hide(self.output + fragment, self._hidden)[-20_000:]
        self.last_output = time.monotonic()

    def tool_finished(self, name: str, args: Dict[str, Any], outcome: ToolOutcome) -> None:
        self._finished_in_activity(name, outcome)
        elapsed = time.monotonic() - self.step_started
        self.label, self.subject, self.output = "Thinking", "", ""
        self.mood = "thinking"
        told_why = outcome.note == "declined" and name not in {"remember", "forget"}
        refused = outcome.declined or told_why
        if not refused and (outcome.change is not None or name in CHANGES_UNSEEN):
            self.turn_touched = True
        if refused:  # With a reason, the work goes on.
            self.turn_declined = self.turn_declined or "path" in args
            if self.QUIET:
                what = args.get("path") or args.get("command") or args.get("url") or name
                said = t("Refused: {what}", what=printable(str(what)))
                self.console.print(
                    Text(f"  ⎿ {said}", style=LOOK.warn), no_wrap=True, overflow="ellipsis"
                )
            else:
                self.console.print(Text("  ⎿ " + t("Declined"), style=LOOK.warn))
        elif outcome.change is not None:
            if (
                self.QUIET
            ):  # Counted in the line after the answer, even when its question showed it.
                self._record(outcome.change)
            if not self._shown_change:
                self._change(outcome.change)
            if outcome.note and outcome.note != "no change":
                self.console.print(Text(f"  ⎿ {outcome.note}", style=LOOK.warn))
        elif name == "rename_symbol" and not outcome.failed:
            for change in outcome.changes:
                self._change(change)
            subject = f"{args['old']} → {args['new']}"
            if not self.QUIET:
                self._step(self._headline("Renamed", subject, note=outcome.note))
        elif outcome.command is not None:
            self._show_command(str(args["command"]), outcome, elapsed)
        elif name in {"list_files", "read_file", "search", "code_map"}:
            path, text = self._exploration(name, args, outcome)
            if self.QUIET and outcome.failed:
                self._block(Text(f"  ✗ {text}", style=LOOK.bad))
            else:
                self.explored.append((path, text))
        elif name == "ask_user":
            answer = outcome.note or t("no answer")
            self._block(
                self._wish(str(args["question"])),
                Text(f"  ⎿ {printable(answer)}", style=LOOK.muted),
            )
        elif name.startswith(PREFIX):
            server, _, tool = name[len(PREFIX) :].partition("__")
            summary = json.dumps(args, ensure_ascii=False) if args else ""
            color = LOOK.muted if outcome.failed else ""
            if not self.QUIET or outcome.failed:
                self._step(
                    self._headline("Used", f"{server} · {tool} {summary}", color=color, limit=160)
                )
            self._show_result(outcome.note or outcome.content)
        elif name == "research" and not outcome.failed:
            questions = outcome.note.splitlines()
            self._block(
                self._headline(
                    "Researched", counted(len(questions), "{count} question", "{count} questions")
                ),
                *(Text(f"{self.bar()}{printable(item)}", style=LOOK.muted) for item in questions),
            )
            self._remember(outcome.content)
        elif name in PROGRAM_VERBS and not outcome.content.startswith("Error:"):
            subject = str(args.get("command") or f"#{args.get('number')}")
            color = LOOK.bad if outcome.failed else ""
            if not self.QUIET or outcome.failed:
                self._step(self._headline(PROGRAM_VERBS[name], subject, color=color, limit=160))
            self._show_result(outcome.note)
        elif name == "web_search" and not outcome.failed:
            if not self.QUIET:
                self._step(self._headline("Searched", str(args["query"]), limit=100))
            self._show_result(outcome.note or outcome.content)
        elif name in {"remember", "forget"}:
            self._show_note(name == "remember", outcome)
        elif name not in {"update_plan", "use_console"}:  # The console shows what it runs.
            subject = str(
                args.get("url")
                or args.get("query")
                or args.get("path")
                or args.get("command")
                or args.get("name")
                or ""
            )
            verb = {
                "fetch_url": "Fetched",
                "web_search": "Searched",
                "use_skill": "Read skill",
                "ask_agent": "Asked agent",
            }.get(name, name)
            if outcome.failed:
                self._block(
                    self._headline(verb, subject, color=LOOK.muted, limit=100),
                    *_reason_texts(outcome.content),
                )
            elif not self.QUIET:
                self._step(self._headline(verb, subject, limit=100))
            self._picture_lines(outcome)

    def _picture_lines(self, outcome: ToolOutcome) -> None:
        """A picture a tool returned: its name and size. The bytes stay in the window, not on disk."""
        for ref in outcome.picture_refs:
            line = t("{name}, {size} bytes", name=ref["name"], size=ref["size"])
            self._line((self.bar(), LOOK.faint), (printable(str(line)), LOOK.muted))

    def _finished_in_activity(self, name: str, outcome: ToolOutcome) -> None:
        detail = ""
        if outcome.change is not None:
            added, removed = diff_stats(outcome.change)
            detail = f"+{added} -{removed}"
        # Only a command's output is shown when opened; a file's text is not copied here.
        if outcome.command is not None:
            output = plain(outcome.command.output)
        else:
            output = outcome.note
        self.activity.action_finished(
            name,
            failed=outcome.failed,
            declined=outcome.declined,
            detail=detail,
            output=output,
        )

    def _show_note(self, kept: bool, outcome: ToolOutcome) -> None:
        """Show a note the moment it is kept or removed, in full, and how to take that back."""
        if outcome.note == "declined":
            self.console.print(Text("  ⎿ " + t("Declined"), style=LOOK.warn))
            return
        if outcome.failed:
            reason = outcome.content.splitlines()[0].replace("Error: ", "")
            title = t("Kept no note") if kept else t("Removed no note")
            self._block(
                self._headline(title, color=LOOK.muted),
                Text(f"  ⎿ {printable(reason)}", style=LOOK.muted),
            )
            return
        back = t("/memory removes or changes it") if kept else t("/memory add puts it back")
        if self._shown_note:  # The user has just read it in the question.
            done = t("Noted") if kept else t("Note removed")
            self.console.print(Text(f"  ⎿ {done} · {back}", style=LOOK.muted))
            return
        self._block(
            self._headline(t("Noted for later conversations") if kept else t("Removed a note")),
            gutter(Text(printable(outcome.note), style="bold"), " "),
            Text(f"  ⎿ {back}", style=LOOK.muted),
        )

    def _show_result(self, text: str) -> None:
        """Print the start of a longer text; the rest is there on request."""
        if self.QUIET:
            self._remember(text)
            return
        lines = [line for line in printable(plain(text)).splitlines() if line.strip()]
        for line in lines[:OUTPUT_LINES]:
            self._line((self.bar(), LOOK.faint), (line, LOOK.muted))
        hidden = len(lines) - OUTPUT_LINES
        if hidden > 0:
            hint = f" · {t(self.DETAILS_HINT)}" if self.DETAILS_HINT else ""
            more = t("… {count} more lines", count=hidden)
            self.console.print(Text(f"{self.bar()}{more}{hint}", style=LOOK.faint))
            self._remember(text)

    @staticmethod
    def _exploration(name: str, args: Dict[str, Any], outcome: ToolOutcome) -> Tuple[str, str]:
        note = _counted_note(outcome.note) or t("failed")
        if name == "read_file":
            path = printable(str(args.get("path", "")))
            if not outcome.failed:
                return path, ""
            text = t("Could not read {files}", files=path)
        elif name == "code_map":
            subject = str(args.get("symbol") or args.get("path") or t("the project"))
            text = t("Looked up {name} ({note})", name=subject, note=note)
        elif name == "search":
            where = str(args.get("files") or "")
            text = t(
                'Searched "{pattern}" in {files} ({note})'
                if where
                else 'Searched "{pattern}" ({note})',
                pattern=args.get("pattern", ""),
                files=where,
                note=note,
            )
        else:
            pattern = str(args.get("pattern") or "").strip("*/.")
            text = t(
                "Listed {pattern} ({note})" if pattern else "Listed the project ({note})",
                pattern=args.get("pattern"),
                note=note,
            )
        return "", printable(" ".join(text.split()))

    def _show_command(self, command: str, outcome: ToolOutcome, elapsed: float) -> None:
        assert outcome.command is not None
        result = outcome.command
        good = result.returncode == 0
        self._feel(good)
        first, *more = command.splitlines()
        head = self._headline(
            "Ran", first + (" …" if more else ""), color=LOOK.good if good else LOOK.bad, limit=300
        )
        if self.QUIET and good:
            self._remember(f"$ {command}\n{plain(result.output)}")
            return
        self._step(head)
        self._after_step = False
        lines = [line for line in printable(plain(result.output)).splitlines() if line.strip()]
        shown = lines[-OUTPUT_LINES:]
        hidden = len(lines) - len(shown)
        if hidden:
            hint = f" · {t(self.DETAILS_HINT)}" if self.DETAILS_HINT else ""
            above = t("… {count} more above", count=hidden)
            self.console.print(Text(f"{self.bar()}{above}{hint}", style=LOOK.faint))
        for line in shown:
            self._line((self.bar(), LOOK.faint), (line, LOOK.muted))
        state = (
            t("stopped: time limit")
            if result.timed_out
            else t("exit code {code}", code=result.returncode)
        )
        self.console.print(
            Text.assemble(
                ("  ⎿ ", LOOK.faint),
                ("✓ " if good else f"✗ {state} ", LOOK.good if good else LOOK.bad),
                (duration(elapsed), LOOK.muted),
            )
        )
        if hidden:
            self._remember(f"$ {command}\n{plain(result.output)}")

    def plan(self, steps: Sequence[Dict[str, str]]) -> None:
        self.steps = list(steps)
        notes = self.activity.set_plan(steps)
        if not self.QUIET:
            for note in notes:
                self._plan_note(note)
        # The console shows the plan with Ctrl+T, not in the flow of the answer.

    def _plan_note(self, note: PlanNote) -> None:
        """The plan in the flow: all of it when it is new, then only what changed."""
        if note.kind == "head":
            self._block(self._headline("Plan", note=f"{note.done}/{note.total}"))
            return
        if note.kind == "more":
            more = t("{count} more", count=note.text)
            self.console.print(Text(f"  … {more}", LOOK.muted))
            return
        mark = {"done": "✓", "in_progress": "▶"}.get(note.status, "○")
        color = {"done": LOOK.good, "in_progress": LOOK.accent}.get(note.status, LOOK.muted)
        line = f"  {mark} {printable(note.text)}"
        if note.kind == "done":
            line += f"  {note.done}/{note.total}"
            if note.seconds >= 0:
                line += f" · {duration(note.seconds)}"
        self.console.print(Text(line, style=color), no_wrap=True, overflow="ellipsis")

    def working(self, label: str) -> None:
        self.label, self.subject, self.step_started = label, "", time.monotonic()
        self.last_output = self.step_started
        self.mood = "writing" if label.startswith("Summarizing") else "running"
        self._clear_reply()

    def _feel(self, good: bool) -> None:
        """Let the mascot react to a result."""
        self.feeling = "happy" if good else "sad"
        self.feeling_until = time.monotonic() + FEELING_SECONDS

    def current_mood(self, now: float) -> str:
        """What the mascot shows: a fresh result, silence, or the step in progress."""
        if LOOK.moods and now < self.event_until:
            return self.event
        if now < self.feeling_until:
            return self.feeling
        if self.mood in {"thinking", "writing"} and now - self.last_output > QUIET_SECONDS:
            return "waiting"
        if self.mood == "thinking" and self.screen.state.mode == "plan":
            return "planning"
        return self.mood

    def notice(self, text: str) -> None:
        self._block(Text(f"! {printable(t(text))}", style=LOOK.warn))

    def _event(self, mood: str, line: str) -> None:
        """A quiet mood and one line, when the user has moods on; nothing otherwise."""
        if not LOOK.moods:
            return
        self.event, self.event_until = mood, time.monotonic() + 4 * FEELING_SECONDS
        self.console.print(Text(line, style=LOOK.muted), no_wrap=True, overflow="ellipsis")

    def tests(self, report: Any, attempt: int) -> None:
        if report.status is ValidationStatus.FAILED:
            self.failed_check = True
        elif report.status is ValidationStatus.PASSED and self.failed_check:
            self.failed_check = False
            self._event("mended", t("Mended: the check passes again."))
        if report.status in {ValidationStatus.PASSED, ValidationStatus.FAILED}:
            self._feel(report.status is ValidationStatus.PASSED)
        if report.status is ValidationStatus.FAILED and self.QUIET:
            self.turn_tests = ("Tests failed", LOOK.bad)
        if report.status is ValidationStatus.PASSED and self.QUIET:
            self.turn_tests = ("Tests passed", LOOK.good)
        elif report.status is ValidationStatus.PASSED:
            title = t("Tests passed after the repair") if attempt else t("Tests passed")
            note = f"{', '.join(report.commands)} · {duration(report.duration_seconds)}"
            self._step(self._headline(title, note=note, color=LOOK.good))
        elif report.status is ValidationStatus.FAILED:
            self._block(self._headline("Tests failed", note=report.reason, color=LOOK.bad))
            lines = printable(plain(report.output)).strip().splitlines()
            for line in lines[-OUTPUT_LINES:]:
                self._line((self.bar(), LOOK.faint), (line, LOOK.muted))
            if report.affected_only:
                note = t("Only tests the change affects ran; all tests run once these pass")
                self._line((f"  {note}", LOOK.muted))
            self._remember(plain(report.output))
        elif "no runnable tests" not in report.reason:
            if self.QUIET:
                self.turn_tests = ("Tests did not run", LOOK.warn)
            else:
                self._step(
                    self._headline("Tests did not run", note=t(report.reason), color=LOOK.muted)
                )

    def proof(self, proven: bool) -> None:
        if proven:
            text, color = "The tests fail without this change, so they check it", LOOK.muted
        else:
            text, color = "The changed tests also pass without this change", LOOK.warn
        self.console.print(Text(f"  ⎿ {t(text)}", style=color))

    def site_check(self, result) -> None:
        """The head line is said by the console itself; the proof card keeps the rest."""

    def kept_tests(self, results) -> None:
        counts = {status: sum(1 for item in results if item.status == status) for status in KEPT}
        text = t(
            "Kept tests: {passed} passed, {failed} failed, {waiting} not run",
            passed=counts["passed"],
            failed=counts["failed"],
            waiting=counts["not run"],
        )
        color = LOOK.bad if counts["failed"] else LOOK.muted
        self.console.print(Text(f"  ⎿ {text}", style=color))
        for item in results:
            if item.status != "passed":
                line = f"{item.name}: {t(item.status)}, {printable(item.shown())}"
                self.console.print(Text(f"    {line}", style=LOOK.muted))

    def untested(self, places: str) -> None:
        text = f"{t('No test runs these new lines')}: {printable(places)}"
        self.console.print(Text(f"  ⎿ {text}", style=LOOK.warn))

    # Questions ----------------------------------------------------------

    async def _approve_steps(self, request, yes, no, each, always, thing) -> Decision:
        title = t("Change {count} files?", count=len(request.changes))
        first = [yes, each, no]
        answer = (
            await self._question_with(title, [*first, always], request.kind, request.title, thing)
            if self.QUIET and thing is not None
            else await self._question(title, [*first, always], request.kind, request.title)
        )
        if answer == "always":
            self.on_always()
            return Decision(True, always=True)
        if answer == "each":
            return Decision(False, each=True)
        return Decision(answer == "yes")

    async def approve(self, request: Approval) -> Decision:
        decision = await self._decide(request)
        if not decision.allowed:
            self.refused = True  # The user said no to something in this request.
        return decision

    async def _decide(self, request: Approval) -> Decision:
        if request.kind == "edit" and self.screen.state.mode == "auto" and not request.asked_by:
            return Decision(True, always=True)  # Switched with Shift+Tab meanwhile.
        if request.kind in {"note", "note_removal"}:
            return await self._approve_note(request)
        yes, no = Option("yes", t("Yes"), key="y"), Option("no", t("No, stop here"), key="n")
        thing: Optional[Callable[[Console], None]] = None
        if len(request.changes) > 1:  # Several files of one step: all are shown, one answer.
            for change in request.changes:
                if self.QUIET:
                    part = self._change_thing(change)
                    thing = part if thing is None else _both(thing, part)
                else:
                    self._change(change, limit=0)
            self._shown_change = True
            each = Option("each", t("Ask about each file"), key="f")
            always = Option(
                "always", t("Yes, and stop asking about edits"), "⇧Tab", key="a", widens=True
            )
            return await self._approve_steps(request, yes, no, each, always, thing)
        if request.change is not None:
            # In full: nobody should approve lines they were not shown.
            if self.QUIET:
                thing = self._change_thing(request.change)
            else:
                self._change(request.change, limit=0)
            self._shown_change = True
            always = Option(
                "always", t("Yes, and stop asking about edits"), "⇧Tab", key="a", widens=True
            )
        else:
            command, _, meaning = request.detail.partition("\n")
            if request.kind == "command":
                command, _, meaning = request.detail.rpartition("\n")
            wish = {
                "command": "Wants to run",
                "mcp": "Wants to use",
                "search": "Wants to search",
                "program": "Wants to start",
            }.get(request.kind, "Wants to fetch")
            if request.kind == "mcp":
                command = request.detail
                meaning = request.where or "Outside the sandbox: this program is your own"
            if request.kind == "program":
                command = request.detail
                meaning = "Outside the sandbox. Keeps running until it is stopped or you leave Anka"
            if self.QUIET:  # The question says what is wanted; the thing comes with it.
                named = request.title if request.kind in {"mcp", "search"} else ""
                # The tool and what is sent to it: nobody should approve data they did not see.
                shown = [printable(part) for part in dict.fromkeys((named, command)) if part]
                thing = self._command_thing("\n".join(shown), meaning)
            else:
                self._block(
                    self._wish(t(wish), request.title if request.kind in {"mcp", "search"} else ""),
                    gutter(Text(printable(command), style="bold"), " "),
                    *([Text(f"  {t(meaning)}", style=LOOK.warn)] if meaning else []),
                )
            covered = request.rule.partition(":")[2]
            if len(covered) > 40:
                covered = t("exactly this")
            always = Option(
                "always",
                t("Yes, always allow {what} in this project", what=covered),
                key="a",
                widens=True,
            )
            # Shorter trust for the same rule; what cannot be taken back is never kept.
            timed = []
            if request.remember and request.rule:
                timed = [
                    Option("hour", t("Yes, for an hour"), key="h", widens=True),
                    Option("day", t("Yes, for a day"), key="d", widens=True),
                    Option("chat", t("Yes, until Anka is closed"), key="c", widens=True),
                ]
        if request.change is not None:
            title = t(f"{request.change.verb} {{subject}}?", subject=request.change.path)
        else:
            question = {
                "command": "Run this command?",
                "mcp": "Use this tool?",
                "search": "Search for this?",
                "program": "Start this program?",
                "knowledge": "Search the knowledge base?",
                "server": "Start this server?",
            }
            title = t(question.get(request.kind, "Fetch this page?"))
        if request.asked_by:
            # A rule wants this question each time, so there is no "always" to choose.
            self.console.print(
                Text(f"  {t('A rule asks about this: {rule}', rule=request.asked_by)}", LOOK.warn)
            )
        # What lasts longer than this one answer: listed only after "More choices...". The keys
        # of the rest still answer at once, as they did when every choice was listed.
        longer: List[Option] = []
        if not request.asked_by and (request.change is not None or request.remember):
            if request.change is not None and request.folder:
                folder = t("Yes, and stop asking about files in {folder}", folder=request.folder)
                longer.append(Option("folder", folder, key="f", widens=True))
            if request.wide:
                longer.append(
                    Option(
                        "wide",
                        t("Yes, for 4 hours: every command in the sandbox"),
                        key="s",
                        widens=True,
                    )
                )
            if request.change is None:
                longer += timed
            longer.append(always)

        def unlisted(option: Option) -> Option:
            return replace(option, listed=False)

        why = Option("why", t("No, and say why"), key="w", listed=not longer, takes_text=True)
        if longer:
            short = [yes, Option("longer", t("More choices..."), key="l", reveals=True), no]
            first_list = [*short, *(unlisted(item) for item in longer), why]
            second_list = [*longer, unlisted(yes), unlisted(no), why]
        else:
            first_list = [yes, no, why]
            second_list = []

        async def ask(options: Sequence[Option], selected: Optional[str] = None) -> Optional[str]:
            picked = {"selected": selected} if selected else {}
            if self.QUIET and thing is not None:
                return await self._question_with(
                    title, options, request.kind, request.title, thing, **picked
                )
            return await self._question(title, options, request.kind, request.title, **picked)

        answer = await ask(first_list)
        while answer == "longer":
            # A key of a hidden choice opened this list: that choice is the one highlighted.
            answer = await ask(second_list, self.screen.menu_highlight or None)
            if answer is None:  # Escape goes back to the short list.
                answer = await ask(first_list)
        if answer == "always" and request.kind == "edit":
            self.on_always()
        if answer == "why":
            # The reason is the user's own words; the work goes on with it, unlike a plain no.
            # Text typed at the question is the reason already; otherwise ask for it.
            reason = self.screen.reply_text or await self.screen.ask_reason(
                t("Why not? Type it and press Enter. Esc or an empty line stops here.")
            )
            self.step_started = self.last_output = time.monotonic()
            return Decision(False, reason=reason)
        self.step_started = self.last_output = time.monotonic()
        if answer in SPANS_BY_ANSWER:
            return Decision(True, always=True, span=SPANS_BY_ANSWER[answer])
        if answer == "folder":
            return Decision(True, folder=True)
        if answer == "wide":
            return Decision(True, wide=True)
        return Decision(answer in {"yes", "always"}, always=answer == "always")

    def _command_thing(self, command: str, meaning: str) -> Callable[[Console], None]:
        def build(console: Console) -> None:
            console.print(gutter(Text(command, style="bold"), " "))
            if meaning:
                console.print(Text(f"  {t(meaning)}", style=LOOK.warn))

        return build

    async def _question_with(
        self,
        title: str,
        options: Sequence[Option],
        kind: str,
        about: str,
        thing: Callable[[Console], None],
        selected: Optional[str] = None,
    ) -> Optional[str]:
        """The sentence, then the thing, then the choices, all in the question's own region.

        The region is wiped when the user answers, so nothing is left to repeat. Only when it
        would leave less than EMPTY_ROWS rows of the screen is the thing printed as before.
        """
        picked = {"selected": selected} if selected else {}
        picture = self._picture(
            lambda console: (console.print(Text(title, style="bold")), thing(console))
        )
        if picture.count("\n") + len(options) + MENU_ROWS <= self.screen.rows() - EMPTY_ROWS:
            return await self._question("", options, kind, about, preamble=picture, **picked)
        thing(self.console)
        return await self._question(title, options, kind, about, **picked)

    async def _approve_note(self, request: Approval) -> Decision:
        """Show a note in full and ask. Nothing here allows later notes without asking."""
        kept = request.kind == "note"
        meaning = (
            t("Anka reads it again in every later conversation about this project")
            if kept
            else t("Anka wrote it in an earlier conversation")
        )
        self._block(
            self._wish(t("Wants to note") if kept else t("Wants to remove a note")),
            gutter(Text(printable(request.detail), style="bold"), " "),
            Text(f"  {meaning}", style=LOOK.warn),
        )
        self._shown_note = True
        title = t("Keep this note?") if kept else t("Remove this note?")
        options = [Option("yes", t("Yes"), key="y"), Option("no", t("No, go on without"), key="n")]
        answer = await self._question(title, options, "note", printable(request.detail))
        self.step_started = self.last_output = time.monotonic()
        return Decision(answer == "yes")

    async def ask(self, question: str, options: Sequence[str]) -> Optional[str]:
        choices = [Option(o, printable(o)) for o in options]
        return await self._question(printable(question), choices, "question", question)

    async def _question(
        self,
        title: str,
        options: Sequence[Option],
        kind: str,
        about: str,
        preamble: str = "",
        selected: Optional[str] = None,
    ) -> Optional[str]:
        self._flush_explored()
        self.console.print()
        self.screen.set_title(t("● Anka needs you"))
        telling = asyncio.ensure_future(self.on_waiting(kind, about)) if self.on_waiting else None
        try:
            return await self.screen.choose_async(
                title, options, selected=selected, inline=self.QUIET, preamble=preamble
            )
        finally:
            if telling is not None:
                # The user is back, so nobody has to be called any more.
                telling.cancel()
                await asyncio.gather(telling, return_exceptions=True)
            self._first = True  # The blank line above the question is still there.
            self.screen.set_title(t("Anka is working"))

    def take_messages(self) -> List[str]:
        typed, self.screen.waiting = self.screen.waiting, []
        for text in typed:
            self._block(request_band(text))
        return typed

    # The live area ------------------------------------------------------

    def render(self) -> Optional[RenderableType]:
        """Draw what the step in progress produced so far, if anything."""
        if self.QUIET:  # One line says what Anka does now; the rest is behind Ctrl+T and Ctrl+O.
            label = self.status().title
            # A local model says what it does (reading, writing, where it runs); see local_progress.
            shown = " · ".join(part for part in (self.progress, t(self.STOP_HINT)) if part)
            return Text.assemble(
                ("● ", LOOK.accent),
                (label, LOOK.muted),
                (f"  {shown}" if shown else "", LOOK.faint),
                no_wrap=True,
                overflow="ellipsis",
            )
        rows: List[RenderableType] = [] if self._first else [Text("")]
        pending = self.text[self.committed :]
        if pending.strip():
            tail = "\n".join(printable(pending).strip("\n").splitlines()[-12:])
            rows += [gutter(Text(tail), " " if self.committed else "●", "bold"), Text("")]
        explored = self._explored_lines()
        if explored and self.QUIET:
            line = self._headline("Explored", ", ".join(explored), color=LOOK.muted)
            line.no_wrap, line.overflow = True, "ellipsis"
            rows.append(line)
        elif explored:
            for item in explored[-3:]:
                rows.append(
                    Text(f"  ⎿ {item}", style=LOOK.muted, no_wrap=True, overflow="ellipsis")
                )
        lines = self._preview()
        for line in lines[-PREVIEW_LINES:]:
            rows.append(
                Text.assemble(
                    (self.bar(), LOOK.faint), (line, LOOK.muted), no_wrap=True, overflow="ellipsis"
                )
            )
        if self.reasoning.strip() and not pending.strip() and not self.tool:
            line = " ".join(printable(self.reasoning).split())[-(self.console.width - 4) :]
            rows.append(Text(line, style=f"italic {LOOK.faint}", no_wrap=True))
        return Group(*rows) if len(rows) > (0 if self._first else 1) else None

    def status(self) -> Status:
        """Name the step in progress."""
        now = time.monotonic()
        details = [seconds_text(now - self.step_started), t(self.STOP_HINT)]
        quiet = now - self.last_output
        if self.progress and self.label in {"Thinking", "Writing"}:
            details = [self.progress, t(self.STOP_HINT)]
        elif quiet > QUIET_SECONDS and self.label in {"Thinking", "Writing"}:
            details = [
                t("quiet for {seconds}s", seconds=f"{quiet:.0f}"),
                t(self.STOP_HINT),
                *([t(self.SWITCH_HINT)] if self.SWITCH_HINT else []),
            ]
        elif self.tool in EDITING and self.tool_input:
            count = self.tool_input.count("\\n") + 1
            details.append(counted(count, "{count} line", "{count} lines"))
        if self.label == "Running" and now - self.step_started >= self.BACKGROUND_HINT_SECONDS:
            details.append(t(self.BACKGROUND_HINT))
        subject = self.subject
        if self.tool and (path := re.search(r'"path"\s*:\s*"([^"]+)"', self.tool_input)):
            subject = path.group(1)
        label = t(f"{self.label} {{subject}}", subject=subject) if subject else t(self.label)
        current = [item["step"] for item in self.steps if item["status"] == "in_progress"]
        return Status(
            self.current_mood(now),
            printable(label),
            " · ".join(details),
            done=sum(item["status"] == "done" for item in self.steps),
            steps=len(self.steps),
            step=printable(current[0]) if current else "",
        )

    def _preview(self) -> List[str]:
        if self.output:
            return [line for line in printable(plain(self.output)).splitlines() if line.strip()]
        if self.tool not in EDITING:
            return []
        match = re.search(r'"(?:content|new_text)"\s*:\s*"', self.tool_input)
        if match is None:
            return []
        raw = self.tool_input[match.end() :]
        end = re.search(r'(?<!\\)(?:\\\\)*"', raw)
        raw = raw[: end.end() - 1] if end else re.sub(r"\\(?:u[0-9a-fA-F]{0,3})?\Z", "", raw)
        try:
            return printable(json.loads(f'"{raw}"')).splitlines()
        except json.JSONDecodeError:
            return []


def _both(
    first: Callable[[Console], None], second: Callable[[Console], None]
) -> Callable[[Console], None]:
    def show(console: Console) -> None:
        first(console)
        second(console)

    return show


MAX_REASON_LINES = 12


def _reason_texts(content: str) -> List[Text]:
    """Every line of why a step failed, the first after the mark; a step of several files shows each file's reason."""
    lines = [
        printable(line) for line in content.replace("Error: ", "", 1).splitlines() if line.strip()
    ]
    shown = [
        Text(f"  ⎿ {line}" if index == 0 else f"    {line}", style=LOOK.muted)
        for index, line in enumerate(lines[:MAX_REASON_LINES])
    ]
    if len(lines) > MAX_REASON_LINES:
        shown.append(Text(f"    … {len(lines) - MAX_REASON_LINES} more", style=LOOK.muted))
    return shown or [Text("  ⎿ ", style=LOOK.muted)]
