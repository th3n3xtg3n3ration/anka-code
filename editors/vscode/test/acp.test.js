// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The ACP client against the stand-in agent: the same messages as `anka acp`, no model.
const assert = require('node:assert')
const path = require('node:path')
const test = require('node:test')
const { AcpClient, AcpError } = require('../acp')

const standIn = path.join(__dirname, 'acp-stand-in.js')
const client = (options = {}) =>
  new AcpClient({ command: process.execPath, args: [standIn], ...options }).open()
const waitFor = async (check) => {
  for (let i = 0; i < 500 && !check(); i++) await new Promise((resolve) => setTimeout(resolve, 10))
  assert.ok(check(), 'the condition came true')
}

test('the handshake gives a session, and the plan and the text come as updates', async () => {
  const updates = []
  const agent = client({ onUpdate: (update) => updates.push(update), onPermission: async () => 'yes' })
  try {
    const init = await agent.initialize()
    assert.equal(init.protocolVersion, 1)
    const { sessionId } = await agent.newSession(process.cwd())
    assert.equal(sessionId, 's1')
    const done = await agent.prompt(sessionId, 'change a')
    assert.equal(done.stopReason, 'end_turn')
    const kinds = updates.map((update) => update.sessionUpdate)
    assert.ok(kinds.includes('plan') && kinds.includes('agent_message_chunk'))
    const last = updates.filter((update) => update.sessionUpdate === 'plan').at(-1)
    assert.deepEqual(last.entries.map((entry) => entry.status), ['completed', 'completed'])
  } finally {
    agent.close()
  }
})

test('the answer to a question is sent as the option chosen, and a no is a no', async () => {
  const asked = []
  const agent = client({
    onPermission: async (params) => {
      asked.push(params)
      return 'no'
    },
  })
  try {
    await agent.initialize()
    const { sessionId } = await agent.newSession(process.cwd())
    await agent.prompt(sessionId, 'change a')
    assert.equal(asked.length, 1)
    assert.equal(asked[0].toolCall.title, 'Change a.txt?')
    assert.deepEqual(asked[0].options.map((option) => option.optionId), ['yes', 'no'])
  } finally {
    agent.close()
  }
})

test('an option that was not offered, or no answer at all, is answered as cancelled', async () => {
  const seen = []
  const agent = client({
    onPermission: async () => 'made-up-option',
    onUpdate: (update) => seen.push(update),
  })
  try {
    await agent.initialize()
    const { sessionId } = await agent.newSession(process.cwd())
    await agent.prompt(sessionId, 'change a')
    const text = seen.filter((update) => update.sessionUpdate === 'agent_message_chunk').map((u) => u.content.text).join('')
    assert.match(text, /Declined/)
    assert.doesNotMatch(text, /Changed/)
  } finally {
    agent.close()
  }
})

test('a question whose answer fails is cancelled, and the agent goes on', async () => {
  const agent = client({
    onPermission: async () => {
      throw new Error('the window is gone')
    },
  })
  try {
    await agent.initialize()
    const { sessionId } = await agent.newSession(process.cwd())
    const done = await agent.prompt(sessionId, 'change a')
    assert.equal(done.stopReason, 'end_turn')
  } finally {
    agent.close()
  }
})

test('a request the client does not know gets an error, and the agent goes on', async () => {
  const agent = client({ onPermission: async () => 'no' })
  try {
    await agent.initialize()
    const { sessionId } = await agent.newSession(process.cwd())
    const done = await agent.prompt(sessionId, 'unknown and no question')
    assert.equal(done.stopReason, 'end_turn')
  } finally {
    agent.close()
  }
})

test('a cancel stops the prompt, and the agent says so', async () => {
  const agent = client({ onPermission: () => new Promise(() => {}) })
  try {
    await agent.initialize()
    const { sessionId } = await agent.newSession(process.cwd())
    const answered = agent.prompt(sessionId, 'change a')
    await waitFor(() => agent.pending.size === 1)
    agent.cancel(sessionId)
    assert.equal((await answered).stopReason, 'cancelled')
  } finally {
    agent.close()
  }
})

test('when the program ends, the requests waiting for it are refused', async () => {
  const agent = new AcpClient({ command: process.execPath, args: ['-e', 'process.exit(0)'] }).open()
  await assert.rejects(agent.initialize(), (error) => error instanceof AcpError)
})

test('a request before the program runs is refused without a crash', async () => {
  const agent = new AcpClient({ command: process.execPath, args: [standIn] })
  await assert.rejects(agent.initialize(), /not running/)
})
