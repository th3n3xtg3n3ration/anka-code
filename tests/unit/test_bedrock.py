# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Bedrock: SigV4 by the AWS example, the Converse call against a strict stand-in, and the wiring."""

import datetime as dt
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from anka.cli.credentials import CredentialManager
from anka.gateway import AIGateway
from anka.models.adapters import bedrock
from anka.models.adapters.bedrock import BedrockAdapter, keys_from_environment
from anka.models.adapters.http import EmptyReplyError, ProviderError
from anka.models.adapters.sigv4 import sign
from anka.protocols.messages import AnkaMessage, MessageRole

ACCESS, SECRET = "test-access", "test-secret"
WHEN = dt.datetime(2015, 8, 30, 12, 36, 0, tzinfo=dt.timezone.utc)


@pytest.fixture
def no_aws(monkeypatch):
    for name in (
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_SESSION_TOKEN",
        "AWS_REGION",
        "AWS_DEFAULT_REGION",
    ):
        monkeypatch.delenv(name, raising=False)


def test_the_signature_is_the_one_aws_documents_for_its_example():
    headers = sign(
        "GET",
        "https://iam.amazonaws.com/?Action=ListUsers&Version=2010-05-08",
        b"",
        {"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
        region="us-east-1",
        service="iam",
        access_key="AKIDEXAMPLE",
        secret_key="wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY",
        when=WHEN,
    )
    assert headers["Authorization"] == (
        "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20150830/us-east-1/iam/aws4_request, "
        "SignedHeaders=content-type;host;x-amz-date, "
        "Signature=5d672d79c15b13162d9279b0855cfba6789a8edb4c82c400e06b5924a6f2b5d7"
    )
    assert headers["x-amz-date"] == "20150830T123600Z"


def test_a_changed_body_or_a_session_token_changes_the_signature():
    def auth(body, token=""):
        return sign(
            "POST",
            "https://bedrock-runtime.us-east-1.amazonaws.com/model/m/converse",
            body,
            {"Content-Type": "application/json"},
            region="us-east-1",
            service="bedrock",
            access_key=ACCESS,
            secret_key=SECRET,
            session_token=token,
            when=WHEN,
        )

    assert auth(b"a")["Authorization"] != auth(b"b")["Authorization"]
    with_token = auth(b"a", token="tok")
    assert with_token["x-amz-security-token"] == "tok"
    assert "x-amz-security-token" in with_token["Authorization"]


# The request fields of Converse, from the AWS API reference (API_runtime_Converse, checked 2026-12-27).
CONVERSE_FIELDS = {"messages", "system", "inferenceConfig", "toolConfig"}
INFERENCE_FIELDS = {"maxTokens", "temperature", "topP", "stopSequences"}


def converse_problem(body):
    """What Converse refuses, checked as the service checks it: shapes, roles and call ids."""
    unknown = set(body) - CONVERSE_FIELDS
    if unknown:
        return f"fields that Converse does not take: {sorted(unknown)}"
    if set(body.get("inferenceConfig") or {}) - INFERENCE_FIELDS:
        return "inferenceConfig takes only maxTokens, temperature, topP, stopSequences"
    turns = body.get("messages") or []
    if not turns or turns[0]["role"] != "user":
        return "the first message must be from the user"
    called, uses = set(), False
    for index, turn in enumerate(turns):
        if index and turns[index - 1]["role"] == turn["role"]:
            return "roles must alternate"
        for block in turn["content"]:
            if "toolUse" in block:
                uses = True
                use = block["toolUse"]
                if not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,64}", use["toolUseId"]):
                    return "bad toolUseId"
                if not isinstance(use["input"], dict):
                    return "input must be a JSON object"
                called.add(use["toolUseId"])
            if "toolResult" in block:
                uses = True
                result = block["toolResult"]
                if result["toolUseId"] not in called:
                    return "toolResult names a call that was not made"
                if result.get("status") not in (None, "success", "error"):
                    return "bad status"
                if not all("text" in item or "json" in item for item in result["content"]):
                    return "bad result content"
    if uses and "toolConfig" not in body:
        return "toolConfig must be provided when toolUse or toolResult blocks are present"
    for tool in (body.get("toolConfig") or {}).get("tools", []):
        spec = tool["toolSpec"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", spec["name"]):
            return "bad tool name"
        if "json" not in spec["inputSchema"]:
            return "inputSchema needs json"
    return None


class Stand(BaseHTTPRequestHandler):
    """Answers like Converse, and checks the signature by signing the same request again."""

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        server = self.server
        parsed = json.loads(body)
        server.seen.append((self.path, parsed, dict(self.headers)))
        problem = converse_problem(parsed)
        if problem:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(json.dumps({"message": problem}).encode())
            return
        stamp = dt.datetime.strptime(self.headers["X-Amz-Date"], "%Y%m%dT%H%M%SZ")
        expected = sign(
            "POST",
            f"{server.base}{self.path}",
            body,
            {"Content-Type": self.headers["Content-Type"]},
            region=server.region,
            service="bedrock",
            access_key=ACCESS,
            secret_key=SECRET,
            when=stamp.replace(tzinfo=dt.timezone.utc),
        )
        if expected["Authorization"] != self.headers["Authorization"]:
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b'{"message": "signature does not match"}')
            return
        reply = server.reply
        status = 200
        if isinstance(reply, tuple):
            status, reply = reply
        data = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args):
        pass


