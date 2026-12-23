"""The console's command table, shared by help, completion, and dispatch."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Command:
    """One slash command."""

    name: str
    description: str
    group: str
    usage: str = ""


COMMAND_LIST = (
    Command("/task", "Change the project, whatever the wording", "Work", "<request>"),
    Command("/ask", "Ask without changing anything", "Work", "<question>"),
    Command("/plan", "Plan changes without writing files", "Work"),
    Command("/act", "Allow workspace changes", "Work"),
    Command("/retry", "Send the last request again", "Work"),
    Command("/diff", "Show uncommitted changes", "Project"),
    Command("/test", "Run the project's tests in the sandbox", "Project"),
    Command("/undo", "Revert the last applied task", "Project"),
    Command("/status", "Workspace, model, and safety status", "Project"),
    Command("/queue", "List queued tasks, or add / cancel one", "Unattended", "[add|cancel] …"),
    Command("/work", "Run queued tasks now, without questions", "Unattended"),
    Command(
        "/mode", "Ask before writing (safe) or not (autonomous)", "Settings", "safe|autonomous"
    ),
    Command("/model", "Show or change the model", "Settings", "[model-id]"),
    Command("/models", "List usable models", "Settings"),
    Command("/login", "Save a provider API key", "Settings", "<provider>"),
    Command("/config", "Configuration files and limits", "Settings"),
    Command("/tools", "What Anka may do in this workspace", "Settings"),
    Command("/doctor", "Diagnose the installation", "Settings"),
    Command("/new", "Start a new conversation", "Session"),
    Command("/sessions", "List earlier conversations", "Session"),
    Command("/resume", "Continue an earlier conversation", "Session", "<session-id>"),
    Command("/usage", "Tokens and cost of this session", "Session"),
    Command("/clear", "Clear the screen", "Session"),
    Command("/help", "Show this help", "Session"),
    Command("/exit", "Leave Anka", "Session"),
)

COMMANDS: Dict[str, Command] = {command.name: command for command in COMMAND_LIST}
ALIASES = {"/quit": "/exit", "/q": "/exit", "/info": "/status", "/?": "/help"}


def resolve_command(name: str) -> Optional[Command]:
    """Look a command up by its exact name or alias."""
    lowered = name.lower()
    return COMMANDS.get(ALIASES.get(lowered, lowered))


def suggest_command(name: str) -> Optional[str]:
    """Return the closest command to a mistyped one."""
    matches: List[str] = difflib.get_close_matches(name.lower(), COMMANDS, n=1, cutoff=0.6)
    return matches[0] if matches else None
