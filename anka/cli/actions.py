# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Requests in the user's own words: the console runs the command they mean.

The model asks for one of these with ``use_console``; the console carries it out
after the reply has ended, as if the user had typed the command.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

from anka.cli.loop import parse_interval

# Runs at once when the reply has ended.
SHOW = "show"
# Only asks the model, whose steps ask for approval as always.
WORK = "work"
# Asks the user first, with the whole command shown.
ASK = "ask"

MAX_ARGUMENT = 300


@dataclass(frozen=True)
class Action:
    command: str  # The slash command it stands for.
    prefix: str  # Words the command needs before the argument, such as "add ".
    kind: str
    when: str  # What the model reads to choose it; empty when the name says it all.
    takes: bool = False  # Whether the model's argument is passed on at all.
    # Another action covers it with an argument, so only the short question to small models
    # names it: the tool goes along with every request, and each name in it costs.
    small_only: bool = False


# Commands that ask once by themselves, with the details one tap away: the console does not ask first.
# These ask once themselves, with the whole effect in their own question; the outer question is
# left out for a plain sentence (anka/cli/shell.py). Each one must ask at least once on that path.
ASKS_OWN = (
    "pr_reviews",  # /when reviews asks once, with the daily limit, before it starts.
    "github_labels",  # Its own question, Yes or No, with the file's name in it.
    "queue_commit",  # Its own one question, No first; the sentence does not ask it again.
    "link_setup",
    "desk_entry",
    "share",
    "knowledge_use",
    "knowledge_stop",
    "sync",
    "stages",
    "rewind",
    "remember",
    "delete_chat",
    "resume_from",
    "feedback",
    "keep",
    "kiro_import",
    "fork",
    "goal",
    "spec_from",
    "setting",
    "watch",
    "watch_do",
    "undo",
    "undo_number",
    "model",
    "model_auto",
    "mode_ask",
    "mode_plan",
    "mode_auto",
)