@pytest.fixture
def converse():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Stand)
    httpd.daemon_threads = True
    httpd.seen = []
    httpd.region = "us-east-1"
    httpd.base = f"http://127.0.0.1:{httpd.server_port}"
    httpd.reply = {
        "output": {"message": {"role": "assistant", "content": [{"text": "It is 1."}]}},
        "stopReason": "end_turn",
        "usage": {"inputTokens": 7, "outputTokens": 3},
    }
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def adapter(server, model="bedrock/anthropic.some-model-v1:0"):
    made = BedrockAdapter(model, region="us-east-1", access_key=ACCESS, secret_key=SECRET)
    made.base_url = server.base
    return made


async def test_a_converse_call_is_signed_and_its_answer_read(converse):
    messages = [
        AnkaMessage(role=MessageRole.USER, content="What is x?"),
        AnkaMessage(role=MessageRole.USER, content="Say it short."),
    ]
    reply = await adapter(converse).complete(messages, system_prompt="Be brief.", max_tokens=99)
    assert (reply.content, reply.tokens_input, reply.tokens_output) == ("It is 1.", 7, 3)
    assert reply.cost_known is False
    path, body, _headers = converse.seen[0]
    assert path == "/model/anthropic.some-model-v1%3A0/converse"
    assert body["system"] == [{"text": "Be brief."}]
    assert body["inferenceConfig"]["maxTokens"] == 99
    assert body["messages"] == [
        {"role": "user", "content": [{"text": "What is x?"}, {"text": "Say it short."}]}
    ]


async def test_a_reply_without_text_is_an_empty_reply(converse):
    converse.reply = {"output": {"message": {"content": []}}, "stopReason": "end_turn"}
    with pytest.raises(EmptyReplyError):
        await adapter(converse).complete([AnkaMessage(role=MessageRole.USER, content="hi")])


async def test_a_refused_request_is_not_retried(converse):
    converse.reply = (403, {"message": "denied"})
    with pytest.raises(ProviderError) as refused:
        await adapter(converse).complete([AnkaMessage(role=MessageRole.USER, content="hi")])
    assert refused.value.status == 403
    assert refused.value.retryable is False


async def test_a_wrong_signature_is_refused_by_the_stand_in(converse, monkeypatch):
    monkeypatch.setattr(bedrock, "sign", lambda *args, **kwargs: {"Authorization": "wrong"})
    with pytest.raises(ProviderError):
        await adapter(converse).complete([AnkaMessage(role=MessageRole.USER, content="hi")])


def test_keys_come_only_from_the_environment(no_aws, monkeypatch):
    assert keys_from_environment() is None
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", ACCESS)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", SECRET)
    assert keys_from_environment() is None  # No region yet.
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-central-1")
    assert keys_from_environment()["region"] == "eu-central-1"


def test_the_real_credentials_and_router_know_bedrock(no_aws, monkeypatch):
    manager = CredentialManager()
    creds = manager.load_credentials()
    assert creds.is_provider_configured("bedrock") is False
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", ACCESS)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", SECRET)
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    creds = manager.load_credentials()
    assert creds.is_provider_configured("bedrock") is True
    gateway = AIGateway(credential_manager=manager)
    model = "bedrock/anthropic.some-model-v1:0"
    assert gateway.resolve_provider_for_model(model) == "bedrock"
    assert gateway.is_known_model(model) is True
    assert gateway._make_adapter(model, creds).region == "us-east-1"


TOOL = {
    "name": "read_file",
    "description": "Read a file of the project.",
    "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
}


