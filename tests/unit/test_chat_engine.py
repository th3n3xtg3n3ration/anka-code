"""Fast-path behavior for conversational CLI requests."""

from io import StringIO

import pytest
from rich.console import Console

from anka.cli.chat_engine import ChatEngine


class ExplodingGateway:
    async def execute_request(self, request):
        del request
        raise AssertionError("A local greeting must not call a model provider")


@pytest.mark.asyncio
@pytest.mark.parametrize("greeting", ["selam", "Merhaba!", "hey Anka", "nasılsın?"])
async def test_greetings_are_answered_locally_without_network(greeting):
    output = StringIO()
    engine = ChatEngine(
        console=Console(file=output, force_terminal=False),
        gateway=ExplodingGateway(),
    )

    response = await engine.respond(greeting, model_name="openrouter/free")

    assert response == "Selam! Nasıl yardımcı olabilirim?"
    assert response in output.getvalue()
