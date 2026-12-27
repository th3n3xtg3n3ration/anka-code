// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The client against the real `anka acp`: the handshake and a session, with no model and no key.
const assert = require('node:assert')
const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const { AcpClient } = require('../acp')

const checkout = path.resolve(__dirname, '..', '..', '..')
const python = process.env.ANKA_TEST_PYTHON || 'python3'
const code = 'import sys; from anka.cli.main import main; main()'

function usable() {
  try {
    execFileSync(python, ['-c', 'import anka.cli.main'], { cwd: os.tmpdir(), env: { ...process.env, PYTHONPATH: checkout }, stdio: 'ignore' })
    return true
  } catch {
    return false
  }
}

const skip = usable() ? false : 'Python with this checkout is not available'

test('anka acp starts, answers the handshake, and opens a session in a folder', { skip, timeout: 120_000 }, async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'anka-acp-'))
  const project = path.join(folder, 'project')
  fs.mkdirSync(project)
  const env = {
    ...process.env,
    PYTHONPATH: checkout,
    PYTHON_KEYRING_BACKEND: 'keyring.backends.null.Keyring',
    ANKA_CONFIG_DIR: path.join(folder, 'config'),
  }
  for (const name of ['ANTHROPIC_API_KEY', 'OPENROUTER_API_KEY']) delete env[name]
  const agent = new AcpClient({
    command: python,
    args: ['-c', code, 'acp'],
    cwd: os.tmpdir(),
    env,
  }).open()
  try {
    const init = await agent.initialize()
    assert.equal(init.protocolVersion, 1)
    assert.equal(init.agentInfo.name, 'anka-code')
    assert.deepEqual(init.authMethods, [], 'no sign-in is offered to an editor')
    const session = await agent.newSession(project)
    assert.equal(typeof session.sessionId, 'string')
    assert.ok(session.modes && session.modes.currentModeId)
  } finally {
    agent.close()
  }
})
