// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// What the plan and questions view shows, as plain data: the steps of a plan with their state,
// and an approval question with the whole of what it is about, and its options as the agent
// offered them. The webview puts this in with textContent only, never innerHTML.

const MAX_TEXT = 2_000
const MAX_TITLE = 300
// An approval that is too long to show whole is not offered as a yes: nobody says yes unseen.
const MAX_SHOWN = 400_000
const MAX_DIFF_CELLS = 4_000_000
const STATES = { pending: 'Waiting', in_progress: 'Working', completed: 'Done' }
const ALLOW = new Set(['allow_once', 'allow_always'])

const clip = (value, limit) => String(value ?? '').slice(0, limit)

/** The steps of a plan, from a session/update of kind plan. */
function planView(entries) {
  const steps = (Array.isArray(entries) ? entries : []).slice(0, 200).map((entry) => {
    const status = Object.hasOwn(STATES, entry?.status) ? entry.status : 'pending'
    return { text: clip(entry?.content, MAX_TEXT), status, label: STATES[status] }
  })
  return { steps, done: steps.filter((step) => step.status === 'completed').length }
}

/** Line by line, the old text and the new text: removed lines, added lines, and the same ones. */
function diffLines(oldText, newText) {
  const before = oldText == null ? [] : String(oldText).split('\n')
  const after = newText == null ? [] : String(newText).split('\n')
  if (oldText == null) return after.map((text) => ({ kind: 'add', text }))
  if (before.length * after.length > MAX_DIFF_CELLS) {
    return [...before.map((text) => ({ kind: 'del', text })), ...after.map((text) => ({ kind: 'add', text }))]
  }
  // The longest common run of lines, row by row, so that every line is shown once in order.
  const width = after.length + 1
  const table = new Uint32Array((before.length + 1) * width)
  for (let i = before.length - 1; i >= 0; i--) {
    for (let j = after.length - 1; j >= 0; j--) {
      table[i * width + j] =
        before[i] === after[j] ? table[(i + 1) * width + j + 1] + 1 : Math.max(table[(i + 1) * width + j], table[i * width + j + 1])
    }
  }
  const lines = []
  let i = 0
  let j = 0
  while (i < before.length && j < after.length) {
    if (before[i] === after[j]) {
      lines.push({ kind: 'same', text: before[i] })
      i++
      j++
    } else if (table[(i + 1) * width + j] >= table[i * width + j + 1]) {
      lines.push({ kind: 'del', text: before[i++] })
    } else {
      lines.push({ kind: 'add', text: after[j++] })
    }
  }
  while (i < before.length) lines.push({ kind: 'del', text: before[i++] })
  while (j < after.length) lines.push({ kind: 'add', text: after[j++] })
  return lines
}

/** An approval question from session/request_permission, with everything it covers. */
function questionView(request, id) {
  const shown = []
  let size = 0
  let cut = false
  for (const item of Array.isArray(request?.toolCall?.content) ? request.toolCall.content : []) {
    if (item?.type === 'diff' && typeof item.path === 'string') {
      const lines = diffLines(item.oldText, item.newText)
      size += lines.reduce((sum, line) => sum + line.text.length, 0)
      shown.push({ type: 'diff', path: clip(item.path, MAX_TITLE), lines })
    } else if (item?.type === 'content' && item.content?.type === 'text') {
      const whole = String(item.content.text ?? '')
      size += whole.length
      shown.push({ type: 'text', text: clip(whole, MAX_SHOWN) })
    }
    if (size > MAX_SHOWN) {
      cut = true
      break
    }
  }
  const options = (Array.isArray(request?.options) ? request.options : [])
    .filter((option) => typeof option?.optionId === 'string' && option.optionId.length <= 100)
    .map((option) => ({
      optionId: option.optionId,
      name: clip(option.name, MAX_TITLE),
      kind: clip(option.kind, 40),
      tone: ALLOW.has(option.kind) ? 'allow' : 'reject',
    }))
    .filter((option) => !cut || option.tone === 'reject')
  return {
    id,
    title: clip(request?.toolCall?.title, MAX_TITLE),
    kind: clip(request?.toolCall?.kind, 40),
    items: shown,
    cut,
    options,
  }
}

const quoted = (value) => String(value).replace(/[&<>"']/g, (one) => `&#${one.charCodeAt(0)};`)

/** The page of the view: one script from this extension, no inline code, the theme's colours. */
function page({ nonce, source, media }) {
  const policy = `default-src 'none'; style-src ${source}; script-src 'nonce-${nonce}'; base-uri 'none'; form-action 'none'`
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="${quoted(policy)}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="${quoted(media('plan.css'))}">
<title>Anka plan</title>
</head>
<body>
<main>
<section aria-labelledby="plan-title">
<h2 id="plan-title">Plan</h2>
<p id="plan-empty" class="quiet">Ask Anka for something; its plan shows here.</p>
<ol id="steps" aria-label="Plan steps"></ol>
</section>
<section id="questions" aria-live="polite" aria-label="Questions of Anka"></section>
<section id="answer-text" aria-label="Answer"></section>
</main>
<form id="composer" aria-label="New request">
<label for="request" class="quiet">A request for Anka</label>
<textarea id="request" rows="3" maxlength="20000"></textarea>
<div class="row">
<button id="send" type="submit">Send</button>
<button id="stop" type="button" class="second" hidden>Stop</button>
</div>
</form>
<p id="status" class="quiet" role="status"></p>
<script nonce="${nonce}" src="${quoted(media('plan.js'))}"></script>
</body>
</html>
`
}

module.exports = { diffLines, page, planView, questionView, MAX_SHOWN }
