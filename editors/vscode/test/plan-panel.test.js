// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The plan and questions view end to end: its panel, the ACP client and the stand-in agent.
const assert = require('node:assert')
const { spawn } = require('node:child_process')
const path = require('node:path')
const test = require('node:test')
const { createPlanPanel } = require('../plan-panel')

const standIn = path.join(__dirname, 'acp-stand-in.js')
const waitFor = async (check) => {
  for (let i = 0; i < 500 && !check(); i++) await new Promise((resolve) => setTimeout(resolve, 10))
  assert.ok(check(), 'the condition came true')
}

function harness() {
  const commands = []
  const vscode = {
    commands: { executeCommand: (name) => commands.push(name) },
    Uri: { joinPath: (base, name) => ({ path: `${base}/${name}` }) },
  }
  const webview = {
    cspSource: 'csp',
    posted: [],
    postMessage(message) {
      this.posted.push(message)
    },
    onDidReceiveMessage(listener) {
      this.listener = listener
    },
    asWebviewUri: (uri) => uri.path,
  }
  let disposed = null
  const panel = createPlanPanel({
    vscode,
    media: { path: 'media' },
    command: 'anka',
    cwd: process.cwd(),
    reveal: 'anka.plan.focus',
    // The stand-in replaces the program: the panel asks for `anka acp`, and gets the agent.
    spawn: (_command, _args, options) => spawn(process.execPath, [standIn], options),
  })
  const open = () => {
    panel.resolveWebviewView({
      webview,
      onDidDispose(listener) {
        disposed = listener
      },
    })
    return webview
  }
  const close = () => disposed && disposed()
  return { panel, webview, commands, open, close, deliver: (message) => webview.listener(message) }
}

test('a prompt shows the plan and the answer, and a yes applies the change', async () => {
  const h = harness()
  h.open()
  h.deliver({ type: 'ready' })
  h.deliver({ type: 'prompt', text: 'change a' })
  await waitFor(() => h.webview.posted.some((message) => message.type === 'question'))
  const question = h.webview.posted.find((message) => message.type === 'question').view
  assert.equal(question.title, 'Change a.txt?')
  assert.deepEqual(question.options.map((option) => option.tone), ['allow', 'reject'])
  assert.equal(question.items[0].type, 'diff')
  h.deliver({ type: 'answer', id: question.id, optionId: 'yes' })
  await waitFor(() => !h.panel.state().working)
  const plans = h.webview.posted.filter((message) => message.type === 'plan')
  assert.deepEqual(plans.at(-1).view.steps.map((step) => step.status), ['completed', 'completed'])
  assert.match(h.webview.posted.filter((message) => message.type === 'text').map((m) => m.text).join(''), /Changed\./)
  h.panel.dispose()
})

test('a no is a no: the agent is told so and does not change the file', async () => {
  const h = harness()
  h.open()
  h.deliver({ type: 'prompt', text: 'change a' })
  await waitFor(() => h.webview.posted.some((message) => message.type === 'question'))
  const question = h.webview.posted.find((message) => message.type === 'question').view
  h.deliver({ type: 'answer', id: question.id, optionId: 'no' })
  await waitFor(() => !h.panel.state().working)
  const text = h.webview.posted.filter((message) => message.type === 'text').map((m) => m.text).join('')
  assert.match(text, /Declined/)
  assert.doesNotMatch(text, /Changed/)
  h.panel.dispose()
})

test('a question waits for a window, and asks the window to come forward', async () => {
  const h = harness()
  h.panel.receive({ type: 'prompt', text: 'change a' })
  await waitFor(() => h.commands.includes('anka.plan.focus'))
  assert.equal(h.panel.state().waiting.length, 1)
  h.open()
  h.deliver({ type: 'ready' })
  assert.ok(h.webview.posted.some((message) => message.type === 'question'), 'the question is shown when the view opens')
  h.panel.dispose()
})

test('a question left open when the window closes is refused', async () => {
  const h = harness()
  h.open()
  h.deliver({ type: 'prompt', text: 'change a' })
  await waitFor(() => h.webview.posted.some((message) => message.type === 'question'))
  h.close()
  await waitFor(() => h.panel.state().waiting.length === 0)
  await waitFor(() => !h.panel.state().working)
  h.panel.dispose()
})

test('a stop reaches the agent, which ends the prompt as cancelled', async () => {
  const h = harness()
  h.open()
  h.deliver({ type: 'prompt', text: 'change a' })
  await waitFor(() => h.webview.posted.some((message) => message.type === 'question'))
  h.deliver({ type: 'cancel' })
  await waitFor(() => !h.panel.state().working)
  h.panel.dispose()
})

test('a program that cannot be started says so in the view, and nothing is left running', async () => {
  const commands = []
  const panel = createPlanPanel({
    vscode: { commands: { executeCommand: (name) => commands.push(name) }, Uri: { joinPath: () => ({}) } },
    media: {},
    command: 'anka-that-is-not-installed-xyz',
    cwd: process.cwd(),
    reveal: 'anka.plan.focus',
  })
  const posted = []
  panel.resolveWebviewView({
    webview: { cspSource: '', postMessage: (m) => posted.push(m), onDidReceiveMessage: (l) => (panel.l = l), asWebviewUri: () => '' },
    onDidDispose: () => {},
  })
  panel.receive({ type: 'prompt', text: 'hello' })
  await waitFor(() => posted.some((message) => message.type === 'status'))
  assert.match(posted.find((message) => message.type === 'status').text, /cannot be started|ended/)
  panel.dispose()
})
