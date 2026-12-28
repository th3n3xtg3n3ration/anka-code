# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""
Anka Conversation Engine - Session & History Management
"""

from __future__ import annotations

import atexit
import json
import os
import re
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field, fields, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from anka.execution.process import pid_alive
from anka.protocols.messages import AnkaMessage, MessageRole
from anka.screen.privacy import redact

# The only names a conversation file may have; they are printed and typed after /resume.
SESSION_ID = r"[A-Za-z0-9_.-]{1,128}"
# How much of a request or of the text around a match a list shows.
SHOWN_CHARS = 120
# A result that is cut or left out is kept in full, up to this many characters.
MAX_KEPT_CHARS = 2_000_000
# All kept results of all conversations together; the oldest go first when this is passed.
MAX_KEPT_TOTAL_BYTES = 500_000_000
KEPT_ID = re.compile(r"[0-9a-f]{8}")
# İ, ı, the Kelvin sign, and the dot above, as they are and as JSON escapes them.
FOLDED_TO_PLAIN = (
    "\u0130",
    "\u0131",
    "\u212a",
    "\u0307",
    "\\u0130",
    "\\u0131",
    "\\u212a",
    "\\u0307",
)


@dataclass
class ConversationTurn:
    """Represents a single input/output turn in a conversation."""

    turn_id: str
    user_prompt: str
    assistant_response: str
    model_name: str = ""
    intent_group: str = "CHAT"
    tokens_used: int = 0
    cost_usd: float = 0.0
    # The choices Anka made for the user in this turn; see anka/agent/choices.py.
    choices: List[Dict[str, Any]] = field(default_factory=list)
    # Other answers to the same request, kept in place by /retry; never sent to the model.
    variants: List[str] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# The colours a pinned conversation can carry; the file of a pin holds one of these words.
PIN_COLOURS = ("red", "green", "blue", "yellow", "magenta", "cyan")


# A request of the conversation that did not finish: its turn is kept as a placeholder until then.
UNFINISHED = "UNFINISHED"
# What a tool call left without a result says to the model: its effect is not known.
INTERRUPTED = "interrupted, not known whether it was done; look first"


def close_unfinished(session: "ConversationSession", note: str) -> None:
    """Close the request that did not finish in the stored messages, as the engine does.

    A call without a result gets one that says it is not known whether it ran; the note is added
    as the user's words, and the placeholder turn takes the note as its answer.
    """
    last = next(
        (item for item in reversed(session.messages) if item.get("role") == "assistant"), None
    )
    answered = {
        item.get("metadata", {}).get("tool_call_id")
        for item in session.messages
        if item.get("role") == "tool"
    }
    for call in (last or {}).get("metadata", {}).get("tool_calls", []):
        if call["id"] not in answered:
            session.messages.append(
                {
                    "role": "tool",
                    "content": INTERRUPTED,
                    "metadata": {
                        "tool_call_id": call["id"],
                        "name": call["name"],
                        "is_error": True,
                    },
                }
            )
    session.messages.append({"role": "user", "content": note, "metadata": {}})
    for turn in session.turns:
        if turn.intent_group == UNFINISHED:
            turn.intent_group, turn.assistant_response = "AGENT", note
    session.unfinished = {}


@dataclass
class ConversationSession:
    """Represents a complete multi-turn conversation session."""

    session_id: str = field(default_factory=lambda: f"session-{uuid.uuid4().hex[:8]}")
    model_name: str = "openrouter/free"
    turns: List[ConversationTurn] = field(default_factory=list)
    system_prompt: str = (
        "You are Anka, a coding assistant. "
        "Provide concise, precise, technical, professional advice matching the user's language."
    )
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    # The agent's full conversation, including tool calls and results.
    messages: List[Dict[str, Any]] = field(default_factory=list)
    workspace: str = ""
    # Given by the user; shown instead of the first request where conversations are listed.
    title: str = ""
    # The request that is being worked on, while it is: its text, its checkpoint and its start.
    # It is cleared when the turn ends, so a file that still holds it was not finished.
    unfinished: Dict[str, Any] = field(default_factory=dict)

    def add_turn(self, turn: ConversationTurn) -> None:
        self.turns.append(turn)
        self.total_tokens += turn.tokens_used
        self.total_cost_usd += turn.cost_usd

    def build_history_messages(self, max_turns: int = 10) -> List[AnkaMessage]:
        """Convert session turns into AnkaMessage list for LLM context."""
        messages: List[AnkaMessage] = []
        recent_turns = self.turns[-max_turns:]
        for turn in recent_turns:
            messages.append(AnkaMessage(role=MessageRole.USER, content=turn.user_prompt))
            if turn.assistant_response:
                messages.append(
                    AnkaMessage(role=MessageRole.ASSISTANT, content=turn.assistant_response)
                )
        return messages


@dataclass
class SessionSummary:
    """What a list of conversations shows about one of them."""

    session_id: str
    title: str
    first_request: str
    turns: int
    updated: float
    # Around the place where a search matched.
    snippet: str = ""
    # The project folder the conversation was made in, as the API and the console write it.
    workspace: str = ""


def _state(path: Path) -> Optional[Tuple[int, int]]:
    """Tell one version of a file from the next, which always has a new inode."""
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_mtime_ns, info.st_ino


def _write_json(path: Path, data: Any) -> None:
    _write_text(path, json.dumps(data, indent=2))


def _write_text(path: Path, text: str) -> None:
    """Write a whole file at once: a reader sees the old file or the new one, never half.

    The file is made by mkstemp, so it is only readable by its owner, as conversations are.
    """
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def _make_folder(path: Path) -> None:
    """Make one folder of a conversation, for its owner only where the system has modes."""
    path.mkdir(mode=0o700, exist_ok=True)


def _unmark(path: Path) -> None:
    """At exit: take away a mark that names this process."""
    try:
        if path.read_text(encoding="utf-8") == str(os.getpid()):
            path.unlink()
    except OSError:
        pass


class SessionManager:
    """Manages creation, persistence, and loading of conversation sessions."""

    def __init__(self, storage_dir: Optional[Path] = None) -> None:
        if storage_dir is not None:
            self.storage_dir = storage_dir
        else:
            configured_dir = os.environ.get("ANKA_CONFIG_DIR")
            config_root = (
                Path(configured_dir).expanduser() if configured_dir else Path.home() / ".anka"
            )
            self.storage_dir = config_root / "sessions"
        self._active_session: Optional[ConversationSession] = None
        self._mark: Optional[Path] = None  # See mark_open.
        # Which state of a file is known here, to notice that another window wrote it.
        self._known: Dict[str, Optional[Tuple[int, int]]] = {}

    def get_or_create_session(self, session_id: Optional[str] = None) -> ConversationSession:
        if self._active_session and (
            not session_id or self._active_session.session_id == session_id
        ):
            return self._active_session

        sid = session_id or f"session-{uuid.uuid4().hex[:8]}"
        self._validate_session_id(sid)
        session_file = self.storage_dir / f"{sid}.json"

        if session_file.exists():
            try:
                state = _state(session_file)
                with open(session_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                session = ConversationSession(
                    session_id=data.get("session_id", sid),
                    model_name=data.get("model_name", "openrouter/free"),
                    system_prompt=data.get("system_prompt", ""),
                    total_tokens=data.get("total_tokens", 0),
                    total_cost_usd=data.get("total_cost_usd", 0.0),
                    messages=data.get("messages", []),
                    workspace=data.get("workspace", ""),
                    title=str(data.get("title") or ""),
                    unfinished=(
                        data.get("unfinished") if isinstance(data.get("unfinished"), dict) else {}
                    ),
                )
                session.created_at = data.get("created_at", session.created_at)
                known = {item.name for item in fields(ConversationTurn)}
                for t in data.get("turns", []):
                    # A later version may have written more.
                    values = {name: value for name, value in t.items() if name in known}
                    session.turns.append(ConversationTurn(**values))
            except Exception as exc:
                # Never start over in its place: that would delete the conversation.
                raise RuntimeError(f"{session_file} cannot be read: {exc}") from exc
            self._known[sid] = state
            self._active_session = session
            return session

        session = ConversationSession(session_id=sid)
        self._active_session = session
        self.save_session(session)
        return session

    def save_session(self, session: ConversationSession) -> None:
        self._validate_session_id(session.session_id)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        session_file = self.storage_dir / f"{session.session_id}.json"
        known, state = self._known.get(session.session_id), _state(session_file)
        if known is not None and state is not None and state != known:
            # Another window continued the same conversation; both go on from here.
            session.session_id = f"session-{uuid.uuid4().hex[:8]}"
            session_file = self.storage_dir / f"{session.session_id}.json"
        data = {
            "session_id": session.session_id,
            "model_name": session.model_name,
            "system_prompt": session.system_prompt,
            "total_tokens": session.total_tokens,
            "total_cost_usd": session.total_cost_usd,
            "created_at": session.created_at,
            "workspace": session.workspace,
            "title": session.title,
            "unfinished": session.unfinished,
            "messages": session.messages,
            "turns": [
                {
                    "turn_id": t.turn_id,
                    "user_prompt": t.user_prompt,
                    "assistant_response": t.assistant_response,
                    "model_name": t.model_name,
                    "intent_group": t.intent_group,
                    "tokens_used": t.tokens_used,
                    "cost_usd": t.cost_usd,
                    "timestamp": t.timestamp,
                    "choices": t.choices,
                    "variants": t.variants,
                }
                for t in session.turns
            ],
        }
        _write_json(session_file, data)
        self._known[session.session_id] = _state(session_file)

    def session_folder(self, session_id: str) -> Path:
        """The folder beside a conversation's file: what belongs to it and goes with it."""
        self._validate_session_id(session_id)
        return self.storage_dir / session_id

    def save_compactions(self, session_id: str, data: List[Dict[str, Any]]) -> None:
        """Keep the conversation as it was before each summary, in the session's folder."""
        path = self.session_folder(session_id) / "compactions.json"
        if not data:
            path.unlink(missing_ok=True)
            return
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        _make_folder(path.parent)
        _write_json(path, data)

    def load_compactions(self, session_id: str) -> List[Dict[str, Any]]:
        path = self.session_folder(session_id) / "compactions.json"
        if not path.is_file():
            return []
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise RuntimeError(f"{path} cannot be read: {exc}") from exc

    def keep_result(self, text: str) -> str:
        """Keep a result that the conversation cuts or leaves out; return its id.

        Secrets are hidden as they are on the screen. The file lives in the session's folder.
        """
        session_folder = self.session_folder(self.get_or_create_session().session_id)
        _make_folder(session_folder)
        folder = session_folder / "results"
        _make_folder(folder)
        kept_id = uuid.uuid4().hex[:8]
        while (folder / f"{kept_id}.txt").exists():  # Short ids: a new one never takes an old one.
            kept_id = uuid.uuid4().hex[:8]
        path = folder / f"{kept_id}.txt"
        _write_text(path, redact(text[:MAX_KEPT_CHARS]))
        self._prune_kept(path)
        return kept_id

    def _prune_kept(self, newest: Path) -> None:
        """Delete the oldest kept results while all of them take more than the limit.

        A mark that points to a deleted result says so when it is read.
        """
        sizes = {}
        for path in self.storage_dir.glob("*/results/*.txt"):
            try:
                info = path.stat()
            except OSError:
                continue  # Deleted meanwhile.
            sizes[path] = (info.st_mtime, info.st_size)
        total = sum(size for _, size in sizes.values())
        for path in sorted((p for p in sizes if p != newest), key=lambda p: sizes[p][0]):
            if total <= MAX_KEPT_TOTAL_BYTES:
                break
            path.unlink(missing_ok=True)
            total -= sizes[path][1]

    def read_result(self, kept_id: str) -> Optional[str]:
        """What was kept under this id in the current conversation, or None."""
        if not KEPT_ID.fullmatch(kept_id):
            return None
        folder = self.session_folder(self.get_or_create_session().session_id) / "results"
        try:
            return (folder / f"{kept_id}.txt").read_text(encoding="utf-8")
        except OSError:
            return None

    def set_aside_compactions(self, session_id: str) -> None:
        """Move a damaged compactions file out of the way, under a name that is not taken."""
        path = self.session_folder(session_id) / "compactions.json"
        if path.is_file():
            os.replace(path, path.with_name(f"compactions-damaged-{uuid.uuid4().hex[:8]}.json"))

    def pinned_ids(self) -> List[str]:
        """Conversations the user kept at the top of the lists, in the order the user put them."""
        pinned = [path.stem for path in self.storage_dir.glob("session-*.pin") if path.is_file()]
        return sorted(pinned, key=lambda session_id: (self.pin_order(session_id), session_id))

    def pin_order(self, session_id: str) -> int:
        """The place of a pinned conversation among the pinned ones; 0 is the first."""
        self._validate_session_id(session_id)
        try:
            words = (self.storage_dir / f"{session_id}.pin").read_text(encoding="utf-8").split()
        except OSError:
            return 0
        return int(words[2]) if len(words) > 2 and words[2].isdigit() else 0

    def move_pin(self, session_id: str, step: int) -> bool:
        """Move a pinned conversation one place up (-1) or down (+1) among the pinned ones."""
        ids = self.pinned_ids()
        if session_id not in ids:
            return False
        place = ids.index(session_id)
        target = place + step
        if not 0 <= target < len(ids):
            return False
        ids[place], ids[target] = ids[target], ids[place]
        for number, other in enumerate(ids):
            colour = self.pin_colour(other)
            _write_text(self.storage_dir / f"{other}.pin", f"pinned {colour or '-'} {number}")
        return True

    def mark_seen(self, session_id: str, stamp: str) -> None:
        """Remember the time of the last turn the user has seen; see is_unread."""
        self._validate_session_id(session_id)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        _write_text(self.storage_dir / f"{session_id}.seen", stamp)

    def is_unread(self, session: "ConversationSession") -> bool:
        """True when a turn was added since the user last had the conversation open."""
        if not session.turns:
            return False
        try:
            seen = (self.storage_dir / f"{session.session_id}.seen").read_text(encoding="utf-8")
        except OSError:
            return False  # Never marked: an older conversation is not shown as new.
        return session.turns[-1].timestamp > seen.strip()

    def pin(self, session_id: str, on: bool = True, colour: str = "") -> None:
        """Keep a conversation first in the lists, and out of the old-conversation clean-up.

        The file also keeps the colour of the conversation's mark, one word from PIN_COLOURS.
        """
        self._validate_session_id(session_id)
        if colour and colour not in PIN_COLOURS:
            raise ValueError(f"unknown colour: {colour}")
        path = self.storage_dir / f"{session_id}.pin"
        if on:
            self.storage_dir.mkdir(parents=True, exist_ok=True)
            # A new pin goes last; an old one keeps its place.
            place = self.pin_order(session_id) if path.is_file() else len(self.pinned_ids())
            _write_text(path, f"pinned {colour or '-'} {place}")
        else:
            path.unlink(missing_ok=True)

    def pin_colour(self, session_id: str) -> str:
        """The colour a pinned conversation was marked with; empty when none or not pinned."""
        self._validate_session_id(session_id)
        try:
            words = (self.storage_dir / f"{session_id}.pin").read_text(encoding="utf-8").split()
        except OSError:
            return ""
        colour = words[1] if len(words) > 1 else ""
        return colour if colour in PIN_COLOURS else ""  # "-" is no colour.

    def remove(self, session_id: str) -> None:
        """Delete a conversation with everything kept beside it, and its lines in the why record.

        A link is removed as a link: what it points to, outside the data folder, stays.
        """
        self._validate_session_id(session_id)
        (self.storage_dir / f"{session_id}.json").unlink(missing_ok=True)
        (self.storage_dir / f"{session_id}.open").unlink(missing_ok=True)
        (self.storage_dir / f"{session_id}.pin").unlink(missing_ok=True)
        (self.storage_dir / f"{session_id}.seen").unlink(missing_ok=True)
        (self.storage_dir / f"{session_id}.notes.json").unlink(missing_ok=True)
        # The steps and pictures of its browser go with it.
        shutil.rmtree(self.storage_dir / f"{session_id}.browse", ignore_errors=True)
        folder = self.session_folder(session_id)
        if folder.is_symlink():
            folder.unlink()
        else:
            shutil.rmtree(folder, ignore_errors=True)
        self._known.pop(session_id, None)
        from anka.execution import why  # Imported here: the why record is not needed otherwise.

        why.forget_session(session_id)

    def mark_open(self, session_id: str) -> None:
        """Say that this process has the conversation open: another console or window does not delete it.

        The mark names the process. It goes when the process ends or takes up another conversation;
        one left by a process that was killed does not count (see open_elsewhere).
        """
        self._validate_session_id(session_id)
        path = self.storage_dir / f"{session_id}.open"
        if path == self._mark:
            return
        self.close_mark()
        try:
            _write_text(path, str(os.getpid()))
        except OSError:
            return  # A full disk must not stop the work for this.
        self._mark = path
        atexit.register(_unmark, path)

    def close_mark(self) -> None:
        """This process has no conversation open any more."""
        if self._mark is not None:
            _unmark(self._mark)
            self._mark = None

    def open_elsewhere(self, session_id: str) -> bool:
        """Whether another process that is still running has the conversation open.

        A mark that cannot be read, or whose process has ended, does not count.
        """
        self._validate_session_id(session_id)
        try:
            pid = int((self.storage_dir / f"{session_id}.open").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if pid == os.getpid():
            return False
        return pid_alive(pid)

    def info(self, session_id: str) -> Optional[SessionSummary]:
        """What a stored conversation is called and when it was used; None if it cannot be read."""
        self._validate_session_id(session_id)
        path = self.storage_dir / f"{session_id}.json"
        try:
            found = _summary(json.loads(path.read_text(encoding="utf-8")), path, "")
        except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
            return None
        return found[1] if found else None

    def list_sessions(self, limit: int = 10) -> List[ConversationSession]:
        """Return the most recently used conversations that contain a turn."""
        dated = [(_state(path), path) for path in self.storage_dir.glob("session-*.json")]
        paths = [path for state, path in sorted(dated, key=lambda x: x[0] or (0, 0), reverse=True)]
        sessions: List[ConversationSession] = []
        for path in paths:
            try:
                session = SessionManager(self.storage_dir).resume(path.stem)
            except (KeyError, RuntimeError, ValueError):
                continue  # Deleted meanwhile, damaged, or a name that is not allowed.
            if session.turns:
                sessions.append(session)
            if len(sessions) >= limit:
                break
        return sessions

    def summaries(
        self, workspace: str = "", search: str = "", limit: int = 50, strict: bool = False
    ) -> Tuple[List[SessionSummary], int]:
        """Return the conversations of a project, newest first, and how many files were unreadable.

        With ``strict``, those without a project do not count as this project's.

        A search looks at titles, requests, and answers, the same texts that an export
        writes. What tools returned is neither searched nor shown: it can hold anything.
        """
        needle = _fold(search)
        dated = [(_state(path), path) for path in self.storage_dir.glob("session-*.json")]
        found: List[SessionSummary] = []
        unreadable = 0
        for state, path in sorted(dated, key=lambda x: x[0] or (0, 0), reverse=True):
            if len(found) >= limit:
                break
            if state is None or not path.is_file():
                continue  # Deleted meanwhile, or no file at all.
            if not re.fullmatch(SESSION_ID, path.stem):
                continue  # /resume refuses such a name, so a list must not offer it.
            try:
                raw = path.read_text(encoding="utf-8")
                if needle and not _may_contain(raw, needle):
                    continue
                summary = _summary(json.loads(raw), path, needle)
            except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
                # Half written or damaged, also nested too deep to parse; the others are listed.
                unreadable += 1
                continue
            # Like /resume: one without a project, as the API writes it, belongs to all.
            allowed = {workspace} if strict else {"", workspace}
            if summary is None or (workspace and summary[0] not in allowed):
                continue
            found.append(summary[1])
        return found, unreadable

    def fork(self) -> ConversationSession:
        """Go on in a copy of the current conversation; the stored one stays as it is."""
        session = self.get_or_create_session()
        copy = replace(
            session,
            session_id=f"session-{uuid.uuid4().hex[:8]}",
            turns=list(session.turns),
            messages=list(session.messages),
        )
        # The copy goes on with the results that its marks point to.
        source = self.session_folder(session.session_id)
        if source.is_dir():
            shutil.copytree(source, self.session_folder(copy.session_id))
        self._active_session = copy
        self.save_session(copy)
        return copy

    def start_copy(
        self,
        source: ConversationSession,
        turns: List[ConversationTurn],
        messages: List[Dict[str, Any]],
        workspace: str,
        session_id: str = "",
    ) -> ConversationSession:
        """A new stored conversation that holds the given turns and messages; the source stays as it is.

        The active conversation of this manager does not change: a copy is resumed by its name.
        """
        copy = replace(
            source,
            session_id=session_id or f"session-{uuid.uuid4().hex[:8]}",
            turns=list(turns),
            messages=list(messages),
            total_tokens=sum(turn.tokens_used for turn in turns),
            total_cost_usd=sum(turn.cost_usd for turn in turns),
            workspace=workspace,
        )
        source_folder = self.session_folder(source.session_id)
        if source_folder.is_dir():  # The kept results its marks point to go on too.
            shutil.copytree(source_folder, self.session_folder(copy.session_id))
        self.save_session(copy)
        return copy

    def resume(self, session_id: str) -> ConversationSession:
        """Continue a stored conversation."""
        self._validate_session_id(session_id)
        if not (self.storage_dir / f"{session_id}.json").is_file():
            raise KeyError(session_id)
        self._active_session = None
        return self.get_or_create_session(session_id)

    def active_session(self) -> Optional[ConversationSession]:
        """The conversation that is open now, or None; nothing is created or read."""
        return self._active_session

    def start_new(self) -> None:
        """Begin a new conversation with the next turn."""
        self._active_session = None

    @staticmethod
    def _validate_session_id(session_id: str) -> None:
        if not re.fullmatch(SESSION_ID, session_id):
            raise ValueError("Invalid session_id")


def _fold(text: str) -> str:
    """Make texts comparable whatever their case, also with the Turkish İ and ı."""
    return text.lower().replace("\u0307", "").replace("\u0131", "i")


def _may_contain(raw: str, needle: str) -> bool:
    """Tell without parsing that a stored conversation cannot match; never wrongly.

    Plain letters and digits are stored as they are, everything else may be escaped.
    A few characters become plain letters, or vanish, when folded: files that hold
    one of them are always read.
    """
    runs = re.findall(r"[a-z0-9]+", needle)
    if not runs:
        return True
    lowered = raw.lower()
    return max(runs, key=len) in lowered or any(mark in lowered for mark in FOLDED_TO_PLAIN)


def _summary(data: Any, path: Path, needle: str) -> Optional[Tuple[str, SessionSummary]]:
    """Return the project and the summary of a stored conversation that has a turn and matches."""
    turns = [turn for turn in data["turns"] if isinstance(turn["user_prompt"], str)]
    if not turns:
        return None
    title = data.get("title", "")
    title = title if isinstance(title, str) else ""
    snippet = ""
    if needle:
        texts = [title]
        for turn in turns:
            answer = turn.get("assistant_response", "")
            texts += [turn["user_prompt"], answer if isinstance(answer, str) else ""]
        snippet = next(filter(None, (_around(text, needle) for text in texts)), "")
        if not snippet:
            return None
    summary = SessionSummary(
        session_id=path.stem,
        title=title,
        first_request=" ".join(turns[0]["user_prompt"].split())[:SHOWN_CHARS],
        turns=len(turns),
        updated=path.stat().st_mtime,
        snippet=snippet,
    )
    workspace = data.get("workspace", "")
    workspace = workspace if isinstance(workspace, str) else ""
    summary.workspace = workspace
    return workspace, summary


def _around(text: str, needle: str) -> str:
    """Return one line of the text around the first match, or nothing."""
    folded = _fold(text)
    position = folded.find(needle)
    if position < 0:
        return ""
    if len(folded) != len(text):  # Positions differ then; show it as it was compared.
        text = folded
    start = max(0, position - SHOWN_CHARS // 3)
    part = text[start : position + len(needle) + SHOWN_CHARS // 2]
    return " ".join(part.split())[:SHOWN_CHARS]
