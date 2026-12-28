# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""A model that follows a script."""

from anka.gateway import GatewayResponse
from anka.protocols.messages import MessageRole

MODEL = "scripted"


def call(name, /, **arguments):
    return name, arguments


class Cut(str):
    """A text reply that the model stopped at its length limit."""


class ScriptedGateway:
    """Each reply is text, one call, a list of calls, an exception, or a function."""

    endpoints: dict = {}  # The real gateway keeps its own address list here; none is used.

    def __init__(self, *replies, window=100_000, cost_usd=0.0, roles=None, pictures=False):
        self.replies = list(replies)
        self.requests = []
        self.window = window
        self.cost_usd = cost_usd
        self.roles = dict(roles or {})
        self.pictures = pictures

    def supports_pictures(self, _model):
        return self.pictures

    def resolve_provider_for_model(self, _model):
        return "scripted"  # Not local, so the question about money is asked.

    def default_model(self):
        return MODEL

    def role_model(self, job):
        return self.roles.get(job, "")

    def role_models(self, job):
        return [name.strip() for name in self.roles.get(job, "").split(",") if name.strip()]

    def check_roles(self):
        pass

    def context_window(self, _model):
        return self.window

    async def execute_request(self, request):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if callable(reply):
            reply = reply(request)
        if isinstance(reply, Exception):
            raise reply
        text, calls = (reply, []) if isinstance(reply, str) else ("", reply)
        if isinstance(calls, tuple):
            calls = [calls]
        return GatewayResponse(
            text=text,
            model_name=MODEL,
            prompt_tokens=10,
            completion_tokens=5,
            cost_usd=self.cost_usd,
            finish_reason="length" if isinstance(reply, Cut) else "stop",
            tool_calls=[
                {"id": f"c{len(self.requests)}-{i}", "name": name, "arguments": arguments}
                for i, (name, arguments) in enumerate(calls)
            ],
        )

    def results(self):
        """Tool results the model saw with its last request."""
        messages = self.requests[-1].messages
        return [item.content for item in messages if item.role is MessageRole.TOOL]
