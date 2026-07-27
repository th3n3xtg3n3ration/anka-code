"""
Anka Protocol - Agent-to-Agent (A2A) Communication Protocol
"""

import asyncio
import logging
from typing import Callable, Dict, List, Optional
from anka.protocols.messages import AnkaMessage, MessageType

logger = logging.getLogger("anka.protocols.a2a")


class AgentToAgentProtocol:
    """Manages direct messaging and dispatching between agent processes."""

    def __init__(self) -> None:
        self._listeners: Dict[int, List[Callable[[AnkaMessage], None]]] = {}
        self._message_history: List[AnkaMessage] = []

    def register_agent(self, pid: int, callback: Callable[[AnkaMessage], None]) -> None:
        """Register a message receiving callback for an agent PID."""
        if pid not in self._listeners:
            self._listeners[pid] = []
        self._listeners[pid].append(callback)
        logger.debug("Registered A2A listener for PID %d", pid)

    def unregister_agent(self, pid: int) -> None:
        """Unregister an agent PID from A2A communications."""
        self._listeners.pop(pid, None)

    async def send_message(self, message: AnkaMessage) -> bool:
        """Send a message to a specific agent PID or broadcast if receiver_pid is None."""
        self._message_history.append(message)
        
        if message.receiver_pid is not None:
            callbacks = self._listeners.get(message.receiver_pid, [])
            if not callbacks:
                logger.warning("No listener registered for target PID %d", message.receiver_pid)
                return False
            for cb in callbacks:
                if asyncio.iscoroutinefunction(cb):
                    await cb(message)
                else:
                    cb(message)
            return True
        else:
            # Broadcast to all registered agents except sender
            delivered = 0
            for pid, callbacks in self._listeners.items():
                if pid == message.sender_pid:
                    continue
                for cb in callbacks:
                    if asyncio.iscoroutinefunction(cb):
                        await cb(message)
                    else:
                        cb(message)
                    delivered += 1
            return delivered > 0

    def get_history(self, pid: Optional[int] = None) -> List[AnkaMessage]:
        """Retrieve message history, optionally filtered by PID."""
        if pid is None:
            return list(self._message_history)
        return [
            m for m in self._message_history
            if m.sender_pid == pid or m.receiver_pid == pid
        ]
