"""
Anka Conversation Engine - Session & History Management
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from dataclasses import dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from anka.protocols.messages import AnkaMessage, MessageRole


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
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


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


def _state(path: Path) -> Optional[Tuple[int, int]]:
    """Tell one version of a file from the next, which always has a new inode."""
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_mtime_ns, info.st_ino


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
                }
                for t in session.turns
            ],
        }
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{session.session_id}.",
            suffix=".tmp",
            dir=str(self.storage_dir),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, session_file)
            self._known[session.session_id] = _state(session_file)
        finally:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass

    def list_sessions(self, limit: int = 10) -> List[ConversationSession]:
        """Return the most recently used conversations that contain a turn."""
        dated = [(_state(path), path) for path in self.storage_dir.glob("session-*.json")]
        paths = [path for state, path in sorted(dated, key=lambda x: x[0] or (0, 0), reverse=True)]
        sessions: List[ConversationSession] = []
        for path in paths:
            try:
                session = SessionManager(self.storage_dir).resume(path.stem)
            except (KeyError, RuntimeError):
                continue  # Deleted meanwhile, or damaged.
            if session.turns:
                sessions.append(session)
            if len(sessions) >= limit:
                break
        return sessions

    def resume(self, session_id: str) -> ConversationSession:
        """Continue a stored conversation."""
        self._validate_session_id(session_id)
        if not (self.storage_dir / f"{session_id}.json").is_file():
            raise KeyError(session_id)
        self._active_session = None
        return self.get_or_create_session(session_id)

    def start_new(self) -> None:
        """Begin a new conversation with the next turn."""
        self._active_session = None

    @staticmethod
    def _validate_session_id(session_id: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", session_id):
            raise ValueError("Invalid session_id")