async def test_tools_go_as_tool_config_and_a_call_comes_back(converse):
    converse.reply = {
        "output": {
            "message": {
                "role": "assistant",
                "content": [
                    {
                        "toolUse": {
                            "toolUseId": "tooluse_1",
                            "name": "read_file",
                            "input": {"path": "a.py"},
                        }
                    }
                ],
            }
        },
        "stopReason": "tool_use",
        "usage": {"inputTokens": 5, "outputTokens": 2},
    }
    reply = await adapter(converse).complete(
        [AnkaMessage(role=MessageRole.USER, content="Read a.py")], tools=[TOOL]
    )
    body = converse.seen[0][1]
    assert body["toolConfig"]["tools"] == [
        {
            "toolSpec": {
                "name": "read_file",
                "description": "Read a file of the project.",
                "inputSchema": {"json": TOOL["parameters"]},
            }
        }
    ]
    assert [(call["id"], call["name"], call["arguments"]) for call in reply.tool_calls] == [
        ("tooluse_1", "read_file", {"path": "a.py"})
    ]
    assert reply.finish_reason == "tool_use"


async def test_a_tool_result_goes_back_as_a_tool_result_block(converse):
    history = [
        AnkaMessage(role=MessageRole.USER, content="Read a.py"),
        AnkaMessage(
            role=MessageRole.ASSISTANT,
            content="",
            metadata={
                "tool_calls": [
                    {"id": "tooluse_1", "name": "read_file", "arguments": {"path": "a.py"}}
                ]
            },
        ),
        AnkaMessage(role=MessageRole.TOOL, content="x = 1", metadata={"tool_call_id": "tooluse_1"}),
    ]
    await adapter(converse).complete(history, tools=[TOOL])
    turns = converse.seen[0][1]["messages"]
    assert turns[1]["role"] == "assistant"
    assert turns[1]["content"] == [
        {"toolUse": {"toolUseId": "tooluse_1", "name": "read_file", "input": {"path": "a.py"}}}
    ]
    assert turns[2] == {
        "role": "user",
        "content": [
            {
                "toolResult": {
                    "toolUseId": "tooluse_1",
                    "content": [{"text": "x = 1"}],
                    "status": "success",
                }
            }
        ],
    }


async def test_without_tools_the_history_is_plain_text(converse):
    history = [
        AnkaMessage(role=MessageRole.USER, content="Read a.py"),
        AnkaMessage(
            role=MessageRole.ASSISTANT,
            content="",
            metadata={
                "tool_calls": [
                    {"id": "tooluse_1", "name": "read_file", "arguments": {"path": "a.py"}}
                ]
            },
        ),
        AnkaMessage(role=MessageRole.TOOL, content="x = 1", metadata={"tool_call_id": "tooluse_1"}),
    ]
    await adapter(converse).complete(history)
    body = converse.seen[0][1]
    assert "toolConfig" not in body
    assert "toolUse" not in json.dumps(body) and "toolResult" not in json.dumps(body)


async def test_a_model_that_refuses_tools_is_said_so_in_the_words_the_engine_reads(converse):
    from anka.agent.engine import NO_TOOL_SUPPORT

    converse.reply = (400, {"message": "This model doesn't support tool use"})
    with pytest.raises(ProviderError) as refused:
        await adapter(converse).complete(
            [AnkaMessage(role=MessageRole.USER, content="hi")], tools=[TOOL]
        )
    assert NO_TOOL_SUPPORT.search(str(refused.value))


async def test_a_tool_name_bedrock_cannot_take_is_refused_before_sending(converse):
    bad = dict(TOOL, name="read.file")
    with pytest.raises(ProviderError, match="cannot take the tool name"):
        await adapter(converse).complete(
            [AnkaMessage(role=MessageRole.USER, content="hi")], tools=[bad]
        )
    assert converse.seen == []


async def test_a_bedrock_model_that_refuses_tools_is_asked_again_as_text_through_the_engine(
    tmp_path,
):
    # The engine's own fallback: the refusal names tool use, so the next request has no tools and
    # carries the text protocol instead. The refusal is the words the adapter raises for it.
    from tests.unit.test_agent import make

    refusal = ProviderError("ValidationException: This model doesn't support tool use.", status=400)
    agent, gateway, _events = make(tmp_path, refusal, "Fixed.")
    report = await agent.run("say hi", model="bedrock/anthropic.some-model-v1:0")
    assert report.status == "done"
    first, second = gateway.requests
    assert first.tools
    assert second.tools == []
    assert "TOOL {" in second.system_prompt
