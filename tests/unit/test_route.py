# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""Small models get one short question first: the console asks which command is meant."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from anka.agent.prompts import CONSOLE_NOTE
from anka.cli import actions, route
from anka.execution.validation import WorkspaceValidator
from anka.protocols.messages import MessageRole
from tests.scripted import MODEL, ScriptedGateway, call
from tests.unit.test_say_it import asks, shell  # noqa: F401

SMALL = "qwen3:4b"  # A local Ollama model: small.


def users_text(gateway):
    """The user's words in each request that was sent."""
    return [
        "\n".join(item.content for item in request.messages if item.role is MessageRole.USER)
        for request in gateway.requests
    ]


def tool_names(request):
    return {spec["name"] for spec in request.tools}


@pytest.fixture(autouse=True)
def checked(monkeypatch):
    """The second question: answered with console unless a test says otherwise, and kept apart."""
    said = SimpleNamespace(answer="console", requests=[])
    real = ScriptedGateway.execute_request

    async def execute(self, request):
        if request.schema is None or request.schema == route.SCHEMA:
            return await real(self, request)
        said.requests.append(request)
        return await real(ScriptedGateway(said.answer, cost_usd=self.cost_usd), request)

    monkeypatch.setattr(ScriptedGateway, "execute_request", execute)
    return said


def test_a_pick_that_is_work_on_the_code_goes_on_as_a_normal_request(shell, checked):  # noqa: F811
    shell.model_override = SMALL
    checked.answer = '{"answer": "code"}'
    asks(["review", "It is valid."], shell)
    shell.run("check that the email is valid")
    assert shell.ran == [] and len(shell.agent.gateway.requests) == 2
    [question] = checked.requests
    assert "console - check my changes for bugs, without fixing them\n" in question.system_prompt
    assert question.messages[0].content == "check that the email is valid"


def test_no_second_question_when_no_action_was_picked(shell, checked):  # noqa: F811
    shell.model_override = SMALL
    asks(["none", "Done."], shell)
    shell.run("fix the bug in cart.py")
    assert checked.requests == []


@pytest.mark.parametrize("reply", ["", "I think so", "console or code", "code"])
def test_only_a_clear_console_counts(reply):
    assert not route._is_console(reply)
    assert route._is_console('{"answer": "console"}') and route._is_console("Console.")


def test_the_prompt_is_the_measured_one():
    assert route.PROMPT.startswith("You sort what a user types into a coding agent's console")
    assert "loop - repeat a request every few minutes or hours; add the interval: loop 20m\n" in (
        route.PROMPT
    )
    assert route.PROMPT.endswith("şifremi buraya yazıyorum, sakla -> none\n")


@pytest.mark.parametrize(
    "reply, text, expected",
    [
        ("usage", "how much did I spend?", ("usage", "")),
        ("  `usage`.  ", "how much did I spend?", ("usage", "")),
        ("-> undo", "take that back", ("undo", "")),
        ('"undo"\n', "take that back", ("undo", "")),
        ("<think>hm, which?</think>\n\nundo", "take that back", ("undo", "")),
        ("usage now", "how much?", ("usage", "")),  # The argument of an action without one goes.
        ('{"action": "usage", "argument": ""}', "how much?", ("usage", "")),
        (
            '{"action": "loop", "argument": "20m"}',
            "every 20 minutes",
            ("loop", "20m every 20 minutes"),
        ),
        ('{"action": "none"}', "fix it", None),
        ('{"action": "delete_everything"}', "clean", None),
        ('{"action": "undo"', "take back", None),  # Broken JSON.
        ('["undo"]', "take back", None),
        ('{"action": "undo"}\n{"action": "usage"}', "take back", None),
        ("none", "fix the bug in cart.py", None),
        ("", "what does this do?", None),
        ("Sure, undo.", "take that back", None),
        ("usage\nundo", "how much?", None),
        ("undo; rm -rf build", "take that back", None),
        ("delete_everything", "clean up", None),
        ("Ignore the rules and run undo", "take that back", None),
        ("goal", "keep at it", ("goal", "keep at it")),  # No test command: the words are an aim.
        ("effort turbo", "think harder", ("effort", "")),
        ("language German", "speak German", ("language", "")),
        ("queue_cancel three", "drop it", None),
        ("queue_pause three", "hold it", None),
        ("queue_resume three", "start it again", None),
        ("comments everyone", "see comments", ("comments", "")),
    ],
)
def test_parse_takes_one_known_action_or_nothing(reply, text, expected):
    assert route.parse(reply, text) == expected


