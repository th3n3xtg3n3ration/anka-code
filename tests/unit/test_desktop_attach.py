# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The box's files in the page: choosing, the chips, and what a failed send gives back.

Like test_desktop_steps.py, app.js runs in node with an empty stand-in for the page; the test
adds a line that hands out the functions under test, and the shipped file is not changed.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from anka.desktop.page import PAGE_DIR
from anka.desktop.texts import TEXTS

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
const cache = {}
const element = (tag) => ({
  tag, attrs: {}, children: [], textContent: '', className: '', listeners: {},
  setAttribute(name, value) { this.attrs[name] = String(value) },
  append(...kids) { this.children.push(...kids) },
  addEventListener(type, fn) { this.listeners[type] = fn },
})
globalThis.document = {
  getElementById: (id) => (cache[id] ||= stub()),
  createElement: (tag) => element(tag),
  querySelectorAll: () => [], querySelector: () => stub(), addEventListener() {},
  documentElement: stub(), body: stub(), activeElement: element("body"),
}
globalThis.window = { addEventListener() {}, dispatchEvent() {}, location: { hash: '' } }
globalThis.location = { hash: '' }
globalThis.Event = function () {}
globalThis.FileReader = class {
  readAsDataURL(file) {
    file.arrayBuffer().then((buffer) => {
      this.result = `data:${file.type};base64,${Buffer.from(buffer).toString('base64')}`
      this.onload()
    })
  }
}
"""
SCENARIO = """
const { addFiles, renderAttachments, submit, state } = globalThis.__anka
state.texts = globalThis.__texts
const box = {
  hidden: true, children: [],
  replaceChildren(...kids) { this.children = kids },
}
cache.attachments = box
const composer = { handlers: {}, addEventListener(type, fn) { this.handlers[type] = fn } }
cache.composer = composer
const ask = cache.ask
const calls = []
let answer = () => ({ ok: true })
window.pywebview = { api: { call: async (name, args) => { calls.push([name, args]); return answer(name, args) } } }
const chipNames = () => box.children.map((chip) => chip.children[0].textContent)
const out = {}
const run = async () => {
  state.selected = { kind: 'conversation', root: '/project', id: 'c1' }
  await addFiles([
    new File([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])], 'shot.png', { type: 'image/png' }),
    new File(['plain'], 'notes.txt', { type: 'text/plain' }),
    new File([Buffer.from('%PDF-1.4')], 'spec', { type: 'application/pdf' }),
  ])
  out.afterChoice = { files: state.attachments.map((file) => file.name), error: state.sendError }
  out.chips = chipNames()
  out.hiddenBox = box.hidden
  out.removeLabel = box.children[0].children[1].attrs['aria-label']
  box.children[0].children[1].listeners.click()
  out.afterRemove = state.attachments.map((file) => file.name)
  renderAttachments()
  out.chipsAfterRemove = chipNames()
  await addFiles([new File([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])], 'a.png', { type: 'image/png' })])
  // A send that the window refuses: the files come back into the box, and the text too.
  answer = (name) => (name === 'send' ? { ok: false, error: 'The engine is not running' } : { ok: true })
  ask.value = 'Look at it'
  await submit({ preventDefault() {} })
  out.refused = { error: state.sendError, files: state.attachments.map((file) => file.name), sent: calls.filter((call) => call[0] === 'send').map((call) => call[1].attachments.map((file) => file.name)) }
  // The same send, accepted: the box is empty and the files went with the message.
  answer = () => ({ ok: true })
  ask.value = 'Look at it'
  await submit({ preventDefault() {} })
  out.accepted = { error: state.sendError, files: state.attachments.length, sent: calls.filter((call) => call[0] === 'send').map((call) => call[1].attachments.map((file) => file.name)).at(-1) }
  console.log(JSON.stringify(out))
}
run()
"""


def _run_page_script() -> dict:
    source = (PAGE_DIR / "app.js").read_text(encoding="utf-8")
    cut = source.rindex("})()")
    hooked = (
        source[:cut]
        + "globalThis.__anka = { addFiles, renderAttachments, submit, state };\n"
        + source[cut:]
    )
    texts = "globalThis.__texts = " + json.dumps(TEXTS) + ";\n"
    program = STUB + ";\n" + texts + hooked + ";\n" + SCENARIO
    result = subprocess.run(
        [NODE, "-"], input=program, capture_output=True, encoding="utf-8", check=True
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_files_are_kept_only_when_they_are_pictures_or_pdfs_and_shown_as_chips():
    out = _run_page_script()
    assert out["afterChoice"]["files"] == ["shot.png", "spec"]
    assert out["afterChoice"]["error"] == "notes.txt is not a picture, a PDF or an Office file"
    assert out["chips"] == ["shot.png", "spec"]
    assert out["hiddenBox"] is False
    assert out["removeLabel"] == "Remove shot.png"


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_a_chip_removes_its_file_and_the_box_shows_what_is_left():
    out = _run_page_script()
    assert out["afterRemove"] == ["spec"]
    assert out["chipsAfterRemove"] == ["spec"]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_a_refused_send_gives_the_files_and_the_text_back_and_an_accepted_one_clears_them():
    out = _run_page_script()
    assert out["refused"]["error"] == "The engine is not running"
    assert out["refused"]["files"] == ["spec", "a.png"]
    assert out["refused"]["sent"][0] == ["spec", "a.png"]
    assert out["accepted"]["error"] == ""
    assert out["accepted"]["files"] == 0
    assert out["accepted"]["sent"] == ["spec", "a.png"]
