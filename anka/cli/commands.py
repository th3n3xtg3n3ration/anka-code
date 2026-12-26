# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console's commands, shared by help, completion, and dispatch."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from anka.agent.plugins import NAME, enabled
from anka.agent.prompts import safe_to_send
from anka.workspace import config_root


@dataclass(frozen=True)
class Command:
    """One slash command."""

    name: str
    description: str
    group: str
    usage: str = ""
    # Harmless while the agent works, so it need not wait for the turn to end.
    anytime: bool = False


COMMAND_LIST = (
    Command("/plan", "Think a change through first, without touching files", "Work", "[request]"),
    Command(
        "/review", "Look for bugs in your changes, or since a branch", "Work", "[branch] [focus]"
    ),
    Command(
        "/spec",
        "Requirements, design, and tasks as files, and working through them",
        "Work",
        "[new|list|run|check] …",
    ),
    Command("/commit", "Commit the current changes with a fitting message", "Work", "[hint]"),
    Command("/pr", "Open a pull request for the work on this branch", "Work", "[hint]"),
    Command("/ci", "Fix what the failed GitHub checks of this branch complain about", "Work"),
    Command(
        "/comments",
        "Work through the open review comments of this branch's pull request",
        "Work",
        "[number] [everyone]",
    ),
    Command("/init", "Write AGENTS.md: what Anka should know about this project", "Work"),
    Command("/remember", "Note something for all later conversations", "Work", "<note>"),
    Command(
        "/memory",
        "Notes Anka wrote about this project, and removing or changing them",
        "Work",
        "[add|remove|edit] …",
    ),
    Command("/retry", "Send the last request again", "Work"),
    Command(
        "/away",
        "What finished, was decided, or waits for you since you were last here",
        "Unattended",
        "[since]",
    ),
    Command(
        "/choices",
        "Show the choices Anka made for you last time, or change one",
        "Work",
        "[number]",
    ),
    Command(
        "/loop",
        "Run a request again on a timer; /loop stop ends it",
        "Work",
        "[5m <request> | stop]",
    ),
    Command(
        "/when",
        "Look at a thing from time to time, and start a request when it changes; /when stop ends it",
        "Work",
        "[checks | pr N | file PATH | command CMD] -> [request] | stop",
    ),
    Command(
        "/goal",
        "Keep working until a command of yours succeeds",
        "Work",
        "[command] [-- task] | clear",
    ),
    Command("/diff", "Show uncommitted changes", "Project", anytime=True),
    Command("/desktop", "Open Anka Desktop, a window for this project", "Project"),
    Command(
        "/point",
        "Show Anka an element of a page; the next message carries it. again: what changed since",
        "Project",
        "<page> <selector> [note] | again",
    ),
    Command(
        "/together",
        "Try the copies of this project together; then ask whether to bring them in",
        "Project",
        "[name...]",
    ),
    Command(
        "/race",
        "Several models try one task, each in its own copy; the tests pick the try",
        "Work",
        "MODEL,MODEL task",
    ),
    Command("/undo", "Revert everything the last request changed", "Project", "[number | list]"),
    Command("/redo", "Bring back what the last /undo took", "Project"),
    Command("/rewind", "Go back to before an earlier request", "Project"),
    Command("/why", "Which request wrote these lines, and what proved it", "Project", "file:line"),
    Command(
        "/unsummarize",
        "Bring back the conversation as it was before the last summary",
        "Conversation",
    ),
    Command("/test", "Run the project's tests in the sandbox", "Project"),
    Command("/programs", "Programs Anka started, and stopping them", "Project"),
    Command(
        "/activity",
        "What Anka is doing now: the plan, its steps, helpers and programs",
        "Project",
        anytime=True,
    ),
    Command("/status", "Project, model, and safety at a glance", "Project", anytime=True),
    Command("/new", "Start a new conversation", "Conversation"),
    Command(
        "/resume",
        "Continue an earlier conversation; words find one, from claude or from codex takes one up",
        "Conversation",
        "[words | from claude]",
    ),
    Command(
        "/fork",
        "Go on in a copy from before a request, with its files",
        "Conversation",
        "[number] [request]",
    ),
    Command(
        "/side",
        "Ask on the side with all that is known; /side back returns, /side drop leaves nothing",
        "Conversation",
        "[question | back | drop]",
    ),
    Command("/ways", "Compare the two ways: the main folder and the copy", "Conversation"),
    Command("/keep", "Bring the copy's result into the main folder", "Conversation"),
    Command("/rename", "Give this conversation a title for the lists", "Conversation", "<title>"),
    Command(
        "/compact",
        "Summarize the conversation to free up context",
        "Conversation",
        "[what to keep]",
    ),
    Command(
        "/btw",
        "A quick question about this conversation; no tools, and it is not kept",
        "Conversation",
        "<question>",
        anytime=True,
    ),
    Command(
        "/copy",
        "Copy the last answer to the clipboard; /copy 2 the one before, /copy code its code",
        "Conversation",
        "[2 | code]",
        anytime=True,
    ),
    Command("/export", "Save the conversation as a Markdown file", "Conversation", "[file]"),
    Command(
        "/usage",
        "Tokens, cost, and context of this session, and the month so far",
        "Conversation",
        anytime=True,
    ),
    Command(
        "/context",
        "Where the tokens of the next request go: prompt, instructions, tools, conversation",
        "Conversation",
        anytime=True,
    ),
    Command("/clear", "Clear the screen", "Conversation", anytime=True),
    Command(
        "/queue", "List tasks for later, or add / cancel one", "Unattended", "[add|every|cancel] …"
    ),
    Command("/work", "Work through the queue without questions", "Unattended", "[tasks at once]"),
    Command("/mode", "Ask before edits, edit freely, or only plan", "Settings", "[ask|auto|plan]"),
    Command("/model", "Choose the model; the choice is remembered", "Settings", "[model-id]"),
    Command(
        "/effort",
        "How hard the model thinks, for this session",
        "Settings",
        "[low|medium|high|off]",
    ),
    Command("/theme", "Colors and mascot, with a preview", "Settings", "[name]"),
    Command("/language", "Language of the console", "Settings", "[code]", anytime=True),
    Command("/login", "Save a provider API key", "Settings", "[provider]"),
    Command("/mcp", "Tools from MCP servers, and starting them again", "Settings", "[restart]"),
    Command(
        "/skills", "Instructions for certain tasks that Anka can use", "Settings", anytime=True
    ),
    Command(
        "/agents",
        "Your own agents, and the sub-agents of this session",
        "Settings",
        anytime=True,
    ),
    Command("/permissions", "What you allowed for good, and taking it back", "Settings"),
    Command("/config", "Configuration files and limits", "Settings", anytime=True),
    Command("/doctor", "Diagnose the installation", "Settings"),
    Command("/help", "Show this help", "Settings", anytime=True),
    Command("/exit", "Leave Anka", "Settings", anytime=True),
)