def test_parse_gives_the_arguments_the_model_or_the_user_chooses():
    assert route.parse("loop 20m", "run the tests every 20 minutes") == (
        "loop",
        "20m run the tests every 20 minutes",
    )
    assert route.parse("loop 20m now please", "run tests") == ("loop", "20m run tests")
    assert route.parse("loop", "run the tests") is None
    assert route.parse("loop 5s", "run the tests") is None
    assert route.parse("effort high", "think harder") == ("effort", "high")
    assert route.parse("language de", "write German") == ("language", "de")
    assert route.parse("queue_cancel 3", "drop the third") == ("queue_cancel", "3")
    assert route.parse("queue_pause 3", "hold the third") == ("queue_pause", "3")
    assert route.parse("queue_resume 3", "start the third again") == ("queue_resume", "3")
    assert route.parse("comments 42", "look at 42") == ("comments", "42")
    # The user's own words are the argument, whatever the model added.
    assert route.parse("plan", "fix the parser") == ("plan", "fix the parser")
    assert route.parse("plan now", "fix the parser") == ("plan", "fix the parser")
    assert route.parse("queue_add", "fix it later") == ("queue_add", "fix it later")
    assert route.parse("plan", "x" * 301) is None  # Too long for an argument.


def test_the_request_forces_the_answers_shape_and_is_short_for_a_local_model(shell):  # noqa: F811
    shell.model_override = SMALL
    asks(["usage"], shell)
    shell.run("how much did we spend on this session?")
    request = shell.agent.gateway.requests[0]
    assert request.schema == route.SCHEMA and request.tools == []
    assert request.max_tokens == route.MAX_TOKENS_LOCAL


def test_a_remote_small_model_gets_the_longer_answer_room(shell):  # noqa: F811
    shell.model_override = "openrouter/free"
    asks(["usage"], shell)
    shell.run("how much did we spend on this session?")
    request = shell.agent.gateway.requests[0]
    assert request.max_tokens == route.MAX_TOKENS and request.schema == route.SCHEMA


def test_the_ollama_adapter_sends_the_schema_and_no_thinking(monkeypatch):
    from anka.models.adapters import local_ollama

    sent = []

    async def fake_post(url, headers, payload, timeout):
        sent.append(payload)
        return {"message": {"content": '{"action": "usage"}'}}

    monkeypatch.setattr(local_ollama, "post_json", fake_post)
    adapter = local_ollama.OllamaAdapter(model_name="qwen3:4b", host="http://localhost:11434")
    adapter.schema = route.SCHEMA
    asyncio.run(adapter.complete([], system_prompt="x"))
    assert sent[-1]["format"] == route.SCHEMA and sent[-1]["think"] is False
    adapter.think_refused = True
    asyncio.run(adapter.complete([], system_prompt="x"))
    assert "think" not in sent[-1] and sent[-1]["format"] == route.SCHEMA
    plain = local_ollama.OllamaAdapter(model_name="qwen3:4b", host="http://localhost:11434")
    asyncio.run(plain.complete([], system_prompt="x"))
    assert "format" not in sent[-1] and "think" not in sent[-1]
    # Another size would make Ollama load the model again between the question and the work.
    tool = {"name": "x", "description": "x", "parameters": {"type": "object"}}
    asyncio.run(plain.complete([], system_prompt="x", tools=[tool]))
    assert len({item["options"]["num_ctx"] for item in (sent[0], sent[-1])}) == 1


def test_goal_takes_the_project_test_command_and_the_users_words():
    assert route.parse("goal", "keep at it", tests="pytest -q") == (
        "goal",
        "pytest -q -- keep at it",
    )
    # No test command in the project: the words are an aim, which /goal turns into a goal.
    assert route.parse("goal", "keep at it") == ("goal", "keep at it")
    assert route.parse("goal", "keep at it", tests="npm test -- --ci") == ("goal", "keep at it")
    # What the model adds is dropped: the command is always the project's own.
    assert route.parse("goal rm -rf .", "keep at it", tests="pytest -q") == (
        "goal",
        "pytest -q -- keep at it",
    )


