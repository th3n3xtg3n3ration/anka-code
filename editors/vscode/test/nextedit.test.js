// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
const assert = require('node:assert')
const test = require('node:test')

const { isPrivate, parseSuggestion, requestFor, suggestionAllowed } = require('../nextedit')

const local = 'ollama/qwen-local'

test('off unless the user switched it on', () => {
  assert.deepStrictEqual(suggestionAllowed({ enabled: undefined, model: local, file: 'a.py' }), {
    ok: false,
    reason: 'off',
  })
  assert.strictEqual(suggestionAllowed({ enabled: false, model: local, file: 'a.py' }).ok, false)
})

test('only a model on this computer', () => {
  for (const model of ['openrouter/free', 'claude-sonnet-5-6', '', 'ollama', 'ollama-evil/x']) {
    assert.strictEqual(suggestionAllowed({ enabled: true, model, file: 'a.py' }).ok, false, model)
  }
  assert.strictEqual(suggestionAllowed({ enabled: true, model: local, file: 'a.py' }).ok, true)
})

test('private and secret-named files are never sent', () => {
  for (const file of [
    '.env',
    'config/.env.local',
    'keys/server.pem',
    'deploy/id_rsa',
    'app/secrets.py',
    'my_credentials.json',
    'tokens/token.txt',
    'x/password.txt',
    '.anka/state.json',
    '.git/config',
    'C:\\proj\\.env',
    'C:\\proj\\id_ed25519',
  ]) {
    assert.strictEqual(isPrivate(file), true, file)
    assert.strictEqual(suggestionAllowed({ enabled: true, model: local, file }).ok, false, file)
  }
  for (const file of ['src/main.py', 'envelope.py', 'keyboard.js', 'docs/shortcuts.md']) {
    assert.strictEqual(isPrivate(file), false, file)
  }
})

test('the request is cut to size and names only the model and the file', () => {
  const big = 'x'.repeat(10_000)
  const sent = JSON.parse(
    requestFor({ file: 'src/a.py', before: big, after: big, recent: Array(9).fill(big), model: 'ollama/gemma3:4b' }),
  )
  assert.strictEqual(sent.before.length, 4_000)
  assert.strictEqual(sent.after.length, 1_500)
  assert.strictEqual(sent.recent.length, 5)
  assert.ok(sent.recent.every((item) => item.length <= 300))
  assert.deepStrictEqual(Object.keys(sent).sort(), ['after', 'before', 'file', 'model', 'recent'])
})

test('only a text answer is offered; anything else is nothing', () => {
  assert.strictEqual(parseSuggestion('{"text":"    return a + b","reason":""}'), '    return a + b')
  assert.strictEqual(parseSuggestion('{"text":"","reason":"no answer in time"}'), '')
  assert.strictEqual(parseSuggestion('not json'), '')
  assert.strictEqual(parseSuggestion('{"text":5}'), '')
  assert.strictEqual(parseSuggestion(''), '')
})
