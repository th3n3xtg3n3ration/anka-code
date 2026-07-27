"""
Anka Observability Subsystem - OpenTelemetry Distributed Tracing Provider
"""

import uuid
import time
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

logger = logging.getLogger("anka.observability.tracing")


@dataclass
class TraceSpan:
    span_id: str
    trace_id: str
    name: str
    parent_span_id: Optional[str] = None
    start_time: float = field(default_factory=time.time)
    end_time: Optional[float] = None
    attributes: Dict[str, Any] = field(default_factory=dict)


class OpenTelemetryTracer:
    """OpenTelemetry-compatible distributed tracer for tracking agent workflow execution spans."""

    def __init__(self) -> None:
        self._active_spans: Dict[str, TraceSpan] = {}
        self._completed_spans: List[TraceSpan] = []

    def start_span(self, name: str, trace_id: Optional[str] = None, parent_span_id: Optional[str] = None) -> TraceSpan:
        t_id = trace_id or str(uuid.uuid4())
        s_id = str(uuid.uuid4())
        span = TraceSpan(span_id=s_id, trace_id=t_id, name=name, parent_span_id=parent_span_id)
        self._active_spans[s_id] = span
        logger.debug("Started span '%s' (span_id=%s, trace_id=%s)", name, s_id, t_id)
        return span

    def end_span(self, span_id: str, attributes: Optional[Dict[str, Any]] = None) -> None:
        span = self._active_spans.pop(span_id, None)
        if span:
            span.end_time = time.time()
            if attributes:
                span.attributes.update(attributes)
            self._completed_spans.append(span)
            logger.debug("Ended span '%s' (duration=%.4fs)", span.name, span.end_time - span.start_time)

    def list_completed_spans(self) -> List[TraceSpan]:
        return list(self._completed_spans)