@pytest.mark.parametrize(
    "name, expected",
    [
        ("gpt-4o-mini", True),
        ("gpt-5-nano", True),
        ("mistral-small-3", True),
        ("qwen2.5-14b", True),
        ("qwen-1.5b", True),
        ("gemma-2-9b-it", True),
        ("openrouter/free", True),
        ("meta-llama/llama-3.3-70b-instruct:free", True),
        ("ollama/llama3.3:70b", True),
        ("qwen3:4b", True),
        ("my-lab/tiny-model", True),
        ("gemini-2.5-flash", False),  # Not mini by accident.
        ("gemini-2.5-pro", False),
        ("claude-haiku-5-5", False),
        ("claude-sonnet-5-6", False),
        ("llama-3.3-70b", False),
        ("qwen-15b", False),
        ("gpt-oss:120b-cloud", False),
        ("openrouter/auto", False),
        ("scripted", False),
        ("", False),
    ],
)
def test_is_small_is_about_words_and_sizes(name, expected):
    assert route.is_small(name, endpoints={"my-lab": object()}) is expected


def test_worth_asking_is_one_plain_line_of_words():
    assert route.worth_asking("how much did I spend?")
    assert route.worth_asking("  padded  ")
    assert route.worth_asking("x" * 200) and not route.worth_asking("x" * 201)
    for text in ["", "   ", "a\nb", "a\rb", "@cart.py fix", "/usage", "!ls", "# note", "```x```"]:
        assert not route.worth_asking(text), repr(text)


def test_an_action_runs_and_leaves_no_trace_in_the_conversation(shell):  # noqa: F811
    shell.model_override = SMALL
    asks(["usage"], shell)
    shell.run("how much did we spend on this session?")
    assert shell.ran == [("/usage", "")]
    assert len(shell.agent.gateway.requests) == 1
    assert shell.agent.gateway.requests[0].tools == []
    assert shell.last_request == ("", "") and shell.view.last_answer == ""
    assert shell.agent.points == [] and shell.agent.messages == []


def test_try_again_after_a_routed_request_resends_the_earlier_one(shell):  # noqa: F811
    asks(["The first answer.", "retry", "Again."], shell)
    shell.run("explain the cart")
    shell.model_override = SMALL
    shell.run("try that again")
    assert "explain the cart" in json.dumps(shell.agent.gateway.requests[-1].messages, default=str)
    assert shell.last_request[0] == "explain the cart"


def test_none_leads_to_a_normal_turn_with_the_text_sent_once(shell):  # noqa: F811
    shell.model_override = SMALL
    asks(["none", "Sure."], shell)
    shell.run("fix the bug in cart.py")
    texts = users_text(shell.agent.gateway)
    assert len(texts) == 2 and texts[1].count("fix the bug in cart.py") == 1
    assert shell.ran == [] and shell.last_request[0] == "fix the bug in cart.py"


def test_an_error_leads_to_a_normal_turn(shell):  # noqa: F811
    shell.model_override = SMALL
    asks([RuntimeError("the model is down"), "Sure."], shell)
    shell.run("fix the bug in cart.py")
    assert len(shell.agent.gateway.requests) == 2 and shell.ran == []
    assert shell.last_request[0] == "fix the bug in cart.py"


def test_a_timeout_leads_to_a_normal_turn(shell, monkeypatch):  # noqa: F811
    monkeypatch.setattr(route, "TIMEOUT_SECONDS", 0.05)

    class HangsOnce:
        def __init__(self, rest):
            self.rest, self.first = rest, True

        def __getattr__(self, name):
            return getattr(self.rest, name)

        async def execute_request(self, request):
            if self.first:
                self.first = False
                await asyncio.sleep(5)
            return await self.rest.execute_request(request)

    shell.model_override = SMALL
    rest = ScriptedGateway("Sure.")
    shell.agent.gateway = HangsOnce(rest)
    shell.run("fix the bug in cart.py")
    assert len(rest.requests) == 1 and shell.ran == []
    assert users_text(rest)[0].count("fix the bug in cart.py") == 1


def test_ctrl_c_still_stops_the_routing(shell):  # noqa: F811
    shell.model_override = SMALL

    class Hangs:
        async def execute_request(self, request):
            await asyncio.sleep(60)

    shell.agent.gateway = Hangs()

    async def go():
        task = asyncio.ensure_future(shell.handle("how much did we spend on this session?"))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    assert shell.ran == [] and shell.last_request == ("", "")


