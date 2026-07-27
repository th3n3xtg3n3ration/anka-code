"""
Anka Protocol - Event Bus Definitions & Topics
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional


class EventTopic(str, Enum):
    PROCESS_CREATED = "process.created"
    PROCESS_STATE_CHANGE = "process.state_change"
    PROCESS_TERMINATED = "process.terminated"
    BUDGET_EXCEEDED = "budget.exceeded"
    TOOL_EXECUTED = "tool.executed"
    MEMORY_PROMOTED = "memory.promoted"
    MEMORY_DEMOTED = "memory.demoted"
    MODEL_ROUTED = "model.routed"
    AUCTION_COMPLETED = "auction.completed"
    TOPOLOGY_MUTATED = "topology.mutated"
    SYSTEM_ALERT = "system.alert"


@dataclass
class Event:
    """Event object published to the AI Kernel Event Bus."""

    topic: EventTopic
    sender_pid: int
    payload: Dict[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "event_id": self.event_id,
            "topic": self.topic.value if isinstance(self.topic, EventTopic) else self.topic,
            "sender_pid": self.sender_pid,
            "payload": self.payload,
            "timestamp": self.timestamp,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Event":
        return cls(
            event_id=data.get("event_id", str(uuid.uuid4())),
            topic=EventTopic(data.get("topic", EventTopic.SYSTEM_ALERT.value)),
            sender_pid=data.get("sender_pid", 0),
            payload=data.get("payload", {}),
            timestamp=data.get("timestamp", datetime.now(timezone.utc).isoformat()),
        )
