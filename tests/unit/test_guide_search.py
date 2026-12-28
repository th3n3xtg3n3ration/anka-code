# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""How well the guide answers questions written from its headings; a measured floor, not a goal."""

from anka.agent.guide import answer

# Twenty questions, each with a phrase that the right part of the guide holds.
CASES = [
    ("How do I search the whole web?", "To search the whole web"),
    ("How do I attach a screenshot to a request?", "a picture dropped into the terminal"),
    ("Can Anka commit after each request automatically?", "auto_commit: true"),
    ("How do I run a command before each tool call?", "before_tool:"),
    ("Which free model does Anka use by default?", "`openrouter/free` is the free model"),
    ("How do I add an MCP server?", "MCP servers give Anka further tools"),
    ("How do I install the REST API dependencies?", "Install the API dependencies"),
    (
        "What if the model writes its tool call as text?",
        "Some models write a tool call in their reply",
    ),
    ("Where are my settings stored?", "holds your settings"),
    ("How do I run two consoles on one project?", "starts the console in a new Git worktree"),
    (
        "How do I keep working until a test command passes?",
        "sends requests until the command exits",
    ),
    ("How do I set how hard Anka tries again?", "how hard Anka should try"),
    ("Can I talk to Anka without typing commands?", "You do not need the commands"),
    ("How do I show Anka one element of a web page?", "Showing Anka an element of a page"),
    ("What is the budget limit per task?", "max_usd_per_task"),
    ("How much did my conversation cost?", "What it cost"),
    ("How do I use Anka inside VS Code?", "In VS Code"),
    ("How do I stop a request that is running?", "Stop the current work"),
    ("How do I set up language servers?", "Language servers"),
    (
        "How do I keep a free model source after its daily limit?",
        "Other free sources can take over",
    ),
]
# Held apart while the ranking was made, to see that it does not fit only the questions above.
# For 0.42 the guide itself got a plainer first sentence on speaking and on Ctrl+B.
MORE = [
    ("How do I take back the last change?", "/undo"),
    ("How can I speak instead of typing?", "/voice"),
    ("How do I share a conversation with a friend?", "/share"),
    ("Can I watch my work from my phone?", "anka phone"),
    ("How do I keep a conversation at the top of the list?", "/pin"),
    ("How do I send a running command to the background?", "Ctrl+B"),
    ("How do I change the status line?", "status_line"),
    ("How do I review a pull request?", "/review"),
    ("How do I switch to another model?", "/model"),
    ("How do I make a private conversation?", "private"),
    ("How do I open the chat on the full screen?", "/full"),
    ("How do I sync my notes to another computer?", "anka sync"),
    ("How do I copy only the code of an answer?", "/copy code"),
    ("How do I make Anka remember something?", "/remember"),
]
# The measured result for the guide of 0.40: 16 of 20 and 13 of 14. The guide grows, so one may go.
FLOOR = 16
MORE_FLOOR = 12


def test_the_right_part_is_in_the_answer_for_most_questions():
    hits = [question for question, phrase in CASES if phrase in answer(question)]
    assert len(hits) >= FLOOR, f"{len(hits)} of {len(CASES)} found"


def test_questions_that_the_ranking_was_not_chosen_on_are_answered_too():
    hits = [question for question, phrase in MORE if phrase in answer(question)]
    assert len(hits) >= MORE_FLOOR, f"{len(hits)} of {len(MORE)} found"