ACTIONS: Dict[str, Action] = {
    "status": Action("/status", "", SHOW, "model, safety"),
    "usage": Action("/usage", "", SHOW, "tokens and cost"),
    "desktop": Action("/desktop", "", SHOW, ""),
    "phone": Action(
        "/phone", "", SHOW, "the phone page: look at the work, answer and write from a phone"
    ),
    "phone_stop": Action("/phone", "stop", SHOW, "stop the phone page"),
    # A model that chooses it is asked about; the person's own sentence is the yes.
    "stop_all": Action("/stop-all", "", ASK, "", small_only=True),
    "point": Action("/point", "", ASK, "page element: selector, again", True),
    "point_again": Action("/point", "again", SHOW, "", small_only=True),
    "context": Action("/context", "", SHOW, ""),
    "diff": Action("/diff", "", SHOW, "uncommitted changes"),
    "map": Action("/map", "", SHOW, "project map; or: saved", True),
    "scan": Action(
        "/scan",
        "",
        WORK,
        "scan the whole project for security problems; no-model: rules only",
        True,
    ),
    "merge_pr": Action("/merge", "", WORK, "merge a pull request: number, method", True),
    "review_guide": Action(
        "/guide", "", SHOW, "changed files in reading order; mark FILE: seen", True
    ),
    "programs": Action("/programs", "", SHOW, "still running"),
    "queue_list": Action("/queue", "", SHOW, ""),
    "memory_list": Action("/memory", "", SHOW, "project notes"),
    "all": Action("/all", "", SHOW, "all projects"),
    "memory_check": Action("/memory", "check", SHOW, "old notes"),
    "skills": Action("/skills", "", SHOW, ""),
    "agents": Action("/agents", "", SHOW, "sub-agents", True),
    "config": Action("/config", "", SHOW, ""),
    "help": Action("/help", "", SHOW, "commands"),
    "test": Action("/test", "", SHOW, "run tests"),
    "page": Action("/page", "", SHOW, "the page of this conversation, opened in the browser"),
    "copy": Action("/copy", "", SHOW, "answer; or: code", True),
    "copy_table": Action(
        "/copy", "table ", SHOW, "a table of the last answer; add csv or md", True
    ),
    "copy_code": Action("/copy", "code", SHOW, "", small_only=True),
    "activity": Action("/activity", "", SHOW, "what you do now"),
    "plan": Action("/plan", "", WORK, "think, change nothing: request", True),
    "review": Action("/review", "", WORK, "find bugs: branch, focus", True),
    "commit": Action("/commit", "", WORK, "commit changes: hint", True),
    "pr": Action("/pr", "", WORK, "open pull request: hint", True),
    # Asks by itself, whoever starts it; so does the look at the packages.
    "follow": Action("/pr", "follow ", SHOW, "repair PR until merged: number, stop", True),
    "packages": Action("/packages", "", SHOW, "unsafe packages"),
    # These three ask by themselves as well.
    "always": Action(
        "/always",
        "add ",
        SHOW,
        "at 09:00 mon-fri x; every 2h x",
        True,
    ),
    "always_list": Action("/always", "", SHOW, "", small_only=True),
    "mcp_add": Action("/mcp", "add ", SHOW, "command or address", True),
    "skill_new": Action("/skill", "new ", WORK, "about", True),
    "pin": Action("/pin", "", SHOW, ""),
    "ci": Action("/ci", "", WORK, "fix failed checks"),
    "github_labels": Action(
        "/labels", "", ASK, "write the GitHub workflow that starts work by a label"
    ),
    "comments": Action("/comments", "", WORK, "review comments: number", True),
    "init": Action("/init", "", WORK, "write AGENTS.md"),
    "retry": Action("/retry", "", WORK, "resend last request"),
    "choice": Action("/choices", "", WORK, "change choice: number", True),
    "webcall": Action("/webcall", "", SHOW, "how a web service starts work in this project"),
    "keepalive": Action(
        "/keepalive", "", SHOW, "keep the console running when the terminal closes"
    ),
    "away": Action(
        "/away",
        "",
        SHOW,
        "news: 3h, yesterday",
        True,
    ),
    "spec": Action("/spec", "", WORK, "spec: new, run, update", True),
    "spec_check": Action(
        "/spec",
        "check ",
        ASK,
        "test a spec: name",
        True,
    ),
    "compact": Action("/compact", "", WORK, "summarize", True),
    "unsummarize": Action("/unsummarize", "", ASK, ""),
    "rename": Action("/rename", "", WORK, "title", True),
    "language": Action("/language", "", WORK, "console language: code", True),
    "style": Action("/style", "", WORK, "answers: short, explain, teach, off", True),
    "shortcuts": Action("/keys", "", SHOW, ""),
    "fullscreen": Action("/full", "", SHOW, "the chat on the whole screen; back with Esc"),
    "statusline": Action("/statusline", "", SHOW, ""),
    "theme": Action("/theme", "", WORK, "colors or look: name", True),
    "effort": Action("/effort", "", WORK, "effort: low, medium, high, off", True),
    "export": Action("/export", "", WORK, "save as Markdown"),
    "share": Action("/share", "", ASK, "put this conversation on a private link"),
    "knowledge_use": Action(
        "/knowledge", "use ", ASK, "search a paid knowledge base of one of your tool servers", True
    ),
    "knowledge_stop": Action("/knowledge", "stop", ASK, "stop using the knowledge base"),
    "sync": Action(
        "/sync",
        "",
        ASK,
        "copy notes and skills to the sync folder, after the plan is shown",
        True,
    ),
    "stages": Action(
        "/stages",
        "",
        ASK,
        "do the work in stages: each stage its own conversation; the words given are planned, else STAGES.md",
        True,
    ),
    "share_off": Action("/share", "off", ASK, "take the shared link of this conversation down"),
    "together": Action("/together", "", SHOW, "copies: names", True),
    "race": Action("/race", "", SHOW, "models: a,b task", True),
    "undo": Action("/undo", "", ASK, "take back changes"),
    "undo_number": Action("/undo", "", ASK, "one earlier request: number", True),
    "redo": Action("/redo", "", ASK, "undo the undo"),
    "rewind": Action("/rewind", "", ASK, "earlier request"),
    "why": Action("/why", "", SHOW, "who wrote lines: file:12-20", True),
    "side": Action("/side", "", ASK, "ask aside: question, back, drop", True),
    "side_back": Action("/side", "back", ASK, "", small_only=True),
    "side_drop": Action("/side", "drop", ASK, "", small_only=True),
    "new": Action("/new", "", ASK, "new conversation"),
    "private": Action("/new", "private", ASK, "not kept"),
    "delete_chat": Action("/resume", "delete ", ASK, "words", True),
    "resume": Action("/resume", "", ASK, "earlier chat", True),
    "resume_from": Action("/resume", "from ", ASK, "claude or codex", True),
    "fork": Action("/fork", "", ASK, "copy before request: number, text", True),
    "ways": Action("/ways", "", SHOW, ""),
    "keep": Action("/keep", "", ASK, "keep copy"),
    "keep_first": Action("/keep", "first", ASK, ""),
    "loop": Action("/loop", "", ASK, "repeat on timer: 5m request", True),
    "loop_stop": Action("/loop", "stop", ASK, ""),
    "watch": Action("/when", "", ASK, "on news: checks, pr 12, file x -> request", True),
    "watch_do": Action("/when", "", ASK, "", True, small_only=True),
    "watch_stop": Action("/when", "stop", ASK, "", small_only=True),
    "goal": Action("/goal", "", ASK, "work until a command passes: cmd -- task, or an aim", True),
    "recipe": Action("/recipe", "", ASK, "", True),
    "recipe_new": Action("/recipe", "new ", ASK, "", True, small_only=True),
    "recipe_go_on": Action("/recipe", "continue", ASK, "", small_only=True),
    "site_learn": Action(
        "/site",
        "",
        ASK,
        "learn a web page task from the steps you say: learn this as NAME: open X, search for Y, click Z",
        True,
    ),
    # Signing in to a site (anka/cli/sign_in_console.py); the user signs in himself in a window.
    "sign_in": Action("/signin", "", ASK, "", True, small_only=True),
    "sign_in_done": Action("/signin", "", WORK, "", True, small_only=True),
    "sign_in_forget": Action("/signin", "", ASK, "", True, small_only=True),
    "sign_in_list": Action("/signin", "", SHOW, "", True, small_only=True),
    "sign_in_use": Action("/signin", "", WORK, "", True, small_only=True),
    # Model providers (anka/gateway/openrouter_sign_in.py, cloud_sign_in.py): no key is typed here.
    "sign_in_openrouter": Action("/login", "openrouter", SHOW, "", small_only=True),
    "cloud_help_vertex": Action("/login", "vertex", SHOW, "", small_only=True),
    "cloud_help_bedrock": Action("/login", "bedrock", SHOW, "", small_only=True),
    # The iPhone simulator (anka/agent/ios_sim.py); the words are the yes to the build.
    "sim_run": Action("/simulator", "run", WORK, "", small_only=True),
    "sim_picture": Action("/simulator", "picture", SHOW, "", small_only=True),
    # The desktop (anka/agent/desk.py): the program is named, and each act asks in the console.
    "desk_use": Action("/desk", "use ", WORK, "", True, small_only=True),
    "desk_stop": Action("/desk", "stop", SHOW, "", small_only=True),
    # Outside programs (anka/api/pairing.py): the console asks once; the words are the request.
    "pair_new": Action("/pair", "", WORK, "", True, small_only=True),
    "pair_list": Action("/pair", "list", SHOW, "", small_only=True),
    "pair_remove": Action("/pair", "remove ", WORK, "", True, small_only=True),
    "pair_stop": Action("/pair", "stop", SHOW, "", small_only=True),
    "link_setup": Action("/link", "install", ASK, "", small_only=True),
    "desk_entry": Action("/desktop", "install", ASK, "", small_only=True),
    "site_do": Action(
        "/site", "", ASK, "run a learned web page task for a word: do NAME for WORD", True
    ),
    "parts": Action("/parts", "", ASK, "do goal in parallel parts: goal", True),
    "hooks": Action("/hooks", "", ASK, "list; off done; new what", True),
    "hook_new": Action("/hooks", "new ", ASK, "", True, small_only=True),
    "backup": Action("/backup", "", ASK, "Anka's settings, chats"),
    "log": Action("/log", "", SHOW, "Anka's errors"),
    "outdated": Action(
        "/config", "outdated", SHOW, "saved settings with an old default", small_only=True
    ),
    "models": Action("/models", "", SHOW, "models you can choose", small_only=True),
    "kiro_import": Action(
        "/import", "kiro", ASK, "take over Kiro settings and agents", small_only=True
    ),
    "feedback": Action(
        "/feedback", "", ASK, "send feedback to the maker: words", True, small_only=True
    ),
    "changes": Action(
        "/changes", "", SHOW, "what changed in a release: version", True, small_only=True
    ),
    "bug_report": Action("/bugreport", "", SHOW, "report for a bug", small_only=True),
    "record": Action("/record", "", SHOW, "what was allowed or refused here"),
    "audit": Action("/audit", "", SHOW, "the audit log: whether it is whole"),
    "company": Action("/company", "", SHOW, "the company and computer rules in use"),
    "helper": Action("/helper", "", ASK, "name, task", True),
    "helper_new": Action("/helper", "new ", ASK, "", True, small_only=True),
    "helper_all": Action("/helper", "all ", ASK, "", True, small_only=True),
    "helper_show": Action("/helper", "", SHOW, "", True, small_only=True),
    "crew": Action(
        "/crew", "", ASK, "helpers work on one aim as a crew: what", True, small_only=True
    ),
    "crew_show": Action("/crew", "show", SHOW, "", small_only=True),
    "always_look": Action("/always", "look ", SHOW, "", True, small_only=True),
    "always_proposals": Action("/always", "proposals", SHOW, "", small_only=True),
    "always_start": Action("/always", "start ", SHOW, "", True, small_only=True),
    "queue_after": Action("/queue", "after ", ASK, "task id and the task", True),
    "queue_skip": Action("/queue", "skip ", ASK, "repeated task and dates", True),
    "queue_commit": Action("/queue", "commit ", ASK, "task id of a finished task", True),
    "find": Action("/find", "", SHOW, "words in this chat", True),
    "setting": Action("/config", "", ASK, "change: key value", True),
    # Asks by itself, whoever starts it.
    "logout": Action("/logout", "", SHOW, "forget key: provider", True),
    "work": Action("/work", "", ASK, "run queued tasks: how many", True),
    "queue_add": Action("/queue", "add ", ASK, "task", True),
    "queue_cancel": Action("/queue", "cancel ", ASK, "number", True),
    "queue_pause": Action("/queue", "pause ", ASK, "number", True),
    "ask_me": Action(
        "/ask-me", "", ASK, "ask one question at a time until the task is clear", True
    ),
    "spec_from": Action("/spec", "from ", ASK, "a whole spec from one sentence", True),
    "site": Action("/website", "", ASK, "a small website from a description", True),
    "website_change": Action(
        "/website", "change ", ASK, "change the written site by words, shown as a diff", True
    ),
    "website_publish": Action(
        "/website", "publish ", ASK, "publish the written site: owner/repo", True
    ),
    "image": Action("/image", "", ASK, "a picture from words, after a yes", True),
    "spec_draft": Action(
        "/spec", "draft ", ASK, "a goal, what is in and out, and checks from one idea", True
    ),
    "queue_resume": Action("/queue", "resume ", ASK, "number", True),
    "remember": Action("/remember", "", ASK, "note", True),
    "model": Action("/model", "", ASK, "model: id or free", True),
    "mode_ask": Action("/mode", "ask", ASK, "ask before edits"),
    "mode_plan": Action("/mode", "plan", ASK, ""),
    "mode_auto": Action("/mode", "auto", ASK, "auto edits"),
    # Plain sentences only (anka/cli/plain_words.py): none of these is named to the model.
    "sources_add": Action("/sources", "add ", SHOW, "", True, small_only=True),
    "sources_find": Action("/sources", "find ", SHOW, "", True, small_only=True),
    "sources_list": Action("/sources", "", SHOW, "", small_only=True),
    "memory_about": Action("/memory", "about", SHOW, "", small_only=True),
    # Voice (anka/voice): plain words start, stop and switch the recording and the reading.
    "voice_start": Action("/voice", "start", SHOW, "", small_only=True),
    "voice_stop": Action("/voice", "stop", SHOW, "", small_only=True),
    "voice_speak": Action("/voice", "speak ", SHOW, "", True, small_only=True),
    "voice_hush": Action("/voice", "hush", SHOW, "", small_only=True),
    # The plugin ones ask before they change anything; their handlers ask, so these are not ASK.
    # Starts the watch of new pull requests; the command asks before it starts.
    "pr_reviews": Action("/when", "reviews", SHOW, "", small_only=True),
    "plugins_list": Action("/plugins", "", SHOW, "", small_only=True),
    "plugins_browse": Action("/plugins", "browse", SHOW, "", small_only=True),
    "plugins_allow": Action("/plugins", "allow ", SHOW, "", True, small_only=True),
    "plugins_catalog": Action("/plugins", "catalog ", SHOW, "", True, small_only=True),
    "mcp_list": Action("/mcp", "list", SHOW, "", small_only=True),
    "views_list": Action("/views", "", SHOW, "", small_only=True),
    "views_open": Action("/views", "open ", SHOW, "", True, small_only=True),
    "views_panel": Action("/views", "panel ", SHOW, "", True, small_only=True),
    "views_run": Action("/views", "run ", SHOW, "", True, small_only=True),
    "place_list": Action("/place", "", SHOW, "", small_only=True),
    # Both ask by themselves, whoever starts them: the run shows its files before the one yes.
    "place_run": Action("/place", "run ", SHOW, "", True, small_only=True),
    "place_status": Action("/place", "status ", SHOW, "", True, small_only=True),
    "place_stop": Action("/place", "stop ", SHOW, "", True, small_only=True),
    # Jobs in the user's own cloud (Lagari); the console asks before each start and each stop.
    "cloud_run": Action("/place", "cloud run ", SHOW, "", True, small_only=True),
    "cloud_jobs": Action("/place", "cloud jobs", SHOW, "", small_only=True),
    "cloud_stop": Action("/place", "cloud stop ", SHOW, "", True, small_only=True),
    "cloud_show": Action("/place", "cloud show ", SHOW, "", True, small_only=True),
    "cloud_ask": Action("/place", "cloud ask", SHOW, "", small_only=True),
    "cloud_here": Action("/place", "cloud here ", SHOW, "", True, small_only=True),
    "place_log": Action("/place", "log ", SHOW, "", True, small_only=True),
    "place_remove_job": Action("/place", "remove-job ", SHOW, "", True, small_only=True),
    # The publish and remove commands ask for their own yes, whoever starts them.
    "publish_run": Action("/publish", "", SHOW, "", True, small_only=True),
    "publish_list": Action("/publish", "list", SHOW, "", small_only=True),
    "publish_down": Action("/publish", "down ", SHOW, "", True, small_only=True),
    # Asks which note when the words do not name one; it removes only what the user chose.
    "memory_forget": Action("/forget", "", SHOW, "", True, small_only=True),
    "remember_all": Action("/memory", "personal ", ASK, "", True, small_only=True),
    "rule": Action("/rule", "", SHOW, "", True, small_only=True),
    "skill_add": Action("/skill", "add ", SHOW, "", True, small_only=True),
    "overview": Action("/overview", "", SHOW, "", small_only=True),
    # /effort fast asks the price itself, each time; /model auto asks first; the stronger model is shown.
    "faster_answers": Action("/effort", "", SHOW, "", small_only=True),
    "model_auto": Action("/model", "", ASK, "", small_only=True),
    "stronger_show": Action("/config", "", SHOW, "", small_only=True),
    "guidance_add": Action("/guidance", "add ", SHOW, "", True, small_only=True),
    # Chat plain sentences (anka/cli/plain_words.py), the same commands as the slash forms.
    "summarize_from": Action("/compact", "from", SHOW, "", small_only=True),
    "summarize_about": Action("/compact", "from ", SHOW, "", True, small_only=True),
    "save_chat": Action("/save", "", ASK, "", small_only=True),
    "open_chat": Action("/open", "", SHOW, "", True, small_only=True),
    "copy_picture": Action("/copy", "picture", SHOW, "", small_only=True),
    "tidy_request": Action("/tidy", "", SHOW, "", small_only=True),
    "diff_tool": Action("/diff", "tool", SHOW, "", small_only=True),
    "chat_send": Action("/chat", "send ", SHOW, "", True, small_only=True),
    "chat_setup": Action("/chat", "setup ", SHOW, "", True, small_only=True),
    "chat_pending": Action("/chat", "pending", SHOW, "", small_only=True),
    # The console's chat screen and its sentences (plain_words.py): connect, listen, news, quiet, waiting.
    "chat_status": Action("/chat", "", SHOW, "", small_only=True),
    "chat_listen": Action("/chat", "listen", SHOW, "", small_only=True),
    "chat_stop": Action("/chat", "stop", SHOW, "", small_only=True),
    "chat_news": Action("/chat", "news ", SHOW, "", True, small_only=True),
    "chat_news_me": Action("/chat", "news me", SHOW, "", small_only=True),
    "chat_quiet": Action("/chat", "quiet ", SHOW, "", True, small_only=True),
    "chat_quiet_off": Action("/chat", "quiet off", SHOW, "", small_only=True),
    "chat_waiting": Action("/chat", "waiting", SHOW, "", small_only=True),
    "chat_drop": Action("/chat", "drop", SHOW, "", small_only=True),
    "build": Action("/build", "", SHOW, "", small_only=True),
    # The team's shared setup (anka/company/shared.py): named, accepted and shown with a sentence.
    "team_use": Action("/team", "use ", ASK, "", True, small_only=True),
    "team_accept": Action("/team", "accept ", ASK, "", True, small_only=True),
    "team_show": Action("/team", "status", SHOW, "", small_only=True),
    # Saying yes to a change in an approval folder, with the user's own key (anka/company/approvals.py).
    "approve": Action("/approve", "", ASK, "", True, small_only=True),
    "sessions_list": Action("/live", "", SHOW, "", small_only=True),
    # Talk between open conversations: the user's own words are the yes (anka/cli/plain_words.py).
    "session_ask": Action("/ask", "", SHOW, "", True, small_only=True),
    "session_give": Action("/give", "", SHOW, "", True, small_only=True),
    # Background sessions of this conversation: the user's own words are the yes (plain_words.py).
    "session_start": Action("/start", "", SHOW, "", True, small_only=True),
    "session_stop": Action("/stop", "", SHOW, "", True, small_only=True),
    "session_rename": Action("/rename-session", "", SHOW, "", True, small_only=True),
    # One question to all open conversations (talk_tools.broadcast): the yes is asked by the command.
    "session_all": Action("/broadcast", "", SHOW, "", True, small_only=True),
    # This conversation carried on in Telegram: the yes is asked by the command itself.
    "chat_handover": Action("/handover", "", SHOW, "", True, small_only=True),
    "chat_handover_stop": Action("/handover", "stop", SHOW, "", small_only=True),
    # The model may offer a note to another conversation; the user sees the text and says yes.
    # The site check (anka/agent/site_check.py): plain sentences only, as they are told in plain_words.
    "site_check": Action("/check-site", "", SHOW, "", small_only=True),
    "site_start": Action("/check-site", "start", SHOW, "", small_only=True),
    "site_forms": Action("/check-site", "forms", SHOW, "", small_only=True),
    # The page use_page keeps open (anka/agent/page_session.py): the sentence closes it.
    "page_close": Action("/close-page", "", SHOW, "", small_only=True),
    "chat_note": Action(
        "/note",
        "",
        ASK,
        "leave a note for another conversation of this project: number, then text",
        True,
    ),
}

