// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
const assert = require('node:assert')
const test = require('node:test')
const { Conversation, accept, addStep, nameOf, page, stepReader, viewOf } = require('../conversation')
const { parseMarkdown, renderMarkdown } = require('../media/markdown')

const outcome = { files: ['a.py'], validation: 'passed' }
const withChange = (talk, asked, more) => {
  const entry = talk.add({ asked })
  entry.change = { state: 'waiting', outcome: { ...outcome, ...more }, items: ['secret'] }
  return entry
}

test('a waiting change outlives many requests', () => {
  const talk = new Conversation()
  const waits = withChange(talk, 'first')
  talk.base = talk.add({ asked: 'the last that worked' })
  for (let i = 0; i < 150; i++) talk.add({ asked: `${i}` })
  assert.equal(talk.entries.length, 100)
  assert.ok(talk.entries.includes(waits) && talk.entries.includes(talk.base))
  assert.deepEqual(talk.waiting(), [waits])
})

test('the choice to go on tells what it builds on', () => {
  const talk = new Conversation()
  assert.deepEqual([talk.next(), talk.hint()], ['new', ''])
  const first = (talk.base = withChange(talk, 'first'))
  assert.deepEqual([talk.next(), talk.hint()], ['continue', ''])
  talk.base = talk.add({ asked: 'something else' })
  assert.match(talk.hint(), /stay as they are/)
  talk.base = first
  first.change.state = 'discarded'
  assert.equal(talk.next(), 'new')
  assert.match(talk.hint(), /brings back/)
})

test('the panel gets no contents, and never a verdict that sounds too good', () => {
  const talk = new Conversation()
  const tone = (more) => viewOf(withChange(talk, 'x', more)).change.tone
  assert.equal(tone(), 'good')
  assert.equal(tone({ validation: 'failed' }), 'bad')
  assert.equal(tone({ validation: 'not_run' }), 'unsure')
  assert.equal(tone({ tests_replaced: true }), 'unsure')
  const view = viewOf(withChange(talk, 'x', { files: Array(60).fill('a.py') }))
  assert.deepEqual([view.change.files.length, view.change.more], [50, 10])
  assert.ok(!JSON.stringify(view).includes('secret'))
  const long = talk.add({ asked: 'x' })
  long.text = 'x'.repeat(200_000)
  assert.deepEqual([viewOf(long).text.length, viewOf(long).cut], [100_000, true])
})

test('steps are read from a log that arrives in pieces', () => {
  const entry = new Conversation().add({ asked: 'x' })
  const read = stepReader((step) => addStep(entry, step))
  for (const text of ['Task\n● Read a', '.txt  3 lines\r\n● Ed', 'it b.txt\n  ● no\n● open']) read(text)
  assert.deepEqual(entry.steps, ['Read a.txt  3 lines', 'Edit b.txt'])
  read('\n● Explored\n  ⎿ Read c.txt\n  ⎿ Searched x\n● Ran ls\n  ⎿ output\n')
  assert.deepEqual(entry.steps.slice(3), ['Read c.txt', 'Searched x', 'Ran ls'])
  for (let i = 0; i < 300; i++) read(`\n● ${i}`)
  assert.equal(entry.steps.length, 200)
})

test('places are named', () => {
  assert.equal(nameOf(null), '')
  assert.equal(nameOf({ file: 'a.py' }), 'a.py')
  assert.equal(nameOf({ file: 'a.py', start: 3, end: 3, text: 'x' }), 'line 3 of a.py')
  assert.equal(nameOf({ file: 'a.py', start: 3, end: 4, text: 'x' }), 'lines 3 to 4 of a.py')
})