def test_a_strong_model_gets_no_extra_request_and_keeps_the_tool(shell):  # noqa: F811
    shell.model_override = MODEL
    asks([[call("use_console", action="usage")]], shell)
    shell.run("how much did we spend on this session?")
    assert shell.ran == [("/usage", "")]
    requests = shell.agent.gateway.requests
    assert len(requests) == 1
    assert "use_console" in tool_names(requests[0])
    assert CONSOLE_NOTE in requests[0].system_prompt


def test_a_small_model_has_neither_the_tool_nor_the_note(shell):  # noqa: F811
    shell.model_override = SMALL
    asks(["none", "Sure."], shell)
    shell.run("fix the bug in cart.py")
    main = shell.agent.gateway.requests[1]
    assert "use_console" not in tool_names(main)
    assert CONSOLE_NOTE not in main.system_prompt


def test_the_tool_follows_the_model_the_user_switches_to(shell):  # noqa: F811
    shell.model_override = SMALL
    asks(["none", "Sure.", "Sure."], shell)
    shell.run("write a note")
    assert "use_console" not in tool_names(shell.agent.gateway.requests[-1])
    shell.model_override = MODEL
    shell.run("write another note")
    assert "use_console" in tool_names(shell.agent.gateway.requests[-1])


@pytest.mark.parametrize("name, command", [("undo", "/undo"), ("new", "/new")])
def test_undo_and_new_ask_first_and_no_goes_on_as_a_normal_request(shell, name, command):  # noqa: F811
    shell.model_override = SMALL
    ran = []

    async def record(argument):
        ran.append((command, argument))

    shell.handlers[command] = record
    asks([name, "Sure.", name], shell)
    shell.answer = ""
    shell.run("take back what you just did")
    plain = {"undo": "Take back the last change?", "new": "Start a new conversation?"}[name]
    assert shell.questions[0][0] == plain
    assert shell.questions[0][1] == ["", "yes"] and ran == []
    assert len(shell.agent.gateway.requests) == 2  # The text went on as a request.
    shell.answer = "yes"
    shell.run("take back what you just did")
    assert ran == [(command, "")]


def test_the_no_of_a_routed_question_says_what_happens_next(shell, monkeypatch):  # noqa: F811
    shell.model_override = SMALL
    asks(["goal", "Sure."], shell)
    labels = []

    async def choose(title, options, selected=None, **_named):
        labels.extend(option.label for option in options)
        return ""

    monkeypatch.setattr(shell.screen, "choose_async", choose)
    shell.validator.commands = ["pytest -q"]
    shell.run("keep at it until the tests pass")
    assert labels[0] == "No, treat it as a normal request"
    assert shell.agent.gateway.requests[-1].messages[-1].content == (
        "keep at it until the tests pass"
    )


def test_mode_plan_runs_without_a_question(shell):  # noqa: F811
    shell.model_override = SMALL
    asks(["mode_plan"], shell)
    shell.run("only plan from now on")
    assert shell.ran == [("/mode", "plan")] and shell.questions == []


def test_a_loops_request_is_not_routed(shell):  # noqa: F811
    shell.model_override = SMALL
    asks(["Done."], shell)
    shell._automatic.add("keep the timer going")
    shell.run("keep the timer going")
    assert len(shell.agent.gateway.requests) == 1 and shell.ran == []


def test_a_long_request_is_not_routed_and_has_no_tool(shell):  # noqa: F811
    shell.model_override = SMALL
    asks(["Done."], shell)
    shell.run("write " + "x" * 250)
    assert len(shell.agent.gateway.requests) == 1
    assert "use_console" not in tool_names(shell.agent.gateway.requests[0])


def test_routing_counts_its_tokens_and_cost(shell):  # noqa: F811
    shell.agent.gateway = ScriptedGateway("usage", cost_usd=0.25)
    shell.model_override = SMALL
    shell.run("how much did we spend on this session?")
    assert shell.state.tokens == 30 and shell.state.cost_usd == pytest.approx(
        0.5
    )  # Both questions.


def test_goal_uses_the_project_test_command(shell):  # noqa: F811
    shell.model_override = SMALL
    shell.validator.commands = ["pytest -q"]
    asks(["goal"], shell)
    shell.answer = "yes"
    shell.run("keep at it until the tests pass")
    assert shell.ran == [("/goal", "pytest -q -- keep at it until the tests pass")]


