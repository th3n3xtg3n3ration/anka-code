// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The panel: shows what the extension sends, and sends back what the user does.
;(() => {
  const vscode = acquireVsCodeApi()
  const byId = (id) => document.getElementById(id)
  const [log, scroll, text, status] = ['log', 'scroll', 'text', 'status'].map(byId)
  const modes = [...document.querySelectorAll('input[name=mode]')]
  const kept = vscode.getState() || {}
  const shown = new Map() // id -> { view, element }
  let state = null
  let basis = kept.basis // What the choice between going on and starting anew was made for.

  text.value = kept.text || ''
  byId('with').checked = kept.with !== false
  const mode = () => modes.find((one) => one.checked).value
  const choose = (value) => modes.forEach((one) => (one.checked = one.value === value))
  if (kept.mode) choose(kept.mode)
  const keep = () =>
    vscode.setState({ text: text.value, with: byId('with').checked, mode: mode(), basis })
  const post = (message) => vscode.postMessage(message)

  function make(tag, className, content) {
    const element = document.createElement(tag)
    if (className) element.className = className
    if (content !== undefined) element.textContent = content
    return element
  }

  function button(label, name, message, second = true) {
    const element = make('button', second ? 'second' : '', label)
    element.dataset.name = name
    element.addEventListener('click', () => post(message))
    return element
  }

  const DECIDED = {
    applied: 'Applied',
    discarded: 'Discarded',
    replaced: 'Continued in the next change',
  }

  function card(id, change) {
    const element = make('div', 'card')
    element.setAttribute('role', 'group')
    element.setAttribute('aria-label', 'Change')
    const files = make('ul', 'files')
    for (const file of change.files) files.append(make('li', '', file))
    if (change.more) files.append(make('li', '', `and ${change.more} more`))
    element.append(files, make('p', `verdict ${change.tone}`, change.verdict))
    if (change.note) element.append(make('p', 'bad', change.note))
    if (change.state !== 'waiting') {
      element.append(make('p', 'quiet', DECIDED[change.state]))
      return element
    }
    const row = make('div', 'row')
    row.append(
      button('Show diff', 'show', { type: 'show', id }),
      button('Apply', 'apply', { type: 'apply', id }, false),
      button('Discard', 'discard', { type: 'discard', id }),
    )
    element.append(row)
    return element
  }

  const counted = (count) => `${count} ${count === 1 ? 'step' : 'steps'}`

  function steps(view, wasOpen) {
    const element = make('details', 'steps')
    const working = view.state === 'working'
    element.open = working || wasOpen
    element.append(make('summary', '', working ? 'Working' : counted(view.steps.length)))
    const list = make('ol')
    for (const step of view.steps) list.append(make('li', '', step))
    element.append(list)
    return element
  }

  function draw(view, old) {
    const element = make('li', view.followUp ? 'entry' : 'entry anew')
    const asked = make('div', 'asked')
    asked.append(make('span', 'hidden-text', 'You asked: '), make('span', '', view.asked))
    if (view.about) asked.append(make('div', 'quiet', `About ${view.about}`))
    element.append(asked)
    if (view.steps.length || view.state === 'working') {
      // What someone opened stays open, but the live list folds when the work is done.
      const wasOpen = old && old.view.state !== 'working' && old.element.querySelector('details')?.open
      element.append(steps(view, Boolean(wasOpen)))
    }
    if (view.text) {
      const answer = make('div', 'answer')
      renderMarkdown(answer, view.text, (url) => post({ type: 'open', url }))
      if (view.cut) answer.append(make('p', 'quiet', 'The rest is in the document.'))
      element.append(answer)
    }
    if (view.state === 'stopped') element.append(make('p', 'quiet', 'Stopped'))
    if (view.state === 'failed') {
      element.append(make('p', 'bad', view.error))
      element.append(button('Details', 'details', { type: 'details' }))
    }
    if (view.change) element.append(card(view.id, view.change))
    else if (view.state === 'answered') {
      element.append(button('Open as document', 'document', { type: 'document', id: view.id }))
    }
    return element
  }

  function news(view, old) {
    if (!old) return view.state === 'working' ? 'Anka is working' : ''
    const [now, before] = [view.change, old.change]
    if (now?.note && now.note !== before?.note) return now.note
    if (now && before && now.state !== before.state) return DECIDED[now.state] || ''
    if (view.state === old.state) return ''
    if (view.state === 'failed') return `Failed: ${view.error}`
    if (view.state === 'stopped') return 'Stopped'
    return now ? `A change is ready: ${now.verdict}` : 'The answer is there'
  }

  function atEnd() {
    return scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 40
  }

  function render(next) {
    const first = !state || state.root !== next.root
    const follow = first || atEnd() || next.entries.some(({ id }) => !shown.has(id))
    if (first) {
      log.replaceChildren()
      shown.clear()
    }
    state = next
    const ids = new Set(next.entries.map(({ id }) => id))
    for (const [id, { element }] of shown) {
      if (ids.has(id)) continue
      element.remove()
      shown.delete(id)
    }
    const said = []
    for (const view of next.entries) {
      const old = shown.get(view.id)
      if (old && JSON.stringify(old.view) === JSON.stringify(view)) continue
      const element = draw(view, old)
      const focused = old?.element.contains(document.activeElement) && document.activeElement
      if (old) old.element.replaceWith(element)
      else log.append(element)
      shown.set(view.id, { view, element })
      if (focused) {
        const same = focused.dataset.name && element.querySelector(`[data-name=${focused.dataset.name}]`)
        ;(same || text).focus()
      }
      if (!first) said.push(news(view, old?.view))
    }
    if (said.some(Boolean)) status.textContent = said.filter(Boolean).join('. ')
    controls()
    if (follow) scroll.scrollTop = scroll.scrollHeight
  }

  function controls() {
    byId('empty').hidden = state.entries.length > 0
    byId('folders').hidden = state.folders.length < 2
    byId('folder').replaceChildren(
      ...state.folders.map(({ root, name }) => {
        const option = make('option', '', name)
        option.value = root
        option.selected = root === state.root
        return option
      }),
    )
    // A request starts from what came last; a choice holds until something new came.
    const now = `${state.root} ${state.basis}`
    if (basis !== now) {
      basis = now
      choose(state.next)
    }
    modes[0].disabled = !state.canGoOn
    if (!state.canGoOn) choose('new')
    byId('hint').textContent = state.root ? state.hint : 'Open a folder first.'
    byId('busy').hidden = !state.elsewhere
    byId('busy').textContent = state.elsewhere ? `Anka is working in ${state.elsewhere}.` : ''
    const focused = document.activeElement
    byId('send').hidden = state.busy
    byId('stop').hidden = !state.busy
    if (focused?.hidden) text.focus()
    byId('send').disabled = !state.root
    for (const one of log.querySelectorAll('.card button')) one.disabled = state.busy
    place(state.about)
    keep()
  }

  function place(about) {
    byId('about').hidden = !about
    byId('place').textContent = about
  }

  function step({ id, text: said }) {
    const entry = shown.get(id)
    if (!entry) return
    const follow = atEnd()
    entry.view.steps.push(said)
    const list = entry.element.querySelector('.steps ol')
    list.append(make('li', '', said))
    list.scrollTop = list.scrollHeight
    if (follow) scroll.scrollTop = scroll.scrollHeight
  }

  function send() {
    if (!state?.root || state.busy || !text.value.trim()) return
    post({ type: 'send', text: text.value, mode: mode(), about: byId('with').checked })
    text.focus()
  }

  window.addEventListener('message', ({ data }) => {
    if (data?.type === 'state') render(data.state)
    else if (data?.type === 'step') step(data)
    else if (data?.type === 'about') place(data.about)
    else if (data?.type === 'sent') {
      // Only now: a request that was not taken stays in the field.
      if (text.value.trim() === data.text) text.value = ''
      keep()
    }
  })
  text.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return
    event.preventDefault()
    send()
  })
  text.addEventListener('input', keep)
  byId('with').addEventListener('change', keep)
  modes.forEach((one) => one.addEventListener('change', keep))
  byId('send').addEventListener('click', send)
  byId('stop').addEventListener('click', () => post({ type: 'stop' }))
  byId('folder').addEventListener('change', ({ target }) => post({ type: 'folder', root: target.value }))
  post({ type: 'ready' })
})()
