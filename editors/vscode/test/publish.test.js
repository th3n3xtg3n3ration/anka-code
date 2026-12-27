// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The pack and publish script, with the programs replaced: no package is made, nothing is sent.
const assert = require('node:assert')
const test = require('node:test')
const { publish } = require('../scripts/publish')

function recorder(codes = {}) {
  const calls = []
  const start = async (program, args, env) => {
    calls.push({ program, args, env })
    return codes[args.includes('publish') ? 'publish' : 'package'] ?? 0
  }
  return { calls, start }
}

test('without a token it packs, says that nothing is published, and stops', async () => {
  const { calls, start } = recorder()
  const lines = []
  const result = await publish({ env: {}, run: start, log: (line) => lines.push(line) })
  assert.deepEqual(result, { packed: true, published: [] })
  assert.equal(calls.length, 1)
  assert.ok(calls[0].args.includes('package'))
  assert.match(lines.join('\n'), /nothing was published/)
})

test('a token publishes to its store only, and keeps the token off the command line', async () => {
  const { calls, start } = recorder()
  const result = await publish({ env: { VSCE_PAT: 'secret-marketplace', OVSX_PAT: 'secret-open' }, run: start, log() {} })
  assert.deepEqual(result.published, ['marketplace', 'open-vsx'])
  const publishing = calls.filter((call) => call.args.includes('publish') || call.args.includes('ovsx'))
  assert.equal(publishing.length, 2)
  for (const call of calls) {
    assert.doesNotMatch(call.args.join(' '), /secret-/, 'the token is never an argument')
  }
  assert.equal(publishing[0].env.VSCE_PAT, 'secret-marketplace')
  assert.equal(publishing[1].env.OVSX_PAT, 'secret-open')
})

test('one store only: the other token is not used', async () => {
  const { calls, start } = recorder()
  const result = await publish({ env: { OVSX_PAT: 'x' }, run: start, log() {} })
  assert.deepEqual(result.published, ['open-vsx'])
  assert.equal(calls.filter((call) => call.args.includes('@vscode/vsce') && call.args.includes('publish')).length, 0)
  assert.equal(calls.filter((call) => call.args.includes('ovsx')).length, 1)
})

test('a package that cannot be made is not published', async () => {
  const { calls, start } = recorder({ package: 1 })
  await assert.rejects(publish({ env: { VSCE_PAT: 'x' }, run: start, log() {} }), /nothing was published/)
  assert.equal(calls.length, 1)
})

test('a store that refuses the package stops the run with its name', async () => {
  const { start } = recorder({ publish: 1 })
  await assert.rejects(publish({ env: { VSCE_PAT: 'x', OVSX_PAT: 'y' }, run: start, log() {} }), /Marketplace refused/)
})
