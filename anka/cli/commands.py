# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The console's commands, shared by help, completion, and dispatch."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from anka.agent import trust
from anka.agent.plugins import NAME, enabled
from anka.agent.prompts import safe_to_send
from anka.cli.language import t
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
        "/packages",
        "Look at the packages of this project: names that imitate others, and known holes",
        "Work",
    ),
    Command(
        "/hooks",
        "Your hooks: the list, one off or on, or one written from words",
        "Work",
        "[off|on NUMBER | new WHAT]",
    ),
    Command(
        "/helper",
        "Your agents with their own notes and tasks: a page, a task, work, a goal",
        "Work",
        "[NAME [later] <task> | NAME work | NAME goal <sentence> | list]",
    ),
    Command(
        "/crew",
        "Your helpers work on one aim as a crew, asking one another; show gives the last run",
        "Work",
        "[WHAT | show]",
    ),
    Command(
        "/recipe",
        "Run, continue or check a recipe of steps, or write one from words",
        "Work",
        "[NAME words | continue [NAME] | check NAME | new <what>]",
    ),
    Command(
        "/simulator",
        "Build your iPhone app, run it in the simulator and picture the screen; simctl cannot tap",
        "Work",
        "[run | picture | status]",
    ),
    Command(
        "/desk",
        "Use a desktop program with the mouse and keys while you watch; stop at once",
        "Work",
        "[use PROGRAM | look PROGRAM | press NAME in PROGRAM | type TEXT in PROGRAM | key KEY in PROGRAM | click X Y in PROGRAM | stop | status]",
    ),
    Command(
        "/signin",
        "Sign in to a site yourself in a window of Anka's browser; Anka keeps only the session",
        "Work",
        "[sign in to SITE | I am signed in to SITE | sign me out of SITE | list]",
    ),
    Command(
        "/site",
        "Learn a web page task from plain steps, or run one learned before",
        "Work",
        "[learn this as NAME: steps | do NAME for WORD]",
    ),
    Command(
        "/parts",
        "Split a goal into parts, each in a copy of its own, then check them together",
        "Work",
        "[GOAL | again]",
    ),
    Command(
        "/spec",
        "Requirements, design, and tasks as files, and working through them",
        "Work",
        "[new|list|run|check] …",
    ),
    Command(
        "/website",
        "A small website from a description, written in site/ after a yes; change or publish it",
        "Work",
        "<description> | change <words> | publish <owner/repo>",
    ),
    Command(
        "/image",
        "A picture from words, or an edit of a picture of the project, after a yes",
        "Work",
        "<what to draw> | edit <file> <words>",
    ),
    Command("/commit", "Commit the current changes with a fitting message", "Work", "[hint]"),
    Command(
        "/pr",
        "Open a pull request for the work on this branch",
        "Work",
        "[hint] | follow [number] | follow stop",
    ),
    Command("/ci", "Fix what the failed GitHub checks of this branch complain about", "Work"),
    Command(
        "/labels",
        "Write the GitHub workflow that starts work on an issue labelled anka, or reviews a pull request labelled anka-review, after a yes",
        "Work",
    ),
    Command(
        "/comments",
        "Work through the open review comments of this branch's pull request",
        "Work",
        "[number] [everyone]",
    ),
    Command("/init", "Write AGENTS.md: what Anka should know about this project", "Work"),
    Command("/remember", "Note something for all later conversations", "Work", "<note>"),
    Command(
        "/overview",
        "A standing overview of the project, made without a model; check says when it is old",
        "Work",
        "[check]",
    ),
    Command(
        "/guidance",
        "Project guidance from web addresses: fetched once; a text counts only after your yes",
        "Work",
        "[add <address>|accept <number>|refresh <number>|remove <number>]",
    ),
    Command(
        "/rule",
        "Rule files kept for you to name: list them, or load one into this conversation",
        "Work",
        "[number|name]",
    ),
    Command(
        "/sources",
        "Your sources: folders outside the project and web pages you added; list, add a path or an address, find, update, remove",
        "Work",
        "[add <path or address>|find <words>|update <number>|remove <number>]",
    ),
    Command(
        "/forget",
        "Remove a note that these words name, or ask which one",
        "Work",
        "[words]",
    ),
    Command(
        "/memory",
        "Notes Anka wrote about this project, and removing or changing them",
        "Work",
        "[add|remove|edit|find] …",
    ),
    Command("/retry", "Send the last request again; the earlier answer is kept beside it", "Work"),
    Command(
        "/answers",
        "Show the other answers to the last request; left and right move between them",
        "Work",
        "[left | right]",
    ),
    Command(
        "/away",
        "What finished, was decided, or waits for you since you were last here",
        "Unattended",
        "[since]",
    ),
    Command(
        "/keepalive",
        "How to keep this console running when the terminal closes",
        "Unattended",
    ),
    Command(
        "/webcall",
        "How a web service starts work in this project, with its secret",
        "Unattended",
    ),
    Command(
        "/all",
        "Every conversation and task on this computer: what runs, waits, or ended",
        "Unattended",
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
        "/always",
        "Orders that Anka carries out at set times, also without this console",
        "Work",
        "[add every 2h REQUEST | remove N | pause N | resume N]",
    ),
    Command(
        "/goal",
        "Keep working until a command of yours succeeds, or until a rough aim is met: it becomes one checkable goal first",
        "Work",
        "[command -- task | aim | clear]",
    ),
    Command("/map", "Draw a map of the project, or show the saved one", "Project", "[saved]"),
    Command(
        "/diff",
        "Show uncommitted changes; /diff tool opens them in your diff tool",
        "Project",
        "[tool]",
        anytime=True,
    ),
    Command(
        "/scan",
        "Scan the whole project for security problems, the rules and then the model",
        "Project",
        "[--no-model]",
    ),
    Command(
        "/merge",
        "Merge a pull request you name, once it is approved and its checks passed",
        "Project",
        "NUMBER [merge|squash|rebase]",
    ),
    Command(
        "/guide",
        "Changed files in reading order; mark: remember files as seen",
        "Project",
        "[mark FILE...]",
        anytime=True,
    ),
    Command("/desktop", "Open Anka Desktop, a window for this project", "Project", "[install]"),
    Command(
        "/phone",
        "Look at and write to the work from a phone at home; stop ends it",
        "Project",
        "[stop]",
    ),
    Command(
        "/link",
        "Let this system open anka:// links with Anka, after a yes",
        "Settings",
        "[install|remove|status]",
    ),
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
        "/pair",
        "Let an outside program see the questions Anka waits for and answer some of them",
        "Project",
        "[NAME | list | remove NAME | stop]",
    ),
    Command(
        "/check-site", "Open the project's site, press its buttons and say what is wrong", "Project"
    ),
    Command("/close-page", "Close the page Anka keeps open", "Project"),
    Command(
        "/activity",
        "What Anka is doing now: the plan, its steps, helpers and programs",
        "Project",
        anytime=True,
    ),
    Command("/status", "Project, model, and safety at a glance", "Project", anytime=True),
    Command("/new", "Start a new conversation", "Conversation", "[private]"),
    Command(
        "/resume",
        "Continue an earlier conversation; words find one, delete removes one, "
        "from claude or from codex takes one up",
        "Conversation",
        "[words | delete | from claude]",
    ),
    Command(
        "/find",
        "Search this conversation: requests, answers, commands and their output",
        "Conversation",
        "<words>",
    ),
    Command(
        "/attach",
        "Give the output of the last !! command to the model with the next request",
        "Project",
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
    Command(
        "/ask-me",
        "Ask one question at a time until the task is clear; enough ends it, then the task goes on",
        "Work",
        "[task]",
    ),
    Command("/ways", "Compare the two ways: the main folder and the copy", "Conversation"),
    Command("/keep", "Bring the copy's result into the main folder", "Conversation"),
    Command("/rename", "Give this conversation a title for the lists", "Conversation", "<title>"),
    Command(
        "/chats",
        "Other conversations of this project: list them, open one, rename one (asks first), or say where one runs",
        "Conversation",
        "[open N | rename N name | stop N]",
    ),
    Command(
        "/chat",
        "Chat apps (Slack, Discord, Telegram): what waits, approve or refuse a proposal, send a file to you or to a member, the answers from a chat, members, off. Setup and run are in the terminal",
        "Work",
        "[pending | approve N | refuse N | send FILE APP | approvals APP on|off | members APP add|remove NAME | off APP]",
    ),
    Command(
        "/inbox",
        "Work other open conversations asked of this one: list it, or say yes or no to one number; nothing runs without your yes",
        "Conversation",
        "[yes N | no N]",
    ),
    Command(
        "/give",
        "Give work to an open conversation: it waits there for its user's yes, runs in its own mode, and you hear the outcome",
        "Conversation",
        "N work",
    ),
    Command(
        "/start",
        "Start a background session in its own copy of the project: NAME :: WORK; it runs while this console is open",
        "Conversation",
        "NAME :: WORK",
    ),
    Command(
        "/stop-all",
        "Stop what this conversation runs: the work, the loop, watches, programs, helpers and sessions; deletes nothing",
        "Conversation",
        anytime=True,
    ),
    Command(
        "/stop",
        "Ask a background session this conversation started to stop, between its steps: its name or its number",
        "Conversation",
        "NAME",
    ),
    Command(
        "/broadcast",
        "Send one question to every open conversation after your yes; each answers by itself and changes nothing there",
        "Conversation",
        "QUESTION",
    ),
    Command(
        "/handover",
        "Carry this conversation on in Telegram after your yes, or stop it: telegram or stop",
        "Conversation",
        "telegram | stop",
    ),
    Command(
        "/rename-session",
        "Give a background session this conversation started another name; its work does not change",
        "Conversation",
        "NAME :: NEW NAME",
    ),
    Command(
        "/ask",
        "Ask an open conversation a question; it reads it at its next request, and its answer comes back to this conversation by itself",
        "Conversation",
        "N question",
    ),
    Command(
        "/live",
        "Conversations open now in every console and window: project, what each works on, how long",
        "Conversation",
    ),
    Command(
        "/note",
        "Leave a note for another conversation of this project; it reaches that one as data",
        "Conversation",
        "N note",
    ),
    Command(
        "/pin",
        "Keep this conversation first in /resume, and out of the clean-up; a colour marks it; up and down change its place",
        "Conversation",
        "[off | up | down | red | green | blue | yellow | magenta | cyan]",
    ),
    Command(
        "/skill",
        "Write a skill from this conversation or from words, or remove one",
        "Settings",
        "new [words] | remove NAME",
    ),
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
        "/page",
        "Open the last page of this conversation in the browser: a small page to click, that runs scripts only",
        "Conversation",
        anytime=True,
    ),
    Command(
        "/views",
        "Pages, panels and commands that installed plugins bring: /views open, panel or run",
        "Conversation",
        "[open | panel | run] [plugin:name]",
    ),
    Command(
        "/copy",
        "Copy the last answer to the clipboard; /copy 2 the one before, /copy code its code, /copy context the request and its files for another chat, /copy picture a picture file",
        "Conversation",
        "[2 | code | context]",
        anytime=True,
    ),
    Command(
        "/voice",
        "Speak instead of typing: /voice records, /voice again puts the words in the box; "
        "also a sound FILE, speak on|off to hear answers, model SIZE for the speech model",
        "Conversation",
        "[FILE | speak on|off | model SIZE [yes]]",
        anytime=True,
    ),
    Command("/export", "Save the conversation as a Markdown file", "Conversation", "[file]"),
    Command(
        "/sync",
        "Copy the notes and skills to your sync folder, after you see the plan; the folder is your sync_folder setting",
        "Conversation",
        "[folder]",
    ),
    Command(
        "/knowledge",
        "Use a knowledge base of one of your tool servers for searches, or stop; the settings keep it",
        "Work",
        "[use SERVER | stop]",
    ),
    Command(
        "/stages",
        "Run the stages of STAGES.md, or a plan the model writes for the words you give, each stage in a fresh conversation, after a yes; /stages undo N takes one back",
        "Work",
        "[undo N | what to do]",
    ),
    Command(
        "/versions",
        "List the kept versions of a page; /versions FILE NUMBER puts one back, after a yes",
        "Project",
        "FILE [number]",
    ),
    Command(
        "/share",
        "Put the conversation on a private link, after you see what goes out; /share off takes it down",
        "Conversation",
        "[off]",
    ),
    Command(
        "/tidy",
        "Rewrite the text in the box into a clear request; you still send it",
        "Conversation",
    ),
    Command(
        "/save", "Save the conversation as a file Anka can open again", "Conversation", "[file]"
    ),
    Command("/open", "Show a saved conversation file; it gives no rights", "Conversation", "FILE"),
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
        "/full",
        "The chat on the whole screen, with its own scrolling; Esc goes back",
        "Conversation",
        anytime=True,
    ),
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
    Command("/logout", "Remove a saved provider API key, after a yes", "Settings", "<provider>"),
    Command(
        "/publish",
        "Put a folder of the project on a live page, after a yes; or take a page down",
        "Settings",
        "[list|FOLDER OWNER/REPO|down PAGE]",
    ),
    Command(
        "/place",
        "Places on your own computers: send a long job there, look at it later",
        "Settings",
        "[list|window|add NAME HOST|run [NAME] TASK|status JOB|log JOB [LINES]|stop JOB|remove-job JOB|remove NAME]",
    ),
    Command(
        "/mcp",
        "Tools from MCP servers, and starting them again",
        "Settings",
        "[add|list|remove|restart]",
    ),
    Command(
        "/plugins",
        "Plugins: what is installed, a list to pick from, turning on their servers",
        "Settings",
        "[browse|allow NAME|catalog FILE]",
    ),
    Command(
        "/skills", "Instructions for certain tasks that Anka can use", "Settings", anytime=True
    ),
    Command(
        "/agents",
        "Your own agents, and the sub-agents of this session",
        "Settings",
        anytime=True,
    ),
    Command(
        "/permissions",
        "What you allowed for good, taking one back, or trying a rule for a week first",
        "Settings",
    ),
    Command(
        "/config",
        "Configuration files and limits; a setting changes with its new value, undo takes it back",
        "Settings",
        "[KEY [VALUE] | undo | outdated]",
        anytime=True,
    ),
    Command("/doctor", "Diagnose the installation", "Settings"),
    Command("/help", "Show this help", "Settings", "[all]", anytime=True),
    Command("/exit", "Leave Anka", "Settings", anytime=True),
    Command("/backup", "Your settings, notes and conversations in one file", "Settings", "[FILE]"),
    Command("/log", "What Anka wrote down about its last runs and errors", "Settings"),
    Command("/record", "What was allowed, refused and run in this project", "Project"),
    Command("/audit", "Whether the audit log of actions is whole", "Project"),
    Command("/company", "Which computer and company rules are in use", "Project"),
    Command(
        "/build",
        "Which branded build this is, with its defaults and colours; from a signed preset",
        "Settings",
    ),
    Command(
        "/team",
        "The team's shared setup: use PATH, status, or accept DIGEST; nothing in it counts before the yes",
        "Project",
        "use PATH | status | accept DIGEST",
    ),
    Command(
        "/approve",
        "Say yes to one change in an approval folder, with your own key file",
        "Project",
        "DIGEST KEY_FILE",
    ),
    Command(
        "/models",
        "The models you can choose, as /model lists them",
        "Settings",
    ),
    Command(
        "/import",
        "Bring Kiro's tool servers and agents over, after showing each one",
        "Settings",
        "kiro",
    ),
    Command(
        "/feedback",
        "Your words to the maker: shown and written to a file; a browser issue opens only on your yes",
        "Settings",
        "WORDS",
    ),
    Command(
        "/changes",
        "What changed in a release, from the changelog; the newest one by default",
        "Settings",
        "[VERSION]",
    ),
    Command(
        "/bugreport",
        "A redacted report to attach to a bug; shown first, written to a file, nothing sent",
        "Settings",
        "[FILE]",
    ),
    Command(
        "/keys", "The keys of the console, and whether each is yours or the default", "Settings"
    ),
    Command(
        "/statusline",
        "Choose the fields of the line under the box",
        "Settings",
    ),
    Command(
        "/style",
        "How answers are worded: short, explain, teach, off, or a style of your own",
        "Settings",
        "[short|explain|teach|off|NAME]",
    ),
)

