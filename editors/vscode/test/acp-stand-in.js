#!/usr/bin/env node
// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Stands in for `anka acp`: the same messages, driven by the text of the prompt. No model.
const readline = require('node:readline')

const send = (message) => process.stdout.write(`${JSON.stringify({ jsonrpc: '2.0', ...message })}\n`)
const waiting = new Map()
let sessionFor = null
let cancelled = false

function plan(...entries) {
  send({
    method: 'session/update',
    params: {
      sessionId: 's1',
      update: { sessionUpdate: 'plan', entries: entries.map(([content, status]) => ({ content, priority: 'medium', status })) },
    },
  })
}

function say(text) {
  send({ method: 'session/update', params: { sessionId: 's1', update: { sessionUpdate: 'agent_message_chunk', content: { type: 'text', text } } } })
}

async function prompt(id, text) {
  cancelled = false
  plan(['Read a.txt', 'in_progress'], ['Change a.txt', 'pending'])
  say('Working on it. ')
  if (text.includes('unknown')) {
    // The client refuses a method it does not know; the agent says so and goes on.
    const answer = await new Promise((resolve) => {
      waiting.set(901, resolve)
      send({ id: 901, method: 'fs/read_text_file', params: { sessionId: 's1', path: 'a.txt' } })
    })
    say(answer.error ? 'refused. ' : 'allowed. ')
  }
  if (!text.includes('no question')) {
    const answer = await new Promise((resolve) => {
      waiting.set(900, resolve)
      send({
        id: 900,
        method: 'session/request_permission',
        params: {
          sessionId: 's1',
          toolCall: {
            toolCallId: 'c1',
            title: 'Change a.txt?',
            kind: 'edit',
            status: 'pending',
            content: [{ type: 'diff', path: '/project/a.txt', oldText: 'one\ntwo\n', newText: 'one\nzwei\n' }],
          },
          options: [
            { optionId: 'yes', name: 'Yes', kind: 'allow_once' },
            { optionId: 'no', name: 'No, stop here', kind: 'reject_once' },
          ],
        },
      })
    })
    const outcome = answer.result && answer.result.outcome
    if (outcome && outcome.outcome === 'selected' && outcome.optionId === 'yes') {
      plan(['Read a.txt', 'completed'], ['Change a.txt', 'completed'])
      say('Changed.')
    } else {
      say('Declined.')
    }
  }
  if (cancelled) {
    send({ id, result: { stopReason: 'cancelled' } })
    return
  }
  send({ id, result: { stopReason: 'end_turn' } })
}

const lines = readline.createInterface({ input: process.stdin, crlfDelay: Infinity })
lines.on('line', (line) => {
  let message
  try {
    message = JSON.parse(line)
  } catch {
    return
  }
  if (message.id !== undefined && message.method === undefined) {
    const resolve = waiting.get(message.id)
    if (resolve) {
      waiting.delete(message.id)
      resolve(message)
    }
    return
  }
  if (message.method === 'session/cancel') {
    cancelled = true
    const resolve = waiting.get(900)
    if (resolve) {
      waiting.delete(900)
      resolve({ result: { outcome: { outcome: 'cancelled' } } })
    }
    return
  }
  if (message.method === 'initialize') send({ id: message.id, result: { protocolVersion: 1, agentCapabilities: {} } })
  else if (message.method === 'session/new') {
    sessionFor = message.params && message.params.cwd
    send({ id: message.id, result: { sessionId: 's1', modes: { currentModeId: 'ask', availableModes: [] } } })
  } else if (message.method === 'session/prompt') {
    const text = message.params.prompt.map((block) => block.text).join(' ')
    prompt(message.id, text).catch(() => {})
  } else if (message.id !== undefined) {
    send({ id: message.id, error: { code: -32601, message: 'Method not found' } })
  }
})
process.stdin.on('end', () => process.exit(0))
module.exports = { sessionFor: () => sessionFor }