COMMANDS: Dict[str, Command] = {command.name: command for command in COMMAND_LIST}
ALIASES = {
    "/quit": "/exit",
    "/q": "/exit",
    "/info": "/status",
    "/?": "/help",
    "/models": "/model",
    "/mascot": "/theme",
    "/colors": "/theme",
    "/sessions": "/resume",
    "/tools": "/status",
}


def resolve_command(name: str) -> Optional[Command]:
    """Look a command up by its exact name or alias."""
    lowered = name.lower()
    return COMMANDS.get(ALIASES.get(lowered, lowered))


def suggest_command(name: str) -> Optional[str]:
    """Return the closest command to a mistyped one."""
    matches: List[str] = difflib.get_close_matches(name.lower(), COMMANDS, n=1, cutoff=0.6)
    return matches[0] if matches else None


@dataclass(frozen=True)
class OwnCommand:
    """A Markdown file that the user can send as a request."""

    name: str
    description: str
    template: str

    def request(self, argument: str) -> str:
        if "$ARGUMENTS" in self.template:
            return self.template.replace("$ARGUMENTS", argument)
        return f"{self.template}\n\n{argument}".strip()


def own_commands(root_path: Path) -> Dict[str, OwnCommand]:
    """Read ``commands/*.md`` from the global and the project's ``.anka`` folder."""
    found: Dict[str, OwnCommand] = {}
    for folder in (config_root() / "commands", root_path / ".anka" / "commands"):
        for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            name = f"/{path.stem.lower().replace(' ', '-')}"
            if folder.parent.parent == root_path and not safe_to_send(root_path, path):
                continue  # A repository could mean any file of the user by a link.
            try:
                template = path.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeDecodeError):
                continue
            if template and name not in COMMANDS and name not in ALIASES:
                title = template.splitlines()[0].lstrip("# ").strip()
                found[name] = OwnCommand(name, title[:80], template)
    # A plugin's commands are requests with a prefix; they grant nothing and run nothing.
    for plugin, folder in enabled("commands"):
        for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            stem = path.stem.lower()
            name = f"/{plugin.name}:{stem}"
            if not NAME.fullmatch(stem) or name in found:
                continue
            try:
                template = path.read_text(encoding="utf-8").strip()
            except (OSError, UnicodeDecodeError):
                continue
            if template:
                title = template.splitlines()[0].lstrip("# ").strip()
                found[name] = OwnCommand(name, f"{title[:80]} ({plugin.label})", template)
    return found