test('only known messages are accepted, and only their known fields', () => {
  const good = { type: 'send', text: ' hi ', mode: 'new', about: true }
  assert.deepEqual(accept({ ...good, more: 1 }), { ...good, text: 'hi' })
  assert.deepEqual(accept({ type: 'apply', id: 3 }), { type: 'apply', id: 3 })
  assert.deepEqual(accept({ type: 'open', url: 'https://a.example/b' }).url, 'https://a.example/b')
  const bad = [
    null, 'ready', [], {}, { type: 'constructor' }, { type: 'apply' }, { type: 'apply', id: '3' },
    { ...good, text: '  ' }, { ...good, text: 'x'.repeat(100_001) }, { ...good, text: ['x'] },
    { ...good, mode: 'other' }, { ...good, about: 'yes' }, { type: 'folder', root: '../x' },
    ...['javascript:alert(1)', 'command:anka.apply', 'file:///etc/passwd', 'x', 'https://a@b.example/', 5]
      .map((url) => ({ type: 'open', url })),
  ]
  for (const message of bad) assert.equal(accept(message), null, JSON.stringify(message))
})

test('the page allows only its own files', () => {
  const html = page({ nonce: 'abc', source: 'https://media.example', media: (name) => `m/${name}` })
  assert.match(html, /default-src 'none'; style-src https:\/\/media\.example; script-src 'nonce-abc'/)
  assert.ok(!/unsafe|style=| on\w+=/.test(html))
  assert.equal(html.match(/<script/g).length, html.match(/<script nonce="abc" src=/g).length)
})

test('markdown becomes a tree', () => {
  const text = (one) => [{ type: 'text', text: one }]
  assert.deepEqual(parseMarkdown('# Yes\none\ntwo\n\n```py\n# no\n```\n2. a\n   b\n   - c\n'), [
    { type: 'heading', level: 1, parts: text('Yes') },
    { type: 'text', parts: text('one\ntwo') },
    { type: 'code', text: '# no' },
    {
      type: 'list',
      items: [
        { level: 0, number: 2, parts: text('a\nb') },
        { level: 1, number: null, parts: text('c') },
      ],
    },
  ])
  assert.deepEqual(parseMarkdown('| a |\n| b |'), [{ type: 'code', text: '| a |\n| b |' }])
  assert.deepEqual(parseMarkdown('See **`a`**, [b](https://b.example) or https://c.example.')[0].parts, [
    { type: 'text', text: 'See ' },
    { type: 'bold', parts: [{ type: 'code', text: 'a' }] },
    { type: 'text', text: ', ' },
    { type: 'link', text: 'b', url: 'https://b.example' },
    { type: 'text', text: ' or ' },
    { type: 'link', text: 'https://c.example', url: 'https://c.example' },
    { type: 'text', text: '.' },
  ])
  for (const same of ['[x](javascript:alert(1))', '[x](command:anka.apply)', '<img src=x onerror=y>']) {
    assert.deepEqual(parseMarkdown(same)[0].parts, text(same))
  }
})

test('hostile markdown does not take long', () => {
  const start = Date.now()
  for (const piece of ['[', '`', '**a', '[x](https://', 'https://', '- ', '```\n', '# ', '| \n']) {
    parseMarkdown(piece.repeat(100_000 / piece.length))
  }
  assert.ok(Date.now() - start < 3000)
})

test('text of the model is only ever put in as text', () => {
  const made = []
  class Element {
    ownerDocument = { createElement: (tag) => new Element(tag) }
    children = []
    constructor(tag) {
      this.tag = tag
      made.push(tag)
    }
    set innerHTML(_) {
      assert.fail('innerHTML was used')
    }
    append(...items) {
      this.children.push(...items)
    }
    setAttribute(name) {
      assert.equal(name, 'role')
    }
    addEventListener(name, work) {
      this[name] = work
    }
  }
  const target = new Element('div')
  const opened = []
  renderMarkdown(target, '<script>x</script> [a](https://a.example)\n\n- <b>', (url) => opened.push(url))
  assert.deepEqual(made, ['div', 'p', 'button', 'ul', 'li'])
  assert.equal(target.children[0].children[0], '<script>x</script> ')
  target.children[0].children[1].click()
  assert.deepEqual(opened, ['https://a.example'])
})
