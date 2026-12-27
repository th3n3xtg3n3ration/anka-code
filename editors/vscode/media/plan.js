// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The plan and questions view: shows what the extension sends, and sends back the user's choices.
// Everything is put in with textContent, never innerHTML, so no text of the agent can be markup.
;(() => {
  const vscode = acquireVsCodeApi()
  const byId = (id) => document.getElementById(id)
  const [steps, empty, questions, answerText, request, send, stop, status, composer] = [
    'steps',
    'plan-empty',
    'questions',
    'answer-text',
    'request',
    'send',
    'stop',
    'status',
    'composer',
  ].map(byId)
  const cards = new Map() // question id -> { card, buttons, reject }
  let writing = null // The paragraph the agent's text goes into.
  let busy = false

  function make(tag, className, text) {
    const element = document.createElement(tag)
    if (className) element.className = className
    if (text !== undefined) element.textContent = text
    return element
  }

  function renderPlan({ view }) {
    steps.replaceChildren(
      ...view.steps.map((step) => {
        const item = make('li', `step ${step.status}`)
        item.append(make('span', 'state', step.label), make('span', 'text', step.text))
        return item
      }),
    )
    empty.hidden = view.steps.length > 0
  }

  const MARK = { add: '+ ', del: '- ', same: '  ' }

  function renderDiff(view, item) {
    const block = make('section', 'diff')
    block.append(make('p', 'path', item.path))
    const lines = make('pre', 'lines')
    for (const line of item.lines) lines.append(make('span', `line ${line.kind}`, `${MARK[line.kind]}${line.text}\n`))
    block.append(lines)
    return block
  }

  function renderQuestion({ view }) {
    if (cards.has(view.id)) return
    const card = make('section', 'question')
    card.setAttribute('role', 'group')
    card.setAttribute('aria-label', 'Question of Anka')
    card.append(make('h3', '', view.title))
    for (const item of view.items) {
      card.append(item.type === 'diff' ? renderDiff(view, item) : make('pre', 'text', item.text))
    }
    if (view.cut) {
      card.append(make('p', 'bad', 'This is too long to show whole, so it cannot be approved here. Say no, and ask for a smaller change.'))
    }
    const row = make('div', 'row')
    const buttons = view.options.map((option) => {
      const button = make('button', option.tone === 'allow' ? '' : 'second', option.name)
      button.dataset.option = option.optionId
      button.addEventListener('click', () => answer(view.id, option.optionId))
      row.append(button)
      return button
    })
    card.append(row)
    questions.append(card)
    const reject = view.options.find((option) => option.tone === 'reject')
    cards.set(view.id, { card, buttons, reject: reject ? reject.optionId : '' })
    if (buttons.length) buttons[0].focus()
    status.textContent = view.title
  }

  function answer(id, optionId) {
    const entry = cards.get(id)
    if (!entry || entry.done) return
    entry.done = true
    for (const button of entry.buttons) button.disabled = true
    entry.card.append(make('p', 'quiet', 'Answered'))
    vscode.postMessage({ type: 'answer', id, optionId })
  }

  function setBusy(value) {
    busy = Boolean(value)
    send.disabled = busy
    stop.hidden = !busy
  }

  function clear() {
    steps.replaceChildren()
    empty.hidden = false
    questions.replaceChildren()
    answerText.replaceChildren()
    cards.clear()
    writing = null
  }

  window.addEventListener('message', ({ data }) => {
    if (!data || typeof data !== 'object') return
    if (data.type === 'plan') renderPlan(data)
    else if (data.type === 'question') renderQuestion(data)
    else if (data.type === 'text') {
      if (!writing) {
        writing = make('p', 'written')
        answerText.append(writing)
      }
      writing.textContent += String(data.text)
    } else if (data.type === 'turn') {
      writing = null
      if (data.text) answerText.append(make('p', 'quiet', String(data.text)))
    } else if (data.type === 'busy') setBusy(data.busy)
    else if (data.type === 'status') status.textContent = String(data.text || '')
    else if (data.type === 'clear') clear()
  })

  // Escape says no to the question that waits, as the agent offered it; nothing else is decided by keys.
  document.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape') return
    for (const [id, entry] of cards) {
      if (!entry.done && entry.reject) {
        answer(id, entry.reject)
        break
      }
    }
  })
  function submit(event) {
    if (event) event.preventDefault()
    const text = request.value.trim()
    if (!text || busy) return
    vscode.postMessage({ type: 'prompt', text })
    request.value = ''
  }
  // Enter sends, Shift and Enter starts a new line, as in the conversation panel.
  request.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return
    submit(event)
  })
  composer.addEventListener('submit', submit)
  stop.addEventListener('click', () => vscode.postMessage({ type: 'cancel' }))
  setBusy(false)
  vscode.postMessage({ type: 'ready' })
})()
