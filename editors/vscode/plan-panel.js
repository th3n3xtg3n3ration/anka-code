// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The plan and questions view of the editor: one Agent Client Protocol session with `anka acp`,
// its plan shown as steps, and each question of the agent waiting for a button of the user.
// Questions with no answer are refused when the view closes: a question nobody sees is a no.
const crypto = require('node:crypto')
const { AcpClient } = require('./acp')
const { page, planView, questionView } = require('./plan-view')

const CLIP = 20_000

/**
 * @param {object} options
 * @param {object} options.vscode The editor's API; only the webview and commands are used.
 * @param {object} options.media The folder of the webview's files (a vscode.Uri).
 * @param {string} options.command The program, anka by default.
 * @param {string} options.cwd The folder of the project.
 * @param {string} options.reveal Command that brings the view forward.
 * @param {Function} [options.spawn] Replaced by tests.
 */
function createPlanPanel({ vscode, media, command, cwd, env, reveal, spawn }) {
  let view = null
  let ready = false
  let client = null
  let sessionId = null
  let working = false
  let lastPlan = null
  const questions = new Map() // id -> { view, resolve }
  let nextQuestion = 1

  const post = (message) => view?.webview.postMessage(message)

  function agent() {
    if (!client) {
      client = new AcpClient({ command, cwd, env, spawn, onUpdate, onPermission: askUser }).open()
    }
    return client
  }

  async function session() {
    if (sessionId) return sessionId
    const connected = agent()
    await connected.initialize()
    sessionId = (await connected.newSession(cwd)).sessionId
    return sessionId
  }

  function onUpdate(update) {
    if (update.sessionUpdate === 'plan') {
      lastPlan = planView(update.entries)
      post({ type: 'plan', view: lastPlan })
    } else if (update.sessionUpdate === 'agent_message_chunk' && typeof update.content?.text === 'string') {
      post({ type: 'text', text: update.content.text.slice(0, CLIP) })
    }
  }

  function askUser(request) {
    const id = nextQuestion++
    const shown = questionView(request, id)
    return new Promise((resolve) => {
      questions.set(id, { view: shown, resolve })
      post({ type: 'question', view: shown })
      // Brings the view forward, so that the question is seen; it waits until it is.
      vscode.commands.executeCommand(reveal)
    })
  }

  function answer(id, optionId) {
    const waiting = questions.get(id)
    if (!waiting) return
    questions.delete(id)
    waiting.resolve(optionId)
    post({ type: 'answered', id })
  }

  async function prompt(text) {
    if (working || !text.trim()) return
    working = true
    post({ type: 'busy', busy: true })
    post({ type: 'turn', text: `› ${text.slice(0, CLIP)}` })
    try {
      const id = await session()
      await agent().prompt(id, text)
    } catch (error) {
      post({ type: 'status', text: String(error.message || 'Anka stopped') })
    } finally {
      working = false
      post({ type: 'busy', busy: false })
    }
  }

  function receive(message) {
    if (!message || typeof message !== 'object') return
    if (message.type === 'ready') {
      ready = true
      post({ type: 'busy', busy: working })
      if (lastPlan) post({ type: 'plan', view: lastPlan })
      for (const { view: shown } of questions.values()) post({ type: 'question', view: shown })
    } else if (message.type === 'prompt' && typeof message.text === 'string') {
      prompt(message.text)
    } else if (message.type === 'answer') {
      answer(message.id, String(message.optionId))
    } else if (message.type === 'cancel' && sessionId && client) {
      client.cancel(sessionId)
    }
  }

  function resolveWebviewView(given) {
    view = given
    ready = false
    view.webview.options = { enableScripts: true, localResourceRoots: [media] }
    view.webview.onDidReceiveMessage(receive)
    view.onDidDispose(() => {
      if (view !== given) return
      view = null
      ready = false
      // Each question left open is refused, not left to wait for a window nobody opens.
      for (const id of [...questions.keys()]) answer(id, '')
    })
    view.webview.html = page({
      nonce: crypto.randomBytes(16).toString('base64'),
      source: view.webview.cspSource,
      media: (name) => view.webview.asWebviewUri(vscode.Uri.joinPath(media, name)),
    })
  }

  function dispose() {
    for (const id of [...questions.keys()]) answer(id, '')
    client?.close()
    client = null
    sessionId = null
  }

  return {
    resolveWebviewView,
    receive,
    dispose,
    /** For the tests: whether the view has loaded its script, and the questions waiting. */
    state: () => ({ ready, working, waiting: [...questions.keys()], sessionId }),
  }
}

module.exports = { createPlanPanel }
