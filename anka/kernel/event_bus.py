"""
Anka AI Kernel - Async Event Bus & Event Log Journal
"""

import asyncio
import logging
from typing import Callable, Dict, List, Optional
from anka.protocols.events import Event, EventTopic

logger = logging.getLogger("anka.kernel.event_bus")


class KernelEventBus:
    """Publish-Subscribe Async Event Bus with Write-Ahead Event Journaling."""

    def __init__(self) -> None:
        self._subscribers: Dict[EventTopic, List[Callable[[Event], None]]] = {}
        self._event_journal: List[Event] = []

    def subscribe(self, topic: EventTopic, callback: Callable[[Event], None]) -> None:
        if topic not in self._subscribers:
            self._subscribers[topic] = []
        self._subscribers[topic].append(callback)
        logger.debug("Subscribed callback to EventTopic %s", topic.value)

    def unsubscribe(self, topic: EventTopic, callback: Callable[[Event], None]) -> None:
        if topic in self._subscribers and callback in self._subscribers[topic]:
            self._subscribers[topic].remove(callback)

    async def publish(self, event: Event) -> None:
        """Publish event asynchronously to subscribers and append to event journal."""
        self._event_journal.append(event)
        logger.debug("Published event %s on topic %s", event.event_id, event.topic.value)

        callbacks = self._subscribers.get(event.topic, [])
        for cb in callbacks:
            try:
                if asyncio.iscoroutinefunction(cb):
                    await cb(event)
                else:
                    cb(event)
            except Exception as e:
                logger.error("Error executing subscriber for event %s: %s", event.event_id, e)

    def get_journal(self, topic: Optional[EventTopic] = None) -> List[Event]:
        """Retrieve historical event journal."""
        if topic is None:
            return list(self._event_journal)
        return [e for e in self._event_journal if e.topic == topic]