# What a question says in plain words when a sentence starts the action; the command is its hint.
PLAIN_QUESTIONS = {
    "new": "Start a new conversation?",
    "undo": "Take back the last change?",
    "status": "Show how things stand?",
    "diff": "Show what changed?",
    "away": "Show what I missed?",
}


def plain_question(name: str) -> str:
    """The question in plain words for an action, or '' when the command itself is asked for."""
    return PLAIN_QUESTIONS.get(name, "")


# Asked for nothing when this is the first tool call of a request the user typed.
FREE_FIRST = frozenset({"undo", "new", "mode_plan", "mode_ask", "loop_stop"})

# The tool names these, in the order above, and every other action through OTHER: the tool's text
# must not grow with the actions. Named: all of FREE_FIRST, and the ones a person most often
# starts in the middle of a conversation (the examples of the console's note, and the everyday
# checks, commits and questions about running work). Any action is still accepted by its name.
SHORT = (
    "status",
    "usage",
    "diff",
    "scan",
    "merge_pr",
    "review_guide",
    "programs",
    "queue_list",
    "test",
    "plan",
    "review",
    "commit",
    "pr",
    "follow",
    "always",
    "ci",
    "comments",
    "retry",
    "away",
    "compact",
    "undo",
    "redo",
    "why",
    "new",
    "loop",
    "loop_stop",
    "goal",
    "watch",
    "mode_ask",
    "mode_plan",
)
# The name the tool takes for an action it does not name: the argument then says what is wanted.
OTHER = "other"