# Older names that still work when typed, and are not listed: /sources replaces both.
OLD_NAMES = (
    Command("/source", "Same as /sources, for web pages", "Work"),
    Command("/folder", "Same as /sources, for folders", "Work"),
)
COMMANDS: Dict[str, Command] = {command.name: command for command in (*COMMAND_LIST, *OLD_NAMES)}
# The keys of the console, for /help and for "?" in the empty box.
KEYS = (
    ("Enter while Anka works", "Add to the request; Anka reads it at the next step"),
    ("Esc", "Stop the current work"),
    ("Shift+Tab", "Ask before edits / edit freely / plan only"),
    ("Ctrl+O", "Show the last shortened output or diff in full"),
    ("Ctrl+R", "Search earlier requests"),
    ("Ctrl+G", "Write the request in your editor"),
    ("Ctrl+J", "New line"),
    ("@path", "Mention a file; pictures are attached"),
    ("Ctrl+V", "Attach the picture in the clipboard"),
    ("!command", "Run a shell command yourself"),
    ("Ctrl+S", "Put the request aside; in the empty box, bring it back"),
    ("Esc Esc", "Clear the box; in the empty box, open /rewind"),
    ("Up, in the empty box", "The text that Ctrl+C or Esc Esc cleared"),
    ("Tab on a long paste", "Show the text of the paste again"),
    ("?", "Show these keys in the box"),
    ("Ctrl+Z", "Suspend Anka (macOS, Linux); fg brings it back"),
    ("Ctrl+C twice, Ctrl+D", "Leave"),
)
# What most people need; "/" and "/help" show these first.
COMMON = ("/help", "/new", "/resume", "/undo", "/rewind", "/model", "/mode", "/commit")
# Other words for a command, in English and Turkish, for finding it by its meaning.
SYNONYMS = {
    "/undo": "back revert cancel geri al vazgeç",
    "/rewind": "back earlier go geri dön önceki",
    "/fork": "copy branch kopya",
    "/new": "fresh reset clear yeni temizle",
    "/resume": "continue sessions earlier devam",
    "/model": "models change ai değiştir",
    "/mode": "ask edit plan approve mod",
    "/status": "info usage durum",
    "/usage": "cost money spent tokens harcama",
    "/help": "keys commands yardım tuşlar",
    "/test": "tests run testler çalıştır",
    "/commit": "git save kaydet",
    "/clear": "screen temizle ekran",
    "/full": "full screen fullscreen tam ekran büyük",
    "/exit": "quit leave çık",
}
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


