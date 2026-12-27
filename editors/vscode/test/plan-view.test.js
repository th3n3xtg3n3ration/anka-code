// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The plan and questions view: its data, its page, and its script run in node with a fake DOM.
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')
const { diffLines, page, planView, questionView, MAX_SHOWN } = require('../plan-view')
const { loadWebview } = require('./fake-dom')

const media = path.join(__dirname, '..', 'media')
const script = fs.readFileSync(path.join(media, 'plan.js'), 'utf8')
const ids = ['steps', 'plan-empty', 'questions', 'answer-text', 'request', 'send', 'stop', 'status', 'composer']

test('a plan shows each step with its state, and unknown states count as waiting', () => {
  const view = planView([
    { content: 'Read a.txt', status: 'completed' },
    { content: 'Change a.txt', status: 'in_progress' },
    { content: 'Test', status: 'surprise' },
  ])
  assert.deepEqual(view.steps.map((step) => [step.status, step.label]), [
    ['completed', 'Done'],
    ['in_progress', 'Working'],
    ['pending', 'Waiting'],
  ])
  assert.equal(view.done, 1)
  assert.deepEqual(planView(null).steps, [])
})

test('a diff is shown line by line in order, with the lines that stayed', () => {
  const lines = diffLines('one\ntwo\nthree\n', 'one\nzwei\nthree\nfour\n')
  assert.deepEqual(
    lines.map((line) => `${line.kind} ${line.text}`),
    ['same one', 'del two', 'add zwei', 'same three', 'add four', 'same '],
  )
  const fresh = diffLines(null, 'new\n')
  assert.ok(fresh.length > 0 && fresh.every((line) => line.kind === 'add'))
})

test('a question shows its whole diff, its options, and a yes only when it is seen whole', () => {
  const request = {
    toolCall: {
      title: 'Change a.txt?',
      kind: 'edit',
      content: [{ type: 'diff', path: 'a.txt', oldText: 'one\n', newText: 'uno\n' }],
    },
    options: [
      { optionId: 'yes', name: 'Yes', kind: 'allow_once' },
      { optionId: 'always', name: 'Always', kind: 'allow_always' },
      { optionId: 'no', name: 'No', kind: 'reject_once' },
      { optionId: 'x'.repeat(200), name: 'Bad id', kind: 'allow_once' },
    ],
  }
  const view = questionView(request, 7)
  assert.equal(view.id, 7)
  assert.deepEqual(view.options.map((option) => [option.optionId, option.tone]), [
    ['yes', 'allow'],
    ['always', 'allow'],
    ['no', 'reject'],
  ])
  assert.equal(view.items[0].type, 'diff')
  const huge = { ...request, toolCall: { ...request.toolCall, content: [{ type: 'content', content: { type: 'text', text: 'x'.repeat(MAX_SHOWN + 1) } }] } }
  const cut = questionView(huge, 8)
  assert.equal(cut.cut, true)
  assert.deepEqual(cut.options.map((option) => option.tone), ['reject'], 'a yes is not offered for what cannot be seen')
})

test('the page has no inline code, a strict policy, and the theme style', () => {
  const html = page({ nonce: 'abc', source: 'vscode-resource:', media: (name) => `vscode-resource:/${name}` })
  // Quotes in the policy are written as character references; the browser reads them back.
  assert.match(html.replace(/&#39;/g, "'"), /script-src 'nonce-abc'/)
  assert.doesNotMatch(html, /unsafe-inline/)
  assert.match(html, /<script nonce="abc" src="vscode-resource:\/plan.js">/)
  assert.doesNotMatch(html, /<script>(?!\s*<\/script>)/)
  assert.match(html, /plan\.css/)
})

test('the script never builds markup from text', () => {
  const code = script.replace(/\/\/.*$/gm, '') // Comments may say what is not done.
  assert.doesNotMatch(code, /innerHTML|outerHTML|insertAdjacentHTML|document\.write/)
})

test('the script shows the plan, and a question with its buttons, and sends the choice', () => {
  const view = loadWebview(script, ids)
  view.send({ type: 'plan', view: planView([{ content: '<b>Read</b>', status: 'completed' }]) })
  assert.equal(view.byId('steps').children.length, 1)
  assert.equal(view.byId('steps').textContent.includes('<b>Read</b>'), true, 'markup stays text')
  view.send({
    type: 'question',
    view: questionView(
      {
        toolCall: { title: 'Run <img src=x>?', kind: 'execute', content: [{ type: 'diff', path: 'a.txt', oldText: 'a\n', newText: 'b\n' }] },
        options: [
          { optionId: 'yes', name: 'Yes', kind: 'allow_once' },
          { optionId: 'no', name: 'No', kind: 'reject_once' },
        ],
      },
      3,
    ),
  })
  const questions = view.byId('questions')
  assert.equal(questions.children.length, 1)
  assert.match(questions.textContent, /Run <img src=x>\?/)
  const card = questions.children[0]
  const buttons = card.children.find((child) => child.className === 'row').children
  assert.deepEqual(buttons.map((button) => button.dataset.option), ['yes', 'no'])
  buttons[0].click()
  assert.deepEqual(view.posted.at(-1), { type: 'answer', id: 3, optionId: 'yes' })
  assert.equal(buttons[1].disabled, true, 'one answer only')
  buttons[1].click()
  assert.equal(view.posted.filter((message) => message.type === 'answer').length, 1)
})

test('Escape says no to the question that waits, and nothing else decides by keys', () => {
  const view = loadWebview(script, ids)
  view.send({
    type: 'question',
    view: questionView({ toolCall: { title: 'Q', content: [] }, options: [{ optionId: 'no', name: 'No', kind: 'reject_once' }] }, 5),
  })
  view.document.dispatch('keydown', { key: 'y' })
  assert.equal(view.posted.length, 1, 'only the ready message so far')
  view.document.dispatch('keydown', { key: 'Escape' })
  assert.deepEqual(view.posted.at(-1), { type: 'answer', id: 5, optionId: 'no' })
})

test('the agent text is written as it comes, and a prompt is sent once, with Enter', () => {
  const view = loadWebview(script, ids)
  view.send({ type: 'text', text: 'Hello ' })
  view.send({ type: 'text', text: '<i>there</i>' })
  assert.equal(view.byId('answer-text').textContent, 'Hello <i>there</i>')
  view.byId('request').value = '  change a  '
  view.byId('request').dispatch('keydown', { key: 'Enter' })
  assert.deepEqual(view.posted.at(-1), { type: 'prompt', text: 'change a' })
  assert.equal(view.byId('request').value, '')
  view.byId('request').dispatch('keydown', { key: 'Enter', shiftKey: true })
  assert.equal(view.posted.filter((message) => message.type === 'prompt').length, 1)
})

test('while the agent works the send is off and Stop is on', () => {
  const view = loadWebview(script, ids)
  view.send({ type: 'busy', busy: true })
  assert.equal(view.byId('send').disabled, true)
  assert.equal(view.byId('stop').hidden, false)
  view.byId('stop').click()
  assert.deepEqual(view.posted.at(-1), { type: 'cancel' })
})