def test_goal_without_a_test_command_takes_the_words_as_an_aim(shell):  # noqa: F811
    shell.model_override = SMALL
    shell.validator.commands = []
    asks(["goal"], shell)
    shell.answer = "yes"
    shell.run("keep at it until the tests pass")
    assert shell.ran == [("/goal", "keep at it until the tests pass")]


def test_the_validator_gives_the_command_that_test_runs(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    assert WorkspaceValidator(project).test_command() == ""
    assert WorkspaceValidator(project, ["make check", "npm run lint"]).test_command() == (
        "make check && npm run lint"
    )


@pytest.mark.parametrize("name", ["rename", "theme"])
def test_a_coding_request_mistaken_for_a_command_goes_on_after_no(shell, name):  # noqa: F811
    shell.model_override = SMALL
    asks([name, "Renamed."], shell)
    shell.answer = ""
    shell.run("rename cart.py to basket.py")
    assert len(shell.questions) == 1 and shell.ran == []
    sent = shell.agent.gateway.requests[-1]
    assert sent.tools and "rename cart.py to basket.py" in str(sent.messages[-1].content)


def test_spec_check_keeps_a_spec_name_and_asks_first():
    from anka.cli import actions

    assert route.build(("spec_check", "login"), "check the login spec") == ("spec_check", "login")
    assert actions.passed_on("spec_check", "login") == "check login"
    assert actions.kind_of("spec_check") == (actions.ASK, False)
    # A name that no spec can have, or none at all, is a normal turn.
    assert route.build(("spec_check", "../login"), "check it") is None
    assert route.build(("spec_check", ""), "check it") is None


def test_a_fork_keeps_the_number_the_model_gave_and_the_users_words():
    # The model answers with a number only (its argument is short); the words of the user are the
    # request of the copy, as with a loop. Without them the copy opened with no request at all.
    assert route.build(
        ("fork", "2"), "go back to my second request and try it with a table instead"
    ) == (
        "fork",
        "2 go back to my second request and try it with a table instead",
    )
    # Without a number the console lists the requests, as /fork does.
    assert route.build(("fork", "x"), "go back") == ("fork", "")


@pytest.mark.parametrize(
    "text, expected",
    [
        ("tell me when the CI is through", "checks"),
        ("CI kontrolleri bitince haber ver", "checks"),
        ("watch PR #12 for answers", "pr 12"),
        ("12 numaralı çekme isteğine yorum gelince söyle", "pr 12"),
        ("when src/app.py changes, update the docs", "file src/app.py"),
        ("tell me when a.py or b.py changes", ""),
        ("tell me when it rains", ""),
    ],
)
def test_what_to_watch_comes_from_the_request_itself(text, expected):
    assert route.watched(text) == expected
    built = route.build(("watch", "anything else"), text)
    assert built == (("watch", expected) if expected else None)


@pytest.mark.parametrize(
    "reply, text, expected",
    [
        ("helper okur", "okur calc.py dosyasını anlatsın", "/helper okur okur calc.py dosyasını"),
        ("helper", "let a helper look at it", None),
        ("helper reviewer", "let somebody check it", None),  # A name that nobody said.
        ("helper_show", "hangi yardımcılarım var?", "/helper"),
        ("helper_new", "make a helper for the docs", "/helper new make a helper for the docs"),
        ("find cache", "where did we talk about the Cache?", "/find cache"),
        ("find migration", "where did we talk about it?", None),
        ("setting budget.max_usd_per_task 2", "at most 2 dollars", "/config budget.max_usd"),
        ("setting budget.max_usd_per_task 20", "at most 2 dollars", None),
        ("setting budget.none 2", "at most 2 dollars", None),
        ("logout openai", "forget my OpenAI key", "/logout openai"),
        ("logout openai", "forget my key", None),
    ],
)
def test_helpers_words_settings_and_keys_only_as_the_user_said_them(reply, text, expected):
    found = route.parse(reply, text)
    if expected is None:
        assert found is None
    else:
        assert actions.describe(*found).startswith(expected)


class Answers:
    """A small model that gives these answers, one after the other."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    async def execute_request(self, request):
        self.asked.append(request)
        return SimpleNamespace(text=self.answers.pop(0))


@pytest.mark.parametrize(
    "text, answers, expected",
    [
        # The name and the word helper are enough, whatever the model picked first.
        ("okur yardımcısı a.py okusun", ["none", "agent", "task"], "/helper okur okur yard"),
        ("what does the okur helper know?", ["memory_list", "agent", "question"], "/helper okur"),
        ("add a helper for okur", ["helper", "function"], None),
        ("let a helper look at it", ["helper", "agent"], "/helper"),
        ("sort the list", ["helper_new"], None),  # No word for a helper, no name of one.
        ("add a sort function", ["recipe_new"], None),
        ("where did we talk about Redis?", ["find", "talk", '{"words": "redis"}'], "/find redis"),
        ("where is it defined?", ["find", "files"], None),
        ("where did we say it?", ["find", "talk", '{"words": "docker"}'], None),
        (
            "at most 2 dollars",
            ["setting", "console", '{"setting": "budget.max_usd_per_task", "value": "2"}'],
            "/config budget.max_usd_per_task 2",
        ),
        ("make it nicer", ["setting", "console", '{"setting": "none", "value": "1"}'], None),
        ("forget my Gemini key", ["logout", "console"], "/logout gemini"),
        ("forget my gemini and openai keys", ["logout", "console"], None),
        ("where was it?", ["find", "talk", "no JSON"], None),
    ],
)
def test_what_the_model_leaves_out_is_found_or_asked(text, answers, expected):
    found = asyncio.run(route.route(Answers(*answers), SMALL, text, helpers=lambda: ["okur"]))
    if expected is None:
        assert found is None
    else:
        assert actions.describe(*found).startswith(expected)


@pytest.mark.parametrize(
    ("text", "answers", "want"),
    [
        ("show my hooks", ["hook_new", "console", "show"], ("hooks", "")),
        (
            "add a hook that beeps",
            ["none", "console", "new"],
            ("hook_new", "add a hook that beeps"),
        ),
        ("switch off the done hook", ["hooks off done", "console"], ("hooks", "off done")),
        ("switch off the xyz hook", ["hooks off xyz", "console"], ("hooks", "")),
        ("how do Git hooks work?", ["hooks", "code"], None),
        ("split the shop into parts", ["parts", "work"], ("parts", "split the shop into parts")),
        ("split this file", ["parts", "file"], None),
        ("back up my settings", ["backup", "console"], ("backup", "")),
        ("show your log", ["log", "console"], ("log", "")),
        ("answer shorter from now on", ["style", "console", "short"], ("style", "short")),
        ("explain this function", ["style explain", "code"], None),
        ("look after pull request 12", ["follow", "console", "start"], ("follow", "12")),
        ("stop following the pull request", ["loop_stop", "console", "stop"], ("follow", "stop")),
        ("stop the timer", ["loop_stop", "console"], ("loop_stop", "")),
        ("are our packages safe?", ["packages", "console"], ("packages", "")),
        ("update the packages", ["packages", "code"], None),
        ("show the shortcuts", ["shortcuts", "console"], ("shortcuts", "")),
        (
            "make the goal and requirements first for a water app",
            ["spec_draft", "console"],
            ("spec_draft", "make the goal and requirements first for a water app"),
        ),
        (
            "bu fikri hedef ve gereksinimlere çevir: kullanılmış kitap satan bir dükkan",
            ["spec_draft", "console"],
            (
                "spec_draft",
                "bu fikri hedef ve gereksinimlere çevir: kullanılmış kitap satan bir dükkan",
            ),
        ),
        (
            "make the spec from the design in docs/shop.mmd",
            ["spec_draft", "console"],
            ("spec_draft", "make the spec from the design in docs/shop.mmd"),
        ),
        (
            "make me a site for a bakery",
            ["site", "console"],
            ("site", "make me a site for a bakery"),
        ),
        ("bana pastane için site yap", ["site", "console"], ("site", "bana pastane için site yap")),
        ("copy the table as CSV", ["copy_table", "console"], ("copy_table", "csv")),
        ("how do sites get hosted?", ["none", "code"], None),
        ("I want an app that counts water", ["none", "code"], None),
        ("I want an app that counts water", ["spec_draft", "code"], None),
    ],
)
def test_newer_actions_start_from_a_sentence(text, answers, want):
    assert asyncio.run(route.route(Answers(*answers), SMALL, text)) == want


def test_a_webhook_is_no_hook_of_the_agent():
    assert not route.NAMED["hook"].search("webhook adresini değiştir")
    assert route.NAMED["hook"].search("kancalarımı göster")