# The commands that the branded build hides (anka/company/brand.py), without the slash.
HIDDEN: set = set()


def hide(names: Sequence[str]) -> None:
    HIDDEN.clear()
    HIDDEN.update(name.lower() for name in names)


def is_hidden(name: str) -> bool:
    """Whether the typed name, or the command an alias stands for, is hidden by this build."""
    if not HIDDEN:
        return False
    typed = name.lower().lstrip("/")
    target = ALIASES.get("/" + typed, "/" + typed).lstrip("/")
    return typed in HIDDEN or target in HIDDEN


def resolve_command(name: str) -> Optional[Command]:
    """Look a command up by its exact name or alias; a command this build hides is not found."""
    if is_hidden(name):
        return None
    lowered = name.lower()
    return COMMANDS.get(ALIASES.get(lowered, lowered))


# Words that a phrase may carry without meaning for the command it asks for.
LOOSE_WORDS = frozenset(
    {"a", "an", "and", "for", "in", "it", "me", "my", "of", "on", "the", "to", "with"}
)


def find_commands(query: str) -> List[Command]:
    """Commands that fit the words typed after the slash: names first, then meanings."""
    typed = query.lower().strip()
    if not typed:
        return [COMMANDS[name] for name in COMMON if not is_hidden(name)]
    if is_hidden(typed):  # A name this build hides suggests nothing, so Enter keeps what was typed.
        return []
    # A phrase finds a command when each of its meaningful words finds a word of the command.
    parts = [part for part in re.findall(r"\w+", typed) if part not in LOOSE_WORDS]
    ranked = []
    for position, command in enumerate(COMMAND_LIST):
        if is_hidden(command.name):
            continue
        words = _words(command)
        if command.name.startswith("/" + typed):
            rank = 0
        elif any(word.startswith(typed) for word in words):
            rank = 1
        elif len(parts) > 1 and _phrase_rank(parts, command, words):
            rank = _phrase_rank(parts, command, words)
        elif len(typed) >= 3 and difflib.get_close_matches(typed, words, n=1, cutoff=0.8):
            rank = 2  # A small typo is forgiven.
        else:
            continue
        ranked.append((rank, position, command))
    return [command for _rank, _position, command in sorted(ranked, key=lambda item: item[:2])]