def problem(name: str, argument: str) -> str:
    """Why the model's call cannot run, or nothing."""
    if name not in ACTIONS:
        return f"unknown action {name!r}; choose one of the listed actions"
    if "\n" in argument or "\r" in argument:
        return "the argument must be one line"
    if name == "goal":  # Words without " -- " are an aim; a separator needs its command first.
        padded = f" {argument.strip()} "
        if not argument.strip() or (" -- " in padded and not padded.partition(" -- ")[0].strip()):
            return "goal needs what must be true, such as the tests pass, or: pytest -q -- fix them"
    if name == "loop":
        interval, _, request = argument.partition(" ")
        try:
            parse_interval(interval)
        except ValueError as exc:
            return f"loop needs the interval, then the request, such as 5m run the tests: {exc}"
        if not request.strip():
            return "loop needs the request after the interval, such as 5m run the tests"
    if name in ("watch", "watch_do") and argument != "stop":
        kind = argument.split()[0] if argument else ""
        if kind not in ("checks", "pr", "file", "command"):
            return "watch takes checks, pr 12, file <path> or command <command>, then -> request"
    if name == "choice" and not argument.isdigit():
        return "choice takes the number of a choice, such as 1"
    if name in ("find", "logout", "helper_new", "always", "mcp_add") and not argument:
        return f"{name} needs its words"
    if name == "setting" and len(argument.split()) < 2:
        return "setting needs the key and its new value, such as budget.max_usd_per_task 2"
    if name == "map" and argument not in ("", "saved"):
        return "map takes nothing, or saved"
    if name == "copy" and argument not in ("", "code") and not argument.isdigit():
        return "copy takes nothing, code, or how many answers back"
    if name == "point" and argument != "again" and len(argument.split()) < 2:
        return "point needs the page and a CSS selector, such as index.html button.save"
    if name == "follow" and argument not in ("", "stop") and not argument.isdigit():
        return "follow takes the number of a pull request, or stop"
    if name == "undo_number" and not argument.isdigit():
        return "undo_number takes the number of a request, 1 for the latest"
    if name == "resume_from" and argument not in ("claude", "codex"):
        return "resume_from takes claude or codex"
    if name == "comments" and argument and not argument.lstrip("#").isdigit():
        return "comments takes only the number of a pull request"  # Never those of strangers.
    if len(argument) > MAX_ARGUMENT:
        return f"the argument is longer than {MAX_ARGUMENT} characters; make it shorter"
    return ""


def passed_on(name: str, argument: str) -> str:
    """The text the command gets, as the user would have typed it after the name."""
    action = ACTIONS[name]
    return f"{action.prefix}{argument if action.takes else ''}".strip()


def describe(name: str, argument: str) -> str:
    """The command as the user sees it, such as "/goal pytest -q"."""
    return " ".join(part for part in (ACTIONS[name].command, passed_on(name, argument)) if part)


def kind_of(name: str) -> Tuple[str, bool]:
    """The class of an action, and whether it may run without a question at once."""
    return ACTIONS[name].kind, name in FREE_FIRST


def offered() -> Dict[str, Action]:
    """The actions the tool names; see SHORT."""
    return {name: ACTIONS[name] for name in SHORT}


def description() -> str:
    """What the model reads: each named action and when to use it, then how to reach the others."""
    # A name that says it all is not repeated here: the list of allowed values has it.
    hints = "; ".join(f"{name}: {ACTIONS[name].when}" for name in SHORT if ACTIONS[name].when)
    return (
        f"{hints}. {OTHER}: any other console action; its argument says in plain words what "
        "the user wants, as they said it"
    )
