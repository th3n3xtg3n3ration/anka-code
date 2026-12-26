# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The steps of an answer in the page: the sentences between actions, and the groups they form.

app.js runs inside its own function and needs a page. The test loads it in node with an empty
stand-in for the page, and adds one line that hands out the functions under test. The shipped
file is not changed.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from anka.desktop.page import PAGE_DIR

NODE = shutil.which("node")
STUB = """
const stub = () => new Proxy(function () {}, {
  get(target, key) {
    if (key === Symbol.toPrimitive) return () => ''
    if (key === 'then') return undefined
    if (key in target) return target[key]
    if (['textContent', 'className', 'value', 'id'].includes(key)) return ''
    if (key === 'dataset') return {}
    if (key === 'children' || key === 'childNodes') return []
    return stub()
  },
  set(target, key, value) { target[key] = value; return true },
  apply() { return stub() },
})
globalThis.document = { getElementById: () => stub(), querySelectorAll: () => [], querySelector: () => stub(), createElement: () => stub(), addEventListener() {}, documentElement: stub(), activeElement: null }
globalThis.window = { addEventListener() {}, dispatchEvent() {}, location: { hash: '' } }
globalThis.location = { hash: '' }
globalThis.Event = function () {}
"""
SCENARIO = """
const { handle, groupSteps, state } = globalThis.__anka
const log = () => state.logs.c
handle({ type: 'said', conversation: 'c', text: 'Reading the cart first.' })
handle({ type: 'step', conversation: 'c', id: 's1', kind: 'read', state: 'done', title: 'cart.py' })
handle({ type: 'said', conversation: 'c', text: 'Now the tests.' })
handle({ type: 'step', conversation: 'c', id: 's2', kind: 'execute', state: 'running', title: 'pytest -q' })
handle({ type: 'said', conversation: 'c', text: 'All done.' })
const noPlan = log().items.map((item) => [item.type, item.intermediate === true])
const steps = log().items.filter((item) => item.type === 'step')
const titles = groupSteps(steps, [], true).map((group) => group.title)
handle({ type: 'plan', conversation: 'd', items: [{ text: 'Write the test', state: 'running' }] })
handle({ type: 'said', conversation: 'd', text: 'Checking the output.' })
handle({ type: 'step', conversation: 'd', id: 's3', kind: 'edit', state: 'done', title: 'test_cart.py' })
const planGroups = groupSteps(state.logs.d.items.filter((item) => item.type === 'step'), state.logs.d.plan, true)
console.log(JSON.stringify({ noPlan, titles, plan: planGroups.map((group) => [group.title, group.note]) }))
"""


def _run_page_script() -> dict:
    source = (PAGE_DIR / "app.js").read_text(encoding="utf-8")
    cut = source.rindex("})()")
    hooked = source[:cut] + "globalThis.__anka = { handle, groupSteps, state };\n" + source[cut:]
    program = STUB + ";\n" + hooked + ";\n" + SCENARIO
    # From standard input: Windows takes no command as long as the page's script.
    result = subprocess.run(
        [NODE, "-"], input=program, capture_output=True, encoding="utf-8", check=True
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_a_sentence_between_actions_is_the_title_of_its_group_and_is_not_in_the_flow():
    found = _run_page_script()
    # The sentences before an action are kept with it; the last one stays in the flow.
    assert found["noPlan"] == [
        ["said", True],
        ["step", False],
        ["said", True],
        ["step", False],
        ["said", False],
    ]
    # Without a plan each sentence starts a group and is its title.
    assert found["titles"] == ["Reading the cart first.", "Now the tests."]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_with_a_plan_the_sentence_is_a_note_under_the_plan_step_and_not_a_claim_of_done():
    found = _run_page_script()
    # The plan step keeps its own state; the sentence is only a note.
    assert found["plan"] == [["Write the test", "Checking the output."]]


def test_a_step_keeps_the_end_of_its_output_for_the_test_counts():
    from anka.desktop.api import _result_of

    # The output is cut at its head for the page; the summary of a test run is at its end.
    text = (
        "\n".join(f"line {number}" for number in range(2000))
        + "\n==== 12 passed, 1 failed in 0.4s ===="
    )
    content = [{"type": "content", "content": {"type": "text", "text": text}}]
    assert _result_of(content).endswith("12 passed, 1 failed in 0.4s ====")
    assert len(_result_of(content)) <= 600
    assert _result_of(None) == ""
