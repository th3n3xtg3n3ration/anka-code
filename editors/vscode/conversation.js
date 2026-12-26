// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// What was asked and answered in one folder, and what the panel may know and say.
const path = require('node:path')
const { verdict } = require('./core')

const MAX_ENTRIES = 100
const MAX_STEPS = 200
const MAX_TEXT = 100_000
const MAX_FILES = 50
let ids = 0

class Conversation {
  entries = []
  // The entry that "Go on" builds on: the last one that Anka finished, as Anka remembers it.
  base = null

  add({ asked, about = '', followUp = false }) {
    const entry = { id: ++ids, asked, about, followUp, state: 'working', steps: [], text: '' }
    this.entries.push(entry)
    // A waiting change is never dropped, however old it is.
    const old = this.entries.find((one) => one !== entry && one !== this.base && !isWaiting(one))
    if (this.entries.length > MAX_ENTRIES && old) this.entries.splice(this.entries.indexOf(old), 1)
    return entry
  }

  waiting() {
    return this.entries.filter(isWaiting)
  }

  // A discarded change would come back when going on, so that is not the first choice then.
  next() {
    return this.base && this.base.change?.state !== 'discarded' ? 'continue' : 'new'
  }

  hint() {
    if (!this.base) return ''
    if (this.base.change?.state === 'discarded') return 'Going on brings back the discarded change.'
    if (this.waiting().some((one) => one !== this.base)) {
      return 'Going on builds on the last request. Earlier changes that wait stay as they are.'
    }
    return ''
  }
}

const isWaiting = (entry) => entry.change?.state === 'waiting'

function addStep(entry, step) {
  entry.steps.push(step)
  if (entry.steps.length > MAX_STEPS) entry.steps.shift()
}

// Find the steps in Anka's log, which arrives in pieces. What was read stands below a
// headline that says nothing by itself, in the language of the console.
function stepReader(onStep) {
  let rest = ''
  let explored = false
  return (text) => {
    const lines = (rest + text).split(/\r?\n/)
    rest = lines.pop().slice(-10_000)
    for (const line of lines) {
      const headline = line.match(/^● (.+)$/)
      if (headline) explored = /^(Explored|İncelendi)\s*$/.test(headline[1])
      const step = explored ? line.match(/^ {2}⎿ (.+)$/) : headline
      if (step) onStep(step[1].trim().slice(0, 200))
    }
  }
}

// What the panel gets to see of an entry: no contents of files.
function viewOf(entry) {
  const { id, asked, about, followUp, state, steps, text, error, change } = entry
  const view = { id, asked, about, followUp, state, steps, text: text.slice(0, MAX_TEXT), error }
  view.cut = text.length > MAX_TEXT
  if (change) {
    const { files, validation, tests_replaced: replaced } = change.outcome
    view.change = {
      state: change.state,
      note: change.note,
      files: files.slice(0, MAX_FILES),
      more: Math.max(0, files.length - MAX_FILES),
      verdict: verdict(change.outcome),
      tone: validation === 'failed' ? 'bad' : validation === 'passed' && !replaced ? 'good' : 'unsure',
    }
  }
  return view
}

function nameOf(place) {
  if (!place) return ''
  if (!place.text) return place.file
  const { file, start, end } = place
  return start === end ? `line ${start} of ${file}` : `lines ${start} to ${end} of ${file}`
}

// Only web addresses leave the panel; one with a user name in it hides where it leads.
function webAddress(text) {
  if (typeof text !== 'string' || text.length > 2000) return null
  try {
    const url = new URL(text)
    return /^https?:$/.test(url.protocol) && !url.username && !url.password ? url.href : null
  } catch {
    return null
  }
}

// Return a message of the panel with only the fields that are known, or null.
function accept(message) {
  if (!message || typeof message !== 'object') return null
  const { type, id, text, mode, about, url, root } = message
  switch (type) {
    case 'ready':
    case 'stop':
    case 'details':
      return { type }
    case 'show':
    case 'apply':
    case 'discard':
    case 'document':
      return Number.isSafeInteger(id) ? { type, id } : null
    case 'send':
      if (typeof text !== 'string' || !text.trim() || text.length > MAX_TEXT) return null
      if (!['continue', 'new'].includes(mode) || typeof about !== 'boolean') return null
      return { type, text: text.trim(), mode, about }
    case 'folder':
      return typeof root === 'string' && path.isAbsolute(root) ? { type, root } : null
    case 'open':
      return webAddress(url) && { type, url: webAddress(url) }
    default:
      return null
  }
}

const escaped = (text) => String(text).replace(/[&<>"]/g, (one) => `&#${one.charCodeAt(0)};`)

function page({ nonce, source, media }) {
  const policy =
    `default-src 'none'; style-src ${source}; script-src 'nonce-${nonce}'; ` +
    `base-uri 'none'; form-action 'none'`
  const script = (name) => `<script nonce="${nonce}" src="${escaped(media(name))}"></script>`
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="${escaped(policy)}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${escaped(media('panel.css'))}">
<title>Anka</title>
</head>
<body>
<label id="folders" hidden>Folder <select id="folder"></select></label>
<main id="scroll" tabindex="-1">
<p id="empty">Ask something about the code, or for a change. Anka works on a copy and runs your tests; your files stay as they are until you apply a change.</p>
<ol id="log" aria-label="Conversation"></ol>
</main>
<div id="status" class="hidden-text" role="status" aria-live="polite"></div>
<section id="composer" aria-label="New request">
<p id="busy" hidden></p>
<label id="about" hidden><input type="checkbox" id="with" checked> <span>About <span id="place"></span></span></label>
<label for="text" class="hidden-text">A question or a change</label>
<textarea id="text" rows="3" maxlength="${MAX_TEXT}" placeholder="A question or a change" aria-describedby="keys hint"></textarea>
<span id="keys" class="hidden-text">Enter sends, Shift and Enter starts a new line.</span>
<div class="row">
<fieldset id="modes">
<legend class="hidden-text">What the request builds on</legend>
<label><input type="radio" name="mode" value="continue"> Go on</label>
<label><input type="radio" name="mode" value="new" checked> Start anew</label>
</fieldset>
<button id="send">Send</button>
<button id="stop" class="second" hidden>Stop</button>
</div>
<p id="hint"></p>
</section>
${script('markdown.js')}
${script('panel.js')}
</body>
</html>
`
}

module.exports = { Conversation, accept, addStep, nameOf, page, stepReader, viewOf, webAddress }