def _phrase_rank(parts: List[str], command: Command, words: List[str]) -> int:
    """1 when every word of a phrase finds a word of the command, 2 when most do or its name does; else 0."""
    hits = sum(any(word.startswith(part) for word in words) for part in parts)
    if hits == len(parts):
        return 1
    if hits >= 2 and hits * 2 >= len(parts):
        return 2
    if any(command.name[1:].startswith(part) for part in parts):
        return 2
    return 0


def _words(command: Command) -> List[str]:
    text = " ".join((command.name[1:], t(command.description), SYNONYMS.get(command.name, "")))
    return re.findall(r"\w+", text.lower())


def suggest_command(name: str) -> Optional[str]:
    """Return the closest command to a mistyped one, by its name or by what it does."""
    matches: List[str] = difflib.get_close_matches(name.lower(), COMMANDS, n=1, cutoff=0.6)
    if matches:
        return matches[0]
    found = find_commands(name.lstrip("/"))
    return found[0].name if found and len(name) > 2 else None


@dataclass(frozen=True)
class OwnCommand:
    """A Markdown file that the user can send as a request."""

    name: str
    description: str
    template: str

    def request(self, argument: str) -> str:
        """The request this file makes of the argument; see PLACEHOLDER for the rules."""
        if not placeholders_used(self.template):
            return f"{self.template}\n\n{argument}".strip()
        words = split_words(argument)
        missing: List[int] = []

        def fill(match: "re.Match[str]") -> str:
            if match.group(0) == "$ARGUMENTS":
                return argument
            number = int(match.group(1) or match.group(3))
            if number <= len(words):
                return words[number - 1]
            if match.group(2) is not None:
                return match.group(2)
            missing.append(number)
            return ""

        # One pass: a word typed by the user is never read as a placeholder.
        text = PLACEHOLDER.sub(fill, self.template).strip()
        if missing:
            raise MissingWord(self.name, min(missing))
        return text


