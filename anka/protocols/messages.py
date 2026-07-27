"""
Anka Protocol - Unified Message Definitions
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


class MessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    AGENT = "agent"
    TOOL = "tool"
    ORCHESTRATOR = "orchestrator"


class MessageType(str, Enum):
    TASK_REQUEST = "task_request"
    TASK_RESPONSE = "task_response"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    AUCTION_BID = "auction_bid"
    AUCTION_AWARD = "auction_award"
    HEARTBEAT = "heartbeat"
    ERROR = "error"
    STATE_SYNC = "state_sync"


@dataclass
class AnkaMessage:
    """Unified message object for inter-agent and system communication."""

    message_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    sender_pid: int = 0
    receiver_pid: Optional[int] = None
    role: MessageRole = MessageRole.AGENT
    msg_type: MessageType = MessageType.TASK_REQUEST
    content: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    tokens_used: int = 0
    cost_usd: float = 0.0
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "message_id": self.message_id,
            "sender_pid": self.sender_pid,
            "receiver_pid": self.receiver_pid,
            "role": self.role.value if isinstance(self.role, MessageRole) else self.role,
            "msg_type": self.msg_type.value if isinstance(self.msg_type, MessageType) else self.msg_type,
            "content": self.content,
            "metadata": self.metadata,
            "tokens_used": self.tokens_used,
            "cost_usd": self.cost_usd,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AnkaMessage":
        return cls(
            message_id=data.get("message_id", str(uuid.uuid4())),
            sender_pid=data.get("sender_pid", 0),
            receiver_pid=data.get("receiver_pid"),
            role=MessageRole(data.get("role", MessageRole.AGENT.value)),
            msg_type=MessageType(data.get("msg_type", MessageType.TASK_REQUEST.value)),
            content=data.get("content", ""),
            metadata=data.get("metadata", {}),
            tokens_used=data.get("tokens_used", 0),
            cost_usd=data.get("cost_usd", 0.0),
            timestamp=data.get("timestamp", datetime.now(timezone.utc).isoformat()),
        )