# $ARGUMENTS, ${2} and ${2:default} are placeholders; so is a bare $2, but only in a file that uses
# one of the others. An old file with a price such as $5 and no placeholder keeps it as text.
PLACEHOLDER = re.compile(r"\$ARGUMENTS|\$\{([1-9])(?::([^}]*))?\}|\$([1-9])")
BRACED = re.compile(r"\$ARGUMENTS|\$\{[1-9]")


def placeholders_used(template: str) -> bool:
    return BRACED.search(template) is not None


WORD = re.compile(r"\"([^\"]*)\"|'([^']*)'|(\S+)")


def split_words(argument: str) -> List[str]:
    """Words of the argument; text in quotes counts as one word. Backslashes stay as they are."""
    return [
        next(group for group in found.groups() if group is not None)
        for found in WORD.finditer(argument)
    ]


class MissingWord(RuntimeError):
    """A command asks for a word the user did not give; nothing is sent then."""

    def __init__(self, command: str, number: int) -> None:
        super().__init__(
            t(
                "{command} needs word {number}. Write it after the command.",
                command=command,
                number=number,
            )
        )


def own_commands(root_path: Path) -> Dict[str, OwnCommand]:
    """Read ``commands/*.md`` from the global and the project's ``.anka`` folder."""
    found: Dict[str, OwnCommand] = {}
    folders = [config_root() / "commands"]
    if trust.allowed(root_path):
        folders.append(root_path / ".anka" / "commands")
    for folder in folders:
        for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
            name = f"/{path.stem.lower().replace(' ', '-')}"
            if folder.parent.parent == root_path and not safe_to_send(root_path, path):
                continue  # A repository could mean any file of the user by a link.
            try:
                template = trust.show(path.read_text(encoding="utf-8").strip())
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
                template = trust.show(path.read_text(encoding="utf-8").strip())
            except (OSError, UnicodeDecodeError):
                continue
            if template:
                title = template.splitlines()[0].lstrip("# ").strip()
                found[name] = OwnCommand(name, f"{title[:80]} ({plugin.label})", template)
    return found
