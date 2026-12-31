// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The page of Anka Desktop. Anka answers only through window.pywebview.api.call(name, args).
// Every text comes from start().texts; every value is written with textContent, never as markup.
// A link from an answer never opens in this window: it goes through open_link.
(() => {
  'use strict'

  const state = {
    cloud: {}, // Lagari per folder: the status the engine gave, and what the sheet shows of it
    placeUi: { list: null, place: '', task: '', pending: '', question: '', error: '', sent: '' }, // the places sheet
    texts: {},
    language: 'en',
    projects: [],
    data: {}, // root -> the project's answer
    logs: {}, // conversation id -> what this window has seen of it
    selected: null, // {kind: 'conversation' | 'spec', root, id}; id null for a new job
    task: null, // task number the requirement panel shows
    tab: 'map',
    openRequirements: new Set(), // requirement numbers whose details are open
    editSuggestion: '', // the suggestion of a gap, shown beside the sentence it opens
    specFile: '', // a changed file of the spec, shown in the changes column
    editing: '', // "spec|n" of the requirement whose sentence is being changed
    editError: '',
    gapError: '',
    open: new Set(), // step ids whose output is open
    modes: {}, // conversation id ('' for a new job) -> mode
    shownApproval: '',
    sendError: '',
    models: {}, // conversation id -> { current }: the model its requests use; '' is a new job
    find: { text: '', results: [], root: '', confirm: '', timer: 0 }, // search over earlier conversations
    modelList: [],
    sheet: '', // '', 'changes', 'page', 'map' or 'models': the sheet over the page
    pop: '', // '', 'list' or 'more': the popover under the bar
    back: null, // what gets the keyboard back when the sheet closes
    boardAfter: null, // the 'After this one' box open on a started task: {task, text}
    boardCommit: null, // the commit of a finished task being shown: {task, proposal, error}
    boardCommitted: {}, // finished task -> the short hash of the commit made from this window
    scrollEnd: false, // the next draw of the conversation scrolls to its end
    boardOpen: false,
    autoTried: {}, // finished tasks the automatic mode has already tried to commit
    chipsGone: {}, // finished agents whose chip was closed
    ovOpen: {}, // which rows of the right column's overview are open
    boardMore: null, // the agent row whose 'More options' is open in the right column // on a narrow window, the board's cards shown under its one line
    queued: {}, // conversation id -> {text, files}: written while Anka works, sent when it is done
    planOpen: false, // the plan card of a new job is shown
    appearance: 'system', // 'system', 'dark' or 'light': the user's own setting
    earlier: {}, // project root -> { items, more }: the saved conversations not open here, a page at a time
    settingsView: null, // the settings the sheet shows, as the window last read them
    settingsError: '',
    settingAsk: null, // { key, value, question }: a change that asks first, until answered
  theme: document.documentElement.dataset.theme || 'kor', // 'kor' (standard), 'gece', 'orman' or 'kum'
    answering: {}, // conversation -> the model that really answers its last turn
    modelNone: [], // the two plain sentences when no model is ready
    modelSetup: null, // with no model, the ways to get one: the providers a key can be typed for
    setupBusy: '', // 'browser' while the OpenRouter sign-in waits, 'key' while a key is kept
    setupWay: '', // the way opened under the first choice: 'key' or 'local'
    setupError: '',
    setupProvider: '',
    modelInfo: {}, // conversation -> what the window knows of its models (default, vision)
    rowPop: '', // '', 'plus' or 'mode': the small menu over the row under the text
    convMenu: '', // the conversation whose quiet menu is open in the list
    summaryAsk: '', // the answer whose "summarize before this" is asked about, by its place in the log
    renaming: '', // the conversation whose name is being typed in the list
    noting: '', // the conversation a note is being written for, in the list
    modelOpenFor: '',
    modelFilter: '',
    draftModel: '', // the model picked for a new job, sent once its conversation exists
    trust: {}, // project root -> { question, declined, shown }: the question about its own files
    attachments: [], // pictures, PDF and Office files for the next message: { name, data (base64) }
    specError: '',
    undoError: '',
    points: {}, // project root -> the Page view: address, picture, marked element, check
    reviewError: '', // comments, take-back and proof errors, shown beside the changes
    commenting: '', // "path:line" of the line that gets a comment being written
    jobWhere: {}, // main folder -> where its next job runs: 'here' or 'own' (its own copy)
    together: {}, // main folder -> the bring-together card (see cardOf)
    plan: { name: '', idea: '', error: '' }, // the Plan it first card of a new job
    toggled: new Map(), // key -> open or closed, once someone opened or closed a row of an answer
    activityScroll: {}, // conversation -> scroll place of the open list of steps, kept while updates arrive
  }
  const changed = new Set()
  const MODES = ['ask', 'auto', 'plan']
  const TABS = [
    ['map', 'tab_map'],
    ['requirements', 'tab_requirements'],
    ['design', 'tab_design'],
    ['tasks', 'tab_tasks'],
  ]

  const $ = (id) => document.getElementById(id)

  const t = (key, values = {}) => {
    let text = state.texts[key] ?? key
    for (const [name, value] of Object.entries(values)) {
      text = text.split(`{${name}}`).join(String(value))
    }
    return text
  }

  const counted = (count, one, many) => t(count === 1 ? one : many, { count })

  const node = (tag, props = {}, ...children) => {
    const element = document.createElement(tag)
    for (const [name, value] of Object.entries(props)) {
      if (value === undefined || value === null) continue
      if (typeof value === 'boolean' && !name.startsWith('aria-')) {
        if (value) element.setAttribute(name, '')
        continue
      }
      if (name === 'text') element.textContent = String(value)
      else if (name === 'class') element.className = value
      else if (name.startsWith('on')) element.addEventListener(name.slice(2), value)
      else element.setAttribute(name, value === true && !name.startsWith('aria-') ? '' : String(value))
    }
    for (const child of children.flat()) {
      if (child !== undefined && child !== null && child !== false) element.append(child)
    }
    return element
  }

  const mascot = () => $('mascot').content.firstElementChild.cloneNode(true)

  // A wide window shows three parts side by side: the conversations at the left, the work in the
  // middle, and an open sheet (changes, the browser, plugins, settings) as a panel at the right.
  // A narrow window, and the second copy of a split, keep the one column with everything over it.
  // A host without matchMedia (a test runner) is a narrow window.
  const WIDE = window.matchMedia ? window.matchMedia('(min-width: 1100px)') : { matches: false, addEventListener() {} }
  const docked = () => !inPane && WIDE.matches
  // A wide window keeps the list at the left, with the look, settings and usage at its foot,
  // and the views of the "…" menu as tabs over the right column.
  const VIEW_TABS = { 'overview-item': 'sessions', 'page-item': 'page', 'map-item': 'map', 'places-item': 'places', 'plugins-item': 'plugins', 'watch-item': 'watch', 'cloud-item': 'cloud' }
  const placeViews = () => {
    const wide = docked()
    document.documentElement.classList.toggle('docked', wide)
    const target = wide ? $('views-list') : $('more-pop')
    const before = wide ? null : $('split-item')
    for (const id of Object.keys(VIEW_TABS)) {
      const item = $(id)
      if (item && item.parentNode !== target) target.insertBefore(item, before)
    }
    $('side-tabs').hidden = !wide
    showSides()
    iconTabs(wide)
    $('side-settings').hidden = !wide
    POP_BACK.more = wide ? 'side-settings' : 'more-button'
    const brand = $('side-brand')
    brand.hidden = !wide
    if (wide && !brand.childNodes.length) {
      brand.append(
        node('span', { class: 'side-mark' },
          mascot(),
        ),
        node('span', { text: document.title || 'Anka' }),
      )
    }
    if (wide && !state.sheet) state.sheet = 'sessions'
    renderBoard()
    renderPill()
  }
  // On a wide window the views of the right column are small icons at its top; what belongs to the
  // conversation (its changes, the split) stays at the top right of the middle column.
  const TAB_ICONS = {
    'overview-item': 'M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z',
    'page-item': 'M3 5h18v14H3zM3 9h18M6.5 7h.01M9 7h.01',
    'map-item': 'M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2zM9 4v14M15 6v14',
    'places-item': 'M3 7h6l2 2h10v10H3zM3 7V5h6l2 2',
    'plugins-item': 'M9 3v4M15 3v4M6 7h12v4a6 6 0 0 1-12 0zM12 17v4',
    'watch-item': 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z',
    'cloud-item': 'M7 18h10a4 4 0 0 0 .5-7.97A6 6 0 0 0 6 9a4.5 4.5 0 0 0 1 9z',
  }
  const tabIcon = (path) => {
    const ns = $('mascot').content.firstElementChild.namespaceURI
    const svg = document.createElementNS(ns, 'svg')
    for (const [key, value] of Object.entries({ viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', 'stroke-width': '1.6', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', focusable: 'false' })) svg.setAttribute(key, value)
    const line = document.createElementNS(ns, 'path')
    line.setAttribute('d', path)
    svg.append(line)
    return svg
  }
  const iconTabs = (wide) => {
    for (const [id, path] of Object.entries(TAB_ICONS)) {
      const item = $(id)
      if (!item) continue
      const key = item.dataset.key || item.dataset.t
      item.dataset.key = key
      if (wide) {
        delete item.dataset.t
        item.dataset.tl = key
        item.setAttribute('aria-label', t(key))
        item.title = t(key)
        item.replaceChildren(tabIcon(path), node('span', { 'data-t': key, text: t(key) }))
      } else {
        delete item.dataset.tl
        item.removeAttribute('aria-label')
        item.removeAttribute('title')
        item.dataset.t = key
        item.textContent = t(key)
      }
    }
  }
  // Either side column hides and comes back from its toggle; the choice is kept for the next start.
  const SIDES = { left: 'anka-left-off', right: 'anka-right-off' }
  // The right column starts hidden, as Kiro's side panel does: a view, the changes or the sessions open it.
  const sideOff = (side) => {
    try {
      const kept = localStorage.getItem(SIDES[side])
      return kept === null ? side === 'right' : kept === '1'
    } catch { return false }
  }
  const showSides = () => {
    const root = document.documentElement
    for (const side of Object.keys(SIDES)) {
      const off = docked() && sideOff(side)
      root.classList.toggle(`${side}-off`, off)
      const button = $(`${side}-toggle`)
      button.hidden = !docked()
      button.setAttribute('aria-pressed', String(!off))
      button.title = t(`side_${side}`)
    }
  }
  const setSide = (side, on) => {
    try { localStorage.setItem(SIDES[side], on ? '0' : '1') } catch { /* kept for this window only */ }
    showSides()
  }
  const markTabs = () => {
    for (const [id, kind] of Object.entries(VIEW_TABS)) {
      const item = $(id)
      if (item) item.classList.toggle('on', docked() && state.sheet === kind)
    }
  }
  const money = (value) =>
    new Intl.NumberFormat(state.language, {
      style: 'currency',
      currency: 'USD',
      currencyDisplay: 'narrowSymbol',
    }).format(value)
  const pause = (ms) => new Promise((done) => setTimeout(done, ms))

  // A pane is a second copy of this page, in the split beside the first (see openPane). It has no
  // bridge of its own: it asks the page that holds it, which passes on nothing the page could not ask.
  const inPane = window.name === 'anka-pane'
  let paneWanted = null // The pane's conversation, as the page that holds it names it.

  const call = async (name, args = {}) => {
    try {
      const api = window.pywebview ? window.pywebview.api : inPane ? window.parent.__ankaApi : null
      const answer = await api.call(name, args)
      if (answer && typeof answer === 'object') return answer
    } catch (error) {
      // The window did not answer; the plain text below says so.
    }
    return { ok: false, error: t('no_answer') }
  }

  // The page's own calls for a pane, without the event queue: only the page reads the engine's events.
  if (!inPane) {
    window.__ankaApi = {
      call: (name, args) => (name === 'events' ? Promise.resolve({ ok: false }) : window.pywebview.api.call(name, args)),
    }
  }

  const bridge = () =>
    new Promise((resolve) => {
      if (inPane || (window.pywebview && window.pywebview.api)) resolve(true)
      else window.addEventListener('pywebviewready', () => resolve(true), { once: true })
    })

  const banner = (text) => {
    const element = $('banner')
    element.textContent = text || ''
    element.hidden = !text
  }

  // One quiet line for the window's own questions: closing with work running, a newer version.
  const hideNote = () => {
    $('window-note').hidden = true
  }
  const showNote = (text, actions = []) => {
    $('note-text').textContent = text || ''
    const buttons = actions.map(([label, handler]) => {
      const button = node('button', { type: 'button', class: 'btn', text: label })
      button.addEventListener('click', () => {
        hideNote()
        handler()
      })
      return button
    })
    $('note-actions').replaceChildren(...buttons)
    $('window-note').hidden = !text
  }
  const askClose = () =>
    showNote(t('close_ask_text'), [
      [t('keep_go'), () => call('close_answer', { choice: 'keep' })],
      [t('stop_go'), () => call('close_answer', { choice: 'stop' })],
      [t('cancel_go'), () => call('close_answer', { choice: 'cancel' })],
    ])
  const runUpdate = async () => {
    showNote(t('update_running'))
    const answer = await call('update_now')
    if (!answer.ok) showNote(answer.error, [[t('dismiss_go'), () => {}]])
  }
  const updateDone = (event) =>
    showNote(
      event.text || t('update_failed'),
      event.ok
        ? [
            [t('restart_go'), () => call('restart')],
            [t('dismiss_go'), () => {}],
          ]
        : [[t('dismiss_go'), () => {}]],
    )

  const translate = () => {
    for (const element of document.querySelectorAll('[data-t]')) {
      element.textContent = t(element.dataset.t)
    }
    for (const element of document.querySelectorAll('[data-tl]')) {
      element.setAttribute('aria-label', t(element.dataset.tl))
    }
    for (const element of document.querySelectorAll('[data-tp]')) {
      element.setAttribute('placeholder', t(element.dataset.tp))
    }
  }

  // The newest turns of a conversation are drawn; a turn is one request of the user and what came after it.
  const SHOWN_TURNS = 30
  const shownFrom = (log) => {
    const asked = log.items.flatMap((item, index) => (item.type === 'user' ? [index] : []))
    const limit = log.turnsShown || SHOWN_TURNS
    return asked.length > limit ? asked[asked.length - limit] : 0
  }
  // The conversation whose answer shows the page: a press on "Draw again" sends one request to it.
  let pageLog = null
  const logOf = (id) => {
    state.logs[id] ||= { id, items: [], plan: [], pending: [], running: false, root: '' }
    return state.logs[id]
  }

  const project = (root) => state.data[root] || {}
  const isWaiting = (conversation) => Boolean(state.logs[conversation.id]?.pending.length) || conversation.state === 'waiting'
  const isRunning = (conversation) =>
    conversation.state === 'working' || Boolean(state.logs[conversation.id]?.running)

  const stateText = (conversation) => {
    if (isWaiting(conversation)) return t('state_waiting')
    if (isRunning(conversation)) return t('state_running')
    const names = {
      waiting: 'state_waiting',
      done: 'state_done',
      failed: 'state_failed',
      earlier: 'earlier_conversation',
    }
    return t(names[conversation.state] || 'state_idle')
  }

  const refresh = async (root) => {
    state.data[root] = await call('project', { root })
    return state.data[root]
  }

  // The first page of saved conversations, or, with no reset, the next one after the rows shown.
  const loadEarlier = async (root, reset = false) => {
    const have = reset ? [] : ((state.earlier[root] || {}).items || [])
    const answer = await call('earlier_conversations', { root, offset: have.length })
    if (!answer.ok) {
      state.sendError = answer.error
      return render()
    }
    state.earlier[root] = { items: [...have, ...answer.conversations], more: answer.more }
    render()
  }

  const firstSelection = (root) => {
    const first = (project(root).conversations || [])[0]
    return { kind: 'conversation', root, id: first ? first.id : null }
  }

  const currentRoot = () => {
    if (state.selected) return state.selected.root
    return state.projects.length ? state.projects[0].root : ''
  }

  // Copies are folders the app made for one job; each is listed under its main folder.
  const entryOf = (root) => state.projects.find((entry) => entry.root === root) || {}
  const mainOf = (root) => entryOf(root).copy_of || root
  const copiesOf = (root) => state.projects.filter((entry) => entry.copy_of === root)
  const copyHasChanges = (entry) => ((project(entry.root).changes || {}).files || []).length > 0
  const busyIn = (root) =>
    [root, ...copiesOf(root).map((entry) => entry.root)].some((item) =>
      (project(item).conversations || []).some((conversation) => isRunning(conversation) || isWaiting(conversation)),
    )
  const defaultWhere = (root) => (busyIn(root) && project(root).can_copy ? 'own' : 'here')
  const whereOf = (root) => state.jobWhere[root] || defaultWhere(root)
  // The card of a main folder: what was chosen, the last check, and what is in progress.
  const cardOf = (root) => {
    state.together[root] ||= { busy: false, result: null, error: '', picked: null, brought: [], question: '', sent: '' }
    return state.together[root]
  }

  const openLink = (url) => {
    if (/^https?:\/\//i.test(url)) call('open_link', { url })
  }

  // A step keeps when it began and ended, as this window saw it, and the plan step it was done for.
  const upsertStep = (log, event) => {
    const now = Date.now()
    let step = log.items.find((item) => item.type === 'step' && item.id === event.id)
    if (step) {
      Object.assign(step, event)
    } else {
      step = { ...event, type: 'step', startedAt: now }
      const plan = log.plan || []
      const at = plan.findIndex((item) => item.state === 'running')
      const pick = at >= 0 ? at : plan.findIndex((item) => item.state !== 'done')
      if (pick >= 0) step.planText = plan[pick].text
      // A sentence the model wrote just before this action tells what the action is for.
      if (log.saidItem && log.saidItem.type === 'said') {
        step.note = log.saidItem.text
        log.saidItem.intermediate = true
      }
      log.saidItem = null
      log.items.push(step)
      if (!log.turnStarted) log.turnStarted = now
    }
    if (step.state !== 'running' && !step.endedAt) step.endedAt = now
  }

  // Texts arrive in pieces; the pieces of one text belong together.
  const addText = (log, type, text) => {
    const last = log.items[log.items.length - 1]
    if (last && last.type === type) last.text += text
    else log.items.push({ type, text })
  }

  const handle = (event) => {
    if (event.type === 'changed') {
      changed.add(event.root)
      return
    }
    if (event.type === 'projects') {
      state.projects = event.projects || []
      for (const entry of state.projects) changed.add(entry.root)
      return
    }
    if (event.type === 'close_ask') {
      askClose()
      return
    }
    if (event.type === 'update_done') {
      updateDone(event)
      return
    }
    if (event.type === 'update_ask') {
      // From the menu bar or tray: the same question as at the start, with the same two answers.
      showNote(event.text, [[t('update_go'), runUpdate], [t('dismiss_go'), () => {}]])
      return
    }
    if (event.type === 'model') state.answering[event.conversation] = event.model
    if (event.type === 'mode') {
      state.modes[event.conversation] = event.mode
      logOf(event.conversation).planReady = false // A mode change drops the plan.
      return
    }
    if (event.type === 'planned') {
      const planLog = logOf(event.conversation)
      planLog.planReady = true
      changed.add(planLog.root)
      return
    }
    if (event.type === 'failed' && !event.conversation) {
      state.specError = event.error
      return
    }
    const log = logOf(event.conversation)
    // What Anka does between the model's words, such as checking the code; the next event ends it.
    log.working = event.type === 'working' ? event.text : ''
    switch (event.type) {
      case 'user':
        log.items.push({ type: 'user', text: event.text })
        log.saidItem = null
        break
      case 'note':
        log.items.push({ type: 'note', title: event.title, text: event.text })
        break
      case 'said':
        addText(log, 'said', event.text)
        log.saidItem = log.items[log.items.length - 1]
        break
      case 'thought':
        addText(log, 'thought', event.text)
        break
      case 'step':
        upsertStep(log, event)
        break
      case 'plan':
        log.plan = event.items || []
        break
      case 'approval':
        log.pending = log.pending.filter((item) => item.request !== event.request)
        log.pending.push(event)
        break
      case 'approval_gone':
        log.pending = log.pending.filter((item) => item.request !== event.request)
        break
      case 'finished':
        log.running = false
        log.items.push({ type: 'end', reason: event.reason })
        // The last words of the model are the answer; the setting decides whether they are read.
        if (event.reason === 'end_turn' && log.saidItem) speakAnswer(log.saidItem.text)
        log.proofWanted = true
        changed.add(log.root)
        break
      case 'failed':
        log.running = false
        log.items.push({ type: 'failed', error: event.error })
        log.proofWanted = true
        changed.add(log.root)
        break
      default:
        break
    }
  }

  const applyEvents = async (events) => {
    for (const event of events) handle(event)
    const roots = [...changed].filter(Boolean)
    changed.clear()
    await Promise.all(roots.map(refresh))
    for (const [id, log] of Object.entries(state.logs)) {
      if (!log.proofWanted) continue
      log.proofWanted = false
      const proof = await call('proof', { conversation: id })
      log.proof = proof.ok ? proof.proof : null
    }
    flushQueued()
    render()
  }

  const pump = async () => {
    for (;;) {
      const answer = await call('events')
      if (!answer.ok) {
        banner(t('conn_lost'))
        await pause(2000)
        continue
      }
      banner('')
      if (!(answer.events || []).length) continue
      paneSync(answer.events || [])
      await applyEvents(answer.events || [])
    }
  }

  const sideItem = (title, sub, className, current, onclick) =>
    node(
      'li',
      {},
      node(
        'button',
        { type: 'button', class: `item ${className}`, 'aria-current': current, onclick },
        node('span', { class: 't', text: title }),
        node('span', { class: 's', text: sub }),
      ),
    )

  const conversationItems = (root) =>
    (project(root).conversations || []).map((conversation) =>
      sideItem(
        conversation.title || t('untitled'),
        stateText(conversation),
        isWaiting(conversation) ? 'waiting' : isRunning(conversation) ? 'running' : conversation.state || '',
        Boolean(
          state.selected && state.selected.kind === 'conversation' && state.selected.id === conversation.id,
        ),
        () => {
          state.selected = { kind: 'conversation', root, id: conversation.id }
          render()
        },
      ),
    )

  // The list of every project's conversations, the ones that wait for the user first. A copy of a
  // project is a second line of its conversation, and the specs come last.
  const rowTitle = (row) => (row.more ? '' : row.spec ? row.spec.title : row.conversation.title || t('untitled'))
  const listRows = () => {
    const rows = []
    for (const entry of state.projects.filter((item) => !item.copy_of)) {
      for (const conversation of project(entry.root).conversations || []) {
        rows.push({ root: entry.root, name: entry.name, conversation, copy: '' })
      }
      // The saved conversations of the folder that are not open here: newest first, a page at a time.
      for (const item of (state.earlier[entry.root] || {}).items || []) {
        const conversation = { id: item.id, title: item.title, state: 'earlier', updated: item.updated }
        rows.push({ root: entry.root, name: entry.name, conversation, copy: '', stored: true })
      }
      if ((state.earlier[entry.root] || {}).more) rows.push({ root: entry.root, name: entry.name, more: true })
      // A pinned conversation that is not open stays in the list, so its pin shows after a restart.
      for (const item of project(entry.root).stored || []) {
        if (!item.pinned) continue
        const conversation = { id: item.id, title: item.title, state: 'earlier', pinned: true, colour: item.colour, place: item.place, unread: item.unread }
        rows.push({ root: entry.root, name: entry.name, conversation, copy: '', stored: true })
      }
      for (const copy of copiesOf(entry.root)) {
        for (const conversation of project(copy.root).conversations || []) {
          rows.push({ root: copy.root, name: entry.name, conversation, copy: copy.name })
        }
      }
      for (const spec of project(entry.root).specs || []) {
        rows.push({ root: entry.root, name: entry.name, spec })
      }
    }
    const rank = (row) => {
      if (row.spec) return 3
      if (row.more || (row.stored && !row.conversation.pinned)) return 2.5
      if (isWaiting(row.conversation)) return 0
      return isRunning(row.conversation) ? 1 : 2
    }
    // Pinned conversations come first, in the order the user put them; the rest keep their order.
    const pinnedFirst = (row) => (row.conversation && row.conversation.pinned ? row.conversation.place : Infinity)
    return rows.sort((first, second) => pinnedFirst(first) - pinnedFirst(second) || rank(first) - rank(second))
  }

  // The colours a pinned conversation can carry; the page shows them, the console names them.
  const colourList = () => [
    ['red', t('colour_red')],
    ['green', t('colour_green')],
    ['blue', t('colour_blue')],
    ['yellow', t('colour_yellow')],
    ['magenta', t('colour_magenta')],
    ['cyan', t('colour_cyan')],
  ]

  const rowMark = (conversation) => {
    const parts = []
    if (conversation.pinned && conversation.colour) {
      parts.push(node('span', { class: 'colour-dot', 'data-colour': conversation.colour, 'aria-hidden': 'true' }))
    }
    const elsewhere = elsewhereMark(conversation)
    if (elsewhere) parts.push(elsewhere)
    if (conversation.unread) {
      parts.push(node('span', { class: 'unread-dot', 'aria-hidden': 'true' }))
      parts.push(node('span', { class: 'sr', text: t('conv_unread') }))
    }
    return parts
  }

  // Open the quiet menu of a conversation row; a list refresh keeps it where it was.
  const openConvMenu = (id) => {
    state.convMenu = id
    render()
    const first = document.querySelector('#conv-menu-' + CSS.escape(id) + ' [role="menuitem"]')
    if (first) first.focus()
  }
  const closeConvMenu = (back = true) => {
    const was = state.convMenu
    state.convMenu = ''
    render()
    if (back && was) {
      const row = document.querySelector('[data-row="' + CSS.escape(was) + '"] .row-pick')
      if (row) row.focus()
    }
  }
  // The arrows move between the items of the open menu; Home and End go to its ends.
  const menuKeys = (event) => {
    const items = [...event.currentTarget.querySelectorAll('[role="menuitem"]')]
    const at = items.indexOf(document.activeElement)
    if ((event.key === 'ArrowLeft' || event.key === 'ArrowRight') && document.activeElement.classList.contains('colour-item')) {
      // Left and right go along the row of colour dots only.
      const dots = items.filter((item) => item.classList.contains('colour-item'))
      const step = event.key === 'ArrowRight' ? 1 : -1
      event.preventDefault()
      dots[(dots.indexOf(document.activeElement) + step + dots.length) % dots.length].focus()
      return
    }
    const moves = {
      ArrowDown: () => (at + 1) % items.length,
      ArrowUp: () => (at - 1 + items.length) % items.length,
      Home: () => 0,
      End: () => items.length - 1,
    }
    if (!moves[event.key] || !items.length) return
    event.preventDefault()
    items[moves[event.key]()].focus()
  }

  // One change to a conversation of the list; the list is read again after it.
  const conversationChanged = async (root, name, session, args) => {
    state.convMenu = ''
    const answer = await call(name, { root, session, ...args })
    if (!answer.ok) state.sendError = answer.error
    await refresh(root)
    render()
  }

  const convMenuItems = (row) => {
    const conversation = row.conversation
    const id = conversation.id
    const item = (label, onclick, extra = {}) =>
      node('button', { type: 'button', role: 'menuitem', class: 'menu-item conv-item', onclick, ...extra }, node('span', { text: label }))
    const items = []
    const pin = (on, colour) => () => conversationChanged(row.root, 'conversation_pin', id, { on, colour })
    items.push(conversation.pinned ? item(t('conv_unpin'), pin(false, '')) : item(t('conv_pin'), pin(true, '')))
    if (conversation.pinned) {
      items.push(item(t('conv_up'), () => conversationChanged(row.root, 'conversation_move', id, { step: -1 })))
      items.push(item(t('conv_down'), () => conversationChanged(row.root, 'conversation_move', id, { step: 1 })))
    }
    items.push(node('div', { class: 'menu-sep', role: 'separator' }))
    items.push(item(t('conv_note'), () => {
      state.convMenu = ''
      state.noting = id
      render()
      const field = document.querySelector('[data-row="' + CSS.escape(id) + '"] .note-input')
      if (field) field.focus()
    }))
    items.push(item(t('conv_rename'), () => {
      state.convMenu = ''
      state.renaming = id
      render()
      const field = document.querySelector('[data-row="' + CSS.escape(id) + '"] .rename')
      if (field) field.focus()
    }))
    if (conversation.pinned) {
      // The colours are one row of dots; each is named by its label and by a tooltip.
      items.push(node('div', { class: 'menu-sep', role: 'separator' }))
      items.push(node('div', { class: 'colour-row', role: 'group', 'aria-label': t('conv_colours') },
        colourList().map(([colour, label]) =>
          node('button', { type: 'button', role: 'menuitem', class: 'colour-item', 'data-colour': colour, 'aria-label': label, title: label, onclick: pin(true, colour) },
            node('span', { class: 'colour-dot', 'data-colour': colour, 'aria-hidden': 'true' })))))
    }
    return items
  }

  const listRow = (row) => {
    if (row.more) {
      return node('li', { class: 'more-row' },
        node('button', { type: 'button', class: 'menu-item', onclick: () => loadEarlier(row.root) },
          node('span', { class: 't', text: t('show_earlier') })))
    }
    const selected = state.selected
    const current = row.spec
      ? Boolean(selected && selected.kind === 'spec' && selected.id === row.spec.id)
      : Boolean(selected && selected.kind === 'conversation' && selected.id === row.conversation.id)
    let right = ''
    let className = ''
    if (row.spec) {
      right = t('spec_progress', { done: row.spec.done, total: row.spec.total })
    } else {
      right = stateText(row.conversation)
      className = isWaiting(row.conversation) ? 'waiting' : ''
      // Like Claude's own list: a wide window names a state only when it needs a look.
      if (docked() && !isWaiting(row.conversation) && !isRunning(row.conversation) && row.conversation.state !== 'failed') right = ''
    }
    let sub = ''
    if (row.copy) sub = `${row.name} · ${t('own_copy')}`
    else if (row.root !== currentRoot()) sub = row.name
    const choose = row.spec
      ? () => {
          state.selected = { kind: 'spec', root: row.root, id: row.spec.id }
          state.tab = 'map'
          state.task = null
          state.specFile = ''
          closePop(false)
        }
      : row.stored
        ? () => {
            closePop(false)
            openStored(row.root, { id: row.conversation.id, title: row.conversation.title })
          }
      : () => {
          state.selected = { kind: 'conversation', root: row.root, id: row.conversation.id }
          row.conversation.unread = false
          call('conversation_seen', { root: row.root, session: row.conversation.id })
          closePop(false)
        }
    if (row.spec) {
      return node(
        'li',
        {},
        node(
          'button',
          { type: 'button', class: `menu-item ${className}`, 'aria-current': current ? 'true' : undefined, onclick: choose },
          node(
            'span',
            { class: 'row-main' },
            node('span', { class: 't', text: rowTitle(row) }),
            sub ? node('span', { class: 'sub-line', text: sub }) : '',
          ),
          node('span', { class: 's', text: right }),
        ),
      )
    }
    const conversation = row.conversation
    const id = conversation.id
    const renaming = state.renaming === id
    const menuOpen = state.convMenu === id
    const rename = () => {
      const field = node('input', {
        type: 'text',
        class: 'rename',
        value: conversation.title || '',
        'aria-label': t('conv_rename_label'),
        maxlength: '80',
        onkeydown: (event) => {
          if (event.key === 'Escape') {
            event.stopPropagation()
            state.renaming = ''
            render()
            const back = document.querySelector('[data-row="' + CSS.escape(id) + '"] .row-pick')
            if (back) back.focus()
          } else if (event.key === 'Enter') {
            event.preventDefault()
            const title = event.currentTarget.value.trim()
            state.renaming = ''
            if (title) conversationChanged(row.root, 'conversation_rename', id, { title })
            else render()
          }
        },
      })
      return field
    }
    if (renaming) {
      return node('li', { 'data-row': id }, node('div', { class: 'menu-item rename-row' }, rename()))
    }
    if (state.noting === id) {
      // The note is from the conversation that is open now, and goes to this one as data.
      const field = node('input', {
        type: 'text',
        class: 'note-input',
        placeholder: t('conv_note_label'),
        'aria-label': t('conv_note_label'),
        maxlength: '500',
        onkeydown: async (event) => {
          if (event.key === 'Escape') {
            event.stopPropagation()
            state.noting = ''
            render()
            const back = document.querySelector('[data-row="' + CSS.escape(id) + '"] .row-pick')
            if (back) back.focus()
          } else if (event.key === 'Enter') {
            event.preventDefault()
            const text = event.currentTarget.value.trim()
            const source = state.selected && state.selected.kind === 'conversation' && state.selected.root === row.root ? state.selected.id : ''
            if (!text) return
            if (!source) {
              banner(t('note_no_source'))
              return
            }
            state.noting = ''
            const answer = await call('leave_note', { root: row.root, session: id, from: source, text })
            if (answer.ok) banner(t('note_sent'))
            else state.sendError = answer.error
            render()
          }
        },
      })
      return node('li', { 'data-row': id }, node('div', { class: 'menu-item rename-row' }, field))
    }
    return node(
      'li',
      { 'data-row': id, class: 'conv-row' },
      node(
        'button',
        {
          type: 'button',
          class: `menu-item row-pick ${className}`,
          'aria-current': current ? 'true' : undefined,
          onclick: choose,
          onkeydown: (event) => {
            if (event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey)) {
              event.preventDefault()
              openConvMenu(id)
            }
          },
          oncontextmenu: (event) => {
            event.preventDefault()
            openConvMenu(id)
          },
        },
        node(
          'span',
          { class: 'row-main' },
          node('span', { class: 't', text: rowTitle(row) }),
          sub ? node('span', { class: 'sub-line', text: sub }) : '',
        ),
        // A wide window shows a state as a small dot, like Claude's list; the words stay for a screen reader.
        docked() && right
          ? node('span', { class: 's' }, rowMark(conversation),
              node('span', { class: `state-dot ${isWaiting(conversation) ? 'waiting' : isRunning(conversation) ? 'running' : 'failed'}`, title: right, 'aria-hidden': 'true' }),
              node('span', { class: 'sr', text: right }))
          : node('span', { class: 's' }, rowMark(conversation), right),
      ),
      node('button', {
        type: 'button',
        class: 'row-more',
        'aria-label': t('conv_menu'),
        'aria-haspopup': 'menu',
        'aria-expanded': menuOpen ? 'true' : 'false',
        onclick: () => (menuOpen ? closeConvMenu() : openConvMenu(id)),
      }, '…'),
      menuOpen
        ? node('div', { class: 'row-menu', id: `conv-menu-${id}`, role: 'menu', 'aria-label': t('conv_menu'), onkeydown: menuKeys },
            convMenuItems(row))
        : '',
    )
  }

  const renderNav = () => {
    const text = state.find.text.trim().toLowerCase()
    const rows = listRows().filter((row) => !text || rowTitle(row).toLowerCase().includes(text))
    $('list').replaceChildren(...rows.map(listRow))
    // While a search is typed, the results are the only list: the rows would repeat them below.
    $('list').hidden = Boolean(text)
    $('new-job').disabled = !state.projects.length
  }

  const openFolder = async () => {
    const answer = await call('open_project')
    if (!answer.ok) {
      state.sendError = answer.error
    } else if (answer.project) {
      if (!state.projects.some((entry) => entry.root === answer.project.root)) {
        state.projects.push(answer.project)
      }
      await refresh(answer.project.root)
      state.selected = firstSelection(answer.project.root)
      await checkTrust(answer.project.root)
    }
    render()
  }

  // What someone opened stays open when the page is drawn again.
  const remembered = (key) => ({
    open: state.open.has(key),
    ontoggle: (event) => {
      if (event.currentTarget.open) state.open.add(key)
      else state.open.delete(key)
    },
  })

  const renderItem = (item) => {
    if (item.type === 'user') return node('p', { class: 'msg-user', text: item.text })
    if (item.type === 'said') {
      const block = node('div', { class: 'said' })
      renderMarkdown(block, item.text, openLink)
      return block
    }
    if (item.type === 'thought') {
      return node(
        'details',
        { class: 'thought', ...remembered(`thought-${item.text.slice(0, 40)}`) },
        node('summary', { text: t('thought') }),
        node('p', { text: item.text }),
      )
    }
    if (item.type === 'end') {
      // An answer that is there needs no "done" under it; a stop is said.
      return item.reason === 'end_turn' ? null : node('p', { class: 'end', text: t('turn_stopped') })
    }
    if (item.type === 'saved') {
      // A file that was opened: shown only. It gives no right, and nothing in it is sent anywhere.
      return node(
        'section',
        { class: 'saved-file' },
        node('p', { class: 'note-from', text: t('saved_head', { name: item.name }) }),
        item.turns.map((turn) =>
          node('div', { class: 'saved-turn' },
            node('p', { class: 'saved-request', text: turn.request }),
            node('p', { class: 'saved-answer', text: turn.answer || '' }))),
      )
    }
    if (item.type === 'note') {
      // A note from another conversation: it is data, shown as a note, and it never reads as a request.
      return node(
        'aside',
        { class: 'note-card' },
        node('p', { class: 'note-from', text: t('note_from', { title: item.title || t('untitled') }) }),
        node('p', { class: 'note-text', text: item.text }),
      )
    }
    if (item.type === 'summary') {
      // The summary stands where it was made; undo brings back what it covers.
      return node(
        'p',
        { class: 'summary-note' },
        node('span', { text: item.undone ? t('summary_undone') : t('summary_done') }),
        item.undone
          ? ''
          : node('button', {
              type: 'button',
              class: 'btn quiet',
              text: t('summary_undo'),
              onclick: async () => {
                const { root, id } = state.selected
                const answer = await call('undo_summary', { root, session: id })
                if (answer.ok) item.undone = true
                else state.sendError = answer.error
                render()
              },
            }),
      )
    }
    if (item.type === 'failed') {
      return node('p', { class: 'error', role: 'alert', text: t('turn_failed', { error: item.error }) })
    }
    return null
  }

  const approvalOption = (kind, first) => {
    if (kind && /^allow/.test(kind) && first) return 'primary'
    return ''
  }

  const approvalCards = (log) => {
    const cards = log.pending.map((approval, index) => {
      const first = index === 0
      return node(
        'section',
        {
          class: 'card',
          role: 'alertdialog',
          tabindex: '-1',
          'aria-labelledby': `approval-title-${index}`,
          'aria-describedby': `approval-detail-${index}`,
          'data-request': approval.request,
        },
        node(
          'div',
          { class: 'card-head' },
          node(
            'div',
            { class: 'card-text' },
            node('h2', { id: `approval-title-${index}`, text: approval.title }),
            node('p', { id: `approval-detail-${index}`, text: approval.detail || '' }),
          ),
        ),
        approval.command ? node('code', { class: 'command', text: approval.command }) : null,
        approval.diff
          ? node('div', { class: 'diff asked', tabindex: '0' }, diffLines(approval.diff.lines))
          : null,
        node(
          'div',
          { class: 'buttons' },
          (approval.options || []).map((option, position) =>
            node('button', {
              type: 'button',
              class: `btn ${approvalOption(option.kind, first && position === firstAllow(approval.options))}`,
              text: option.label,
              onclick: () => answerApproval(approval, option),
            }),
          ),
        ),
      )
    })
    return cards
  }

  const firstAllow = (options = []) => options.findIndex((option) => /^allow/.test(option.kind || ''))

  const answerApproval = async (approval, option) => {
    const answer = await call('answer', { request: approval.request, option: option.id })
    if (!answer.ok) return sendError(answer.error)
    state.sendError = ''
    for (const log of Object.values(state.logs)) {
      log.pending = log.pending.filter((item) => item.request !== approval.request)
    }
    render()
  }

  // Plan it first: a conversation writes the requirements, then the design, then the tasks.
  // Each file is an ordinary edit that the user approves in the conversation.
  const startPlan = async (root, name, file, extra = {}) => {
    const answer = await call('spec_plan', { root, name, file, ...extra })
    if (!answer.ok) return { ok: false, error: answer.error }
    state.selected = { kind: 'conversation', root, id: answer.conversation }
    await refresh(root)
    return { ok: true }
  }

  const planCard = (root) => {
    const draft = state.plan
    const idea = node('textarea', {
      id: 'plan-idea',
      rows: '2',
      placeholder: t('plan_idea_placeholder'),
      'aria-label': t('plan_idea_label'),
      text: draft.idea,
      oninput: (event) => { draft.idea = event.target.value },
    })
    const name = node('input', {
      type: 'text',
      id: 'plan-name',
      placeholder: t('plan_name_placeholder'),
      'aria-label': t('plan_name_label'),
      value: draft.name,
      oninput: (event) => { draft.name = event.target.value },
    })
    return node(
      'form',
      {
        class: 'plan-card',
        'aria-label': t('plan_title'),
        onsubmit: async (event) => {
          event.preventDefault()
          draft.error = ''
          const answer = await startPlan(root, draft.name.trim(), 'requirements.md', { idea: draft.idea.trim() })
          if (!answer.ok) draft.error = answer.error
          else Object.assign(draft, { idea: '', name: '' })
          render()
        },
      },
      node('h3', { text: t('plan_title') }),
      node('p', { class: 'muted', text: t('plan_sub') }),
      node('label', { class: 'plan-field' }, node('span', { text: t('plan_idea_label') }), idea),
      node('label', { class: 'plan-field' }, node('span', { text: t('plan_name_label') }), name),
      draft.error ? node('p', { class: 'error', role: 'alert', text: draft.error }) : '',
      node('div', { class: 'buttons' }, node('button', { type: 'submit', class: 'btn primary', text: t('plan_button') })),
    )
  }

  const renderConversation = () => {
    const { root, id } = state.selected
    const log = id ? state.logs[id] : null
    $('head').replaceChildren()
    const body = $('body')
    const atBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 24
    const keep = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.key : ''
    // Only the newest turns are drawn; "Show earlier" above them draws the turns before, a page at a time.
    const from = log ? shownFrom(log) : 0
    const items = log ? groupItems(log.items.slice(from), log) : []
    if (from > 0) {
      items.unshift(node('div', { class: 'show-earlier' }, node('button', { type: 'button', class: 'link-button', text: t('show_earlier'), onclick: () => { log.turnsShown = (log.turnsShown || SHOWN_TURNS) + SHOWN_TURNS; render() } })))
    }
    if (log && log.running && id) {
      const from = log.items.map((item) => item.type).lastIndexOf('user')
      const block = activityBlock(log, id)
      if (block) items.push(block)
    }
    // A finished plan waits for the go: the same message as typing "go" in the box.
    if (log && log.planReady && !log.running && id) {
      // Or, in one press, leave Plan for Automatic and carry it out without a question per change.
      items.push(node('div', { class: 'plan-go' },
        node('button', { type: 'button', class: 'btn primary', onclick: async () => { await setMode('auto'); sendText('go') } }, t('plan_go_auto')),
        node('button', { type: 'button', class: 'btn', onclick: () => sendText('go') }, t('plan_go'))))
    }
    if (!items.length) {
      // A new job says what it is for and nothing more; planning is one click away.
      body.replaceChildren(
        node(
          'div',
          { class: 'empty' },
          mascot(),
          node('h2', { text: t('conv_empty_title') }),
          id
            ? ''
            : node('button', {
                type: 'button',
                class: 'link-button',
                'aria-expanded': String(state.planOpen),
                text: t('plan_title'),
                onclick: () => {
                  state.planOpen = !state.planOpen
                  render()
                },
              }),
        ),
        id || !state.planOpen ? '' : planCard(root),
      )
    } else {
      body.replaceChildren(...items)
    }
    if (log && log.proof && !log.running) body.append(proofCard(log.proof))
    ensureProof(id, log)
    // New output follows the bottom unless you scrolled up to read; your own message always goes there.
    if (atBottom || state.scrollEnd) body.scrollTop = body.scrollHeight
    state.scrollEnd = false
    const list = body.querySelector('.activity .groups')
    if (list) {
      if (id in state.activityScroll) list.scrollTop = state.activityScroll[id]
      else {
        const running = list.querySelector('.row.running')
        if (running) list.scrollTop = running.offsetTop
      }
    }
    const again = keep ? [...body.querySelectorAll('[data-key]')].find((item) => item.dataset.key === keep) : null
    if (again) again.focus({ preventScroll: true })

    renderWhere(id ? null : root)
    drawModels()
    $('detail').hidden = true
    // A question about the project's own files comes first, and nothing is sent before it is answered.
    const trust = root ? state.trust[root] : null
    const asking = Boolean(trust && trust.question)
    const panel = asking ? [trustCard(root, trust)] : trust && trust.declined ? [trustOff(root)] : []
    $('approvals').replaceChildren(...panel, ...(!asking && log ? approvalCards(log) : []))
    $('box').hidden = false
    $('composer').hidden = asking
    const pending = Boolean(log && log.pending.length) && !asking
    const running = Boolean(log && log.running)
    // A question waiting says what to type instead; a running job says that typing is allowed.
    $('ask').setAttribute(
      'placeholder',
      pending ? t('ask_placeholder') : running ? t('working_placeholder') : t('composer_placeholder'),
    )
    $('send-error').textContent = state.sendError
    renderQueued(id)
    updateSend()
    focusNewApproval(log)
  }

  // The message written while Anka works, sent when it is done: shown with a way back to edit it.
  const renderQueued = (id) => {
    const item = id ? state.queued[id] : null
    const line = $('queued')
    line.hidden = !item
    line.replaceChildren(
      ...(item
        ? [
            node('span', {
              text: t('queued_note', { text: item.text || item.files.map((file) => file.name).join(', ') }),
            }),
            node('button', { type: 'button', class: 'btn link', text: t('queued_edit'), onclick: () => editQueued(id) }),
          ]
        : []),
    )
  }

  const editQueued = (id) => {
    const item = state.queued[id]
    if (!item) return
    delete state.queued[id]
    $('ask').value = item.text
    state.attachments = item.files.concat(state.attachments)
    renderAttachments()
    fitBox($('ask'))
    render()
    $('ask').focus()
  }

  // The button of the box stops the work while the box is empty, and sends what is written otherwise.
  const updateSend = () => {
    const sel = state.selected
    const log = sel && sel.id ? state.logs[sel.id] : null
    const stopping = Boolean(log && log.running) && !$('ask').value.trim() && !state.attachments.length
    const send = $('send')
    send.type = stopping ? 'button' : 'submit'
    send.setAttribute('aria-label', stopping ? t('stop') : t('send'))
    send.classList.toggle('stop', stopping)
    $('go-send').hidden = stopping
    $('go-stop').hidden = !stopping
  }

  // ---- The steps of an answer. While it runs: one line, and the list when someone opens it.
  // When it is done: one line for the whole turn, the list on demand. Words come from what happened.
  const TEST_RUN = /pytest|unittest|\bnpm (run )?test\b|\byarn test\b|\bgo test\b|\bcargo test\b|jest|vitest|mocha|rspec|\bctest\b/i
  const GROUP_MARK = { done: '✓', running: '▶', open: '○', failed: '✕', unfinished: '!' }

  const isOpen = (key, byDefault) => (state.toggled.has(key) ? state.toggled.get(key) : byDefault)
  const toggle = (key, byDefault) => {
    state.toggled.set(key, !isOpen(key, byDefault))
    render()
  }

  const pad = (number) => String(number).padStart(2, '0')
  const clockOf = (ms) => {
    const seconds = Math.max(0, Math.floor(ms / 1000))
    const hours = Math.floor(seconds / 3600)
    const minutes = Math.floor((seconds % 3600) / 60)
    return hours ? `${hours}:${pad(minutes)}:${pad(seconds % 60)}` : `${minutes}:${pad(seconds % 60)}`
  }

  const isTestRun = (step) => step.kind === 'execute' && TEST_RUN.test(`${step.subject || ''} ${step.title || ''}`)

  // Without a plan, actions are grouped by what they are; the model's claim is not used here.
  const ruleOf = (step) => {
    if (step.kind === 'edit' || step.kind === 'delete') return 'change'
    if (isTestRun(step)) return 'tests'
    if (step.kind === 'read' || step.kind === 'search' || step.kind === 'fetch') return 'look'
    return 'check'
  }
  const ruleName = (rule) => {
    if (rule === 'look') return t('group_look')
    if (rule === 'change') return t('group_change')
    if (rule === 'tests') return t('group_tests')
    return t('group_check')
  }

  const actionWords = (step) => {
    const what = step.subject || step.title || ''
    if (!what) return t('step_other')
    if (isTestRun(step)) return t('act_tests', { what })
    if (step.kind === 'read') return t('act_read', { what })
    if (step.kind === 'search') return t('act_search', { what })
    if (step.kind === 'edit') return t('act_edit', { what })
    if (step.kind === 'delete') return t('act_delete', { what })
    if (step.kind === 'execute') return t('act_run', { what })
    if (step.kind === 'fetch') return t('act_fetch', { what })
    if (step.kind === 'think') return t('act_think', { what })
    return t('act_other', { what })
  }

  const countIn = (text, word) => {
    const found = [...String(text || '').matchAll(new RegExp(`(\\d+) ${word}\\b`, 'g'))]
    return found.length ? Number(found[found.length - 1][1]) : null
  }
  // What a test run said at its end. Only a number the output shows is counted.
  const testCounts = (step) => {
    const text = step.result || step.output || ''
    const ran = /^Ran (\d+) tests? in /m.exec(text) // Python's unittest says it in its own way.
    if (ran) {
      const wrong = [...text.matchAll(/\b(?:failures|errors)=(\d+)/g)].reduce((sum, found) => sum + Number(found[1]), 0)
      return { passed: Number(ran[1]) - wrong, failed: wrong, known: true }
    }
    const passed = countIn(text, 'passed')
    const failed = countIn(text, 'failed')
    return { passed: passed || 0, failed: failed || 0, known: passed !== null || failed !== null }
  }

  const stepWord = (step, live) => {
    if (step.state === 'failed') return t('step_failed')
    if (step.state === 'running') return live ? t('step_running') : t('step_unfinished')
    return t('state_done')
  }
  const resultOf = (step, live) => {
    if (isTestRun(step) && step.state !== 'running') {
      const counts = testCounts(step)
      if (counts.known && counts.failed) return counted(counts.failed, 'test_failed_one', 'test_failed_many')
      if (counts.known) return counted(counts.passed, 'test_passed_one', 'test_passed_many')
    }
    return stepWord(step, live)
  }

  // The time from the first start to the last end; running time is counted up from the start.
  const spanOf = (steps, live) => {
    const started = steps.map((step) => step.startedAt).filter(Boolean)
    if (!started.length) return null
    const running = live && steps.some((step) => step.state === 'running')
    const ended = steps.map((step) => step.endedAt).filter(Boolean)
    return {
      since: Math.min(...started),
      until: running || !ended.length ? null : Math.max(...ended),
      running,
    }
  }
  const timeNode = (span) => {
    if (!span) return ''
    if (span.running) return node('span', { class: 'time', 'data-since': String(span.since), text: clockOf(Date.now() - span.since) })
    if (!span.until) return ''
    return node('span', { class: 'time', text: clockOf(span.until - span.since) })
  }

  // Steps under the plan step they were done for, in the plan's order while it runs. The rest are
  // formed by rule, one group after another. A group's key stays the same while updates arrive.
  const groupSteps = (steps, plan, live, of = '') => {
    const groups = []
    const byText = new Map()
    const add = (title, item, key) => {
      const group = { title, item, key, steps: [], note: '', planned: false }
      groups.push(group)
      return group
    }
    if (live) {
      for (const item of plan) {
        const group = add(item.text, item, `p:${of}:${item.text}`)
        if (!byText.has(item.text)) byText.set(item.text, group)
      }
    }
    let open = null
    let openRule = ''
    for (const step of steps) {
      if (step.planText) {
        let group = byText.get(step.planText)
        if (!group) {
          group = add(step.planText, null, `p:${of}:${step.planText}`)
          byText.set(step.planText, group)
        }
        group.steps.push(step)
        group.planned = true
        if (step.note) group.note = step.note
        open = null
        continue
      }
      const rule = ruleOf(step)
      if (!open || openRule !== rule || step.note) {
        open = add(step.note || ruleName(rule), null, `r:${rule}:${step.id}`)
        openRule = rule
      }
      open.steps.push(step)
    }
    return groups
  }

  const stateOf = (group, live) => {
    if (group.item && live) return group.item.state || 'open'
    if (group.steps.some((step) => step.state === 'running')) return live ? 'running' : 'unfinished'
    if (group.steps.some((step) => step.state === 'failed')) return 'failed'
    return group.steps.length ? 'done' : 'open'
  }
  const stateLabel = (state) => {
    if (state === 'running') return t('state_running')
    if (state === 'done') return t('state_done')
    if (state === 'failed') return t('step_failed')
    if (state === 'unfinished') return t('step_unfinished')
    return t('state_idle')
  }

  // A view a tool server shows opens in a window of its own, after a click; see view_window.py.
  // A view a step showed: one card under the answer, with its name, an Open button and a "?"
  // that says what it may do. The step's own detail does not repeat it.
  const viewCard = (view) =>
    node(
      'div',
      { class: 'view-card' },
      node('span', { class: 'view-name', text: t('view_card_name', { server: view.server }) }),
      ' ',
      node('button', {
        type: 'button',
        class: 'btn',
        text: t('view_card_open'),
        onclick: async (event) => {
          const card = event.currentTarget.parentNode
          const answer = await call('open_view', { id: view.id })
          if (!answer.ok) card.append(node('span', { class: 'muted', text: ' ' + answer.error }))
        },
      }),
      ' ',
      node('span', { class: 'view-help', title: t('view_from', { server: view.server }), 'aria-label': t('view_from', { server: view.server }), text: '?' }),
    )
  // The views of the steps between the request and this answer, once each.
  const viewsBefore = (log, entry) => {
    const place = log.items.indexOf(entry)
    const found = []
    const seen = new Set()
    for (const item of log.items.slice(0, place)) {
      if (item.type === 'user') {
        found.length = 0
        seen.clear()
      }
      if (item.type === 'step' && item.view && typeof item.view === 'object' && !seen.has(item.view.id)) {
        seen.add(item.view.id)
        found.push(item.view)
      }
    }
    return found
  }

  // A picture a tool server returned: small, its bytes asked for by id; Open shows it in a view window.
  const pictureOf = (picture) => {
    const img = node('img', { class: 'picture-img', alt: picture.name })
    call('picture', { id: picture.id }).then((answer) => {
      if (answer.ok) img.src = answer.url
      else img.remove()
    })
    return node(
      'div',
      { class: 'picture' },
      img,
      node('span', { class: 'muted', text: t('picture_line', { name: picture.name, size: picture.size }) }),
      node('button', {
        type: 'button',
        class: 'btn',
        text: t('view_card_open'),
        onclick: () => call('open_picture', { id: picture.id, name: picture.name }),
      }),
    )
  }

  const detailOf = (step) => {
    const parts = []
    if (step.diff && typeof step.diff === 'object') parts.push(node('div', { class: 'diff' }, diffLines(step.diff.lines)))
    if (step.output) parts.push(node('pre', { text: step.output }))
    for (const picture of step.pictures || []) parts.push(pictureOf(picture))
    return node('div', { class: 'detail-of' }, parts.length ? parts : node('p', { class: 'muted', text: t('step_nothing') }))
  }

  const actionRow = (step, live) => {
    const key = `a-${step.id}`
    const open = isOpen(key, false)
    const amount = step.diff && typeof step.diff === 'object'
      ? node('span', { class: 'amount' }, node('span', { class: 'add', text: `+${step.diff.added || 0}` }), node('span', { class: 'del', text: `-${step.diff.removed || 0}` }))
      : ''
    return node(
      'li',
      { class: `action ${step.state || ''}` },
      node(
        'button',
        { type: 'button', class: 'action-head', 'aria-expanded': String(open), 'data-key': key, onclick: () => toggle(key, false) },
        node('span', { class: 'what', text: actionWords(step) }),
        amount,
        timeNode(spanOf([step], live)),
        node('span', { class: 'result', text: resultOf(step, live) }),
      ),
      open ? detailOf(step) : '',
    )
  }

  // One group: its state word and time always; its actions only while it is open.
  const groupRow = (group, live) => {
    const state = stateOf(group, live)
    const byDefault = live && state === 'running'
    const open = isOpen(group.key, byDefault)
    const head = node(
      'button',
      { type: 'button', class: `group ${state}`, 'aria-expanded': String(open), 'data-key': group.key, onclick: () => toggle(group.key, byDefault) },
      node('span', { class: 'gmark', 'aria-hidden': 'true', text: GROUP_MARK[state] || '○' }),
      node('span', { class: 'gtitle', text: group.title }),
      node('span', { class: 'gword', text: stateLabel(state) }),
      timeNode(spanOf(group.steps, live)),
    )
    const note = group.planned && group.note && state === 'running' && live
      ? node('p', { class: 'note', text: group.note })
      : ''
    const rows = open && group.steps.length ? node('ol', { class: 'actions' }, group.steps.map((step) => actionRow(step, live))) : ''
    return node('li', { class: `row ${state}` }, head, note, rows)
  }

  // While it runs: one line that says what Anka does now. A click opens its steps.
  const activityBlock = (log, id) => {
    const key = `activity-${id}`
    const open = isOpen(key, false)
    const from = log.items.map((item) => item.type).lastIndexOf('user')
    const steps = log.items.slice(from + 1).filter((item) => item.type === 'step')
    const now = steps.filter((step) => step.state === 'running').pop()
    const line = node(
      'button',
      { type: 'button', class: 'activity-line', 'aria-expanded': String(open), 'data-key': key, onclick: () => toggle(key, false) },
      node('span', { class: 'dot', 'aria-hidden': 'true' }),
      node('span', { class: 'parts', text: log.pending.length ? t('state_waiting') : now ? actionWords(now) : log.working || t('thinking') }),
    )
    // A question in the input box already says what is waited for.
    if (!open && log.pending.length) return ''
    if (!open) return node('div', { class: 'activity' }, line)
    const groups = groupSteps(steps, log.plan || [], true, `${id}:${from}`)
    return node(
      'div',
      { class: 'activity open' },
      line,
      node(
        'ol',
        { class: 'groups', 'aria-label': t('plan'), onscroll: (event) => { state.activityScroll[id] = event.currentTarget.scrollTop } },
        groups.map((group) => groupRow(group, true)),
      ),
    )
  }

  // What a finished turn did, in words: the files it changed and what the tests said.
  // An empty string when there is nothing to say about tests.
  const testsWords = (steps) => {
    const runs = steps.filter((step) => isTestRun(step) && step.state !== 'running').map(testCounts)
    if (!runs.length) return ''
    // The last run says how it ended; adding up repeated runs would count tests twice.
    const last = runs[runs.length - 1]
    if (last.failed) return counted(last.failed, 'test_failed_one', 'test_failed_many')
    return last.known ? t('fold_tests_passed') : t('fold_tests_unknown')
  }
  // The grey line that stands for a finished turn: "2 files changed, tests passed ›".
  const foldLine = (turn) => {
    const parts = []
    const files = new Set(
      turn.steps
        .filter((step) => (step.kind === 'edit' || step.kind === 'delete') && step.state === 'done')
        .map((step) => (step.diff && step.diff.path) || step.subject || step.title)
        .filter(Boolean),
    )
    if (files.size) parts.push(counted(files.size, 'fold_files_changed_one', 'fold_files_changed_many'))
    const tests = testsWords(turn.steps)
    if (tests) parts.push(tests)
    const steps = groupSteps(turn.steps, [], false).length
    if (!parts.length) parts.push(counted(steps, 'fold_step_one', 'fold_step_many'))
    if (turn.steps.some((step) => step.state === 'failed')) parts.push(t('fold_step_failed'))
    return `${parts.join(', ')} \u203a`
  }
  const foldBlock = (turn) => {
    const key = `fold-${turn.steps[0].id}`
    const open = isOpen(key, false)
    const line = node(
      'button',
      { type: 'button', class: 'worked-line', 'aria-expanded': String(open), 'data-key': key, onclick: () => toggle(key, false) },
      node('span', { class: 'parts', text: foldLine(turn) }),
    )
    if (!open) return node('div', { class: 'worked' }, line)
    const groups = groupSteps(turn.steps, [], false, turn.steps[0].id)
    return node('div', { class: 'worked' }, line, node('ol', { class: 'groups' }, groups.map((group) => groupRow(group, false))))
  }

  // Beside each request, as in Claude Code: go back to before it. Asked first: files and the
  // conversation, or the conversation only. The request comes back into the box to change and send.
  const REWIND_ICON = 'M9 14 4 9l5-5M4 9h10.5a5.5 5.5 0 0 1 0 11H11'
  const withRewind = (bubble, log, entry) => {
    const selected = state.selected
    if (!selected || selected.kind !== 'conversation') return bubble
    const { root, id } = selected
    // Only a request that is in the conversation once can be found again by the engine.
    if (log.items.filter((item) => item.type === 'user' && item.text === entry.text).length !== 1) return bubble
    const key = `rewind-${log.items.indexOf(entry)}`
    const go = async (files) => {
      state.rewindAsk = ''
      const answer = await call('conversation_rewind', { root, session: id, request: entry.text, files })
      if (!answer.ok) {
        state.sendError = answer.error
        render()
        return
      }
      log.items.splice(log.items.indexOf(entry))
      log.planReady = false
      const box = $('ask')
      box.value = entry.text
      render()
      box.focus()
      if (files) refresh(root).then(render)
    }
    const button = node('button', {
      type: 'button',
      class: 'rewind',
      title: t('rewind_here'),
      'aria-label': t('rewind_here'),
      onclick: () => { state.rewindAsk = state.rewindAsk === key ? '' : key; render() },
    }, tabIcon(REWIND_ICON))
    const parts = [node('div', { class: 'user-row' }, button, bubble)]
    if (state.rewindAsk === key) {
      parts.push(node('div', { class: 'rewind-ask', role: 'group', 'aria-label': t('rewind_here') },
        node('span', { text: t('rewind_ask') }),
        node('button', { type: 'button', class: 'btn primary', text: t('rewind_files'), onclick: () => go(true) }),
        node('button', { type: 'button', class: 'btn', text: t('rewind_talk'), onclick: () => go(false) }),
        node('button', { type: 'button', class: 'btn quiet', text: t('answer_cancel'), onclick: () => { state.rewindAsk = ''; render() } })))
    }
    return node('div', { class: 'user-turn' }, ...parts)
  }

  // Steps that follow each other form one turn. A turn that is still running is shown by the
  // activity line at the top; a finished one is folded into one line where its steps began.
  const groupItems = (entries, log) => {
    const turns = []
    const turnOf = new Map()
    let turn = null
    for (const entry of entries) {
      if (entry.type === 'step') {
        if (!turn) {
          turn = { steps: [], emitted: false }
          turns.push(turn)
        }
        turn.steps.push(entry)
        turnOf.set(entry, turn)
      } else if (['user', 'end', 'failed'].includes(entry.type)) {
        if (turn) turn.closed = true
        turn = null
      }
    }
    const last = turns[turns.length - 1]
    if (last) last.live = Boolean(log && log.running) && !last.closed
    const live = Boolean(log && log.running)
    const lastUser = entries.map((entry) => entry.type).lastIndexOf('user')
    const out = []
    pageLog = log
    for (const entry of entries) {
      if (entry.type === 'step') {
        const owner = turnOf.get(entry)
        if (owner.emitted) continue
        owner.emitted = true
        if (!owner.live) out.push(foldBlock(owner))
        continue
      }
      // While it works, what Anka tells stays readable; afterwards it folds with the actions.
      if (entry.type === 'said' && entry.intermediate && !(live && entries.indexOf(entry) > lastUser)) continue
      let rendered = renderItem(entry)
      if (rendered && entry.type === 'user' && log && !log.running) rendered = withRewind(rendered, log, entry)
      if (rendered && entry.type === 'said' && !entry.intermediate && log && !log.running) {
        rendered = answerWithTools(rendered, log, entry, entry === lastAnswer(log))
      }
      if (rendered && entry.type === 'said' && !entry.intermediate && log && !log.running) {
        const cards = viewsBefore(log, entry)
        if (cards.length) rendered = node('div', {}, rendered, node('div', { class: 'view-cards' }, cards.map(viewCard)))
      }
      if (rendered) out.push(rendered)
    }
    return out
  }

  // Under a finished answer: "Summarize before this", asked first. The request it answers and what
  // follows it stay; what came before is put into a summary, and undo brings it back.
  const lastAnswer = (log) => [...log.items].reverse().find((item) => item.type === 'said' && !item.intermediate)

  // The kept answers to the last request: "2 / 3" under it, left and right to move between them.
  const answerChoices = (root, id, log, entry) => {
    const record = (project(root).conversations || []).find((item) => item.id === id)
    const total = record && record.answers ? record.answers : 1
    if (total < 2) return null
    const shown = log.answerPos || 1
    const step = async (move) => {
      const answer = await call('answer_step', { root, session: id, step: move })
      if (!answer.ok) {
        state.sendError = answer.error
      } else {
        entry.text = answer.answer
        log.answerPos = ((shown - 1 + move + answer.count) % answer.count) + 1
      }
      render()
    }
    return node('div', { class: 'answer-count' },
      node('button', { type: 'button', class: 'btn quiet answer-step', 'aria-label': t('answer_left'), text: '‹', onclick: () => step(-1) }),
      node('span', { class: 'answer-number', text: t('answer_count', { shown, total }) }),
      node('button', { type: 'button', class: 'btn quiet answer-step', 'aria-label': t('answer_right'), text: '›', onclick: () => step(1) }))
  }

  const answerWithTools = (block, log, entry, isLast) => {
    const { root, id } = state.selected
    const place = log.items.indexOf(entry)
    const requests = log.items.slice(0, place).filter((item) => item.type === 'user')
    const request = requests.length ? requests[requests.length - 1].text : ''
    const key = `${id}|${place}`
    const tools = []
    // Save and picture: the user names the file in the window's own dialog; nothing is written before.
    const quick = [
      node('button', {
        type: 'button',
        class: 'btn quiet',
        text: t('answer_picture'),
        onclick: async () => {
          const answer = await call('save_picture', { root, text: entry.text })
          if (!answer.ok) state.sendError = answer.error
          render()
        },
      }),
    ]
    if (isLast) {
      quick.push(node('button', {
        type: 'button',
        class: 'btn quiet',
        text: t('answer_save_conversation'),
        onclick: async () => {
          const answer = await call('save_conversation', { root, session: id })
          if (!answer.ok) state.sendError = answer.error
          render()
        },
      }))
      quick.push(node('button', {
        type: 'button',
        class: 'btn quiet',
        text: t('answer_open_saved'),
        onclick: async () => {
          const answer = await call('open_saved', { root })
          if (!answer.ok) state.sendError = answer.error
          else if (answer.name) log.items.push({ type: 'saved', name: answer.name, turns: answer.turns })
          render()
        },
      }))
    }
    tools.push(node('div', { class: 'answer-tools' }, ...quick))
    if (isLast) {
      const choices = answerChoices(root, id, log, entry)
      if (choices) tools.push(choices)
    }
    // Only a request that is named once can be found again by the engine; with one before it, there is something to summarize.
    const named = log.items.filter((item) => item.type === 'user' && item.text === request).length === 1
    if (requests.length > 1 && named) {
      if (state.summaryAsk === key) {
        tools.push(
          node('p', { class: 'summary-ask', text: t('answer_summarize_ask') }),
          node('div', { class: 'buttons' },
            node('button', { type: 'button', class: 'btn', text: t('answer_cancel'), onclick: () => { state.summaryAsk = ''; render() } }),
            node('button', {
              type: 'button',
              class: 'btn primary',
              text: t('answer_summarize_yes'),
              onclick: async () => {
                state.summaryAsk = ''
                const answer = await call('summarize_before', { root, session: id, request })
                if (answer.ok) log.items.push({ type: 'summary', id: `${Date.now()}`, undone: false })
                else state.sendError = answer.error
                render()
              },
            })),
        )
      } else {
        tools.push(node('div', { class: 'answer-tools' }, node('button', {
          type: 'button',
          class: 'btn quiet',
          text: t('answer_summarize'),
          onclick: () => { state.summaryAsk = key; render() },
        })))
      }
    }
    return node('div', { class: 'answer-block' }, block, ...tools)
  }

  const focusNewApproval = (log) => {
    const first = log && log.pending[0]
    if (!first || first.request === state.shownApproval) return
    state.shownApproval = first.request
    const typing = document.activeElement && document.activeElement.id === 'ask'
    if (!typing) {
      const card = document.querySelector('[role="alertdialog"]')
      if (card) card.focus()
    }
  }

  const content = (value) => {
    const box = node('div', { class: 'content' })
    if (Array.isArray(value)) {
      for (const item of value) {
        const text = typeof item === 'string' ? item : String(item.text ?? '')
        const number = typeof item === 'object' && item.n !== undefined ? `${item.n}.` : ''
        box.append(node('div', { class: 'item-row' }, node('b', { text: number }), node('span', { text })))
      }
    } else if (typeof value === 'string' && value.trim()) {
      renderMarkdown(box, value, openLink)
    } else {
      box.append(node('p', { class: 'muted', text: t('nothing_yet') }))
    }
    return box
  }

  // The next file of a plan is offered once the one before it is written; nothing starts by itself.
  const nextPlan = (spec, root) => {
    const missing = spec.missing || []
    const file = missing.includes('design.md') ? 'design.md' : missing.includes('tasks.md') ? 'tasks.md' : ''
    if (!file || missing.includes('requirements.md')) return ''
    const design = file === 'design.md'
    return node(
      'div',
      { class: 'next-plan' },
      node('p', { class: 'muted', text: t(design ? 'plan_next_design' : 'plan_next_tasks') }),
      node('button', {
        type: 'button',
        class: 'btn',
        text: t(design ? 'plan_write_design' : 'plan_write_tasks'),
        onclick: async () => {
          state.specError = ''
          const answer = await startPlan(root, spec.id, file)
          if (!answer.ok) state.specError = answer.error
          render()
        },
      }),
    )
  }

  const renderSpec = () => {
    const { root, id } = state.selected
    const spec = (project(root).specs || []).find((item) => item.id === id) || { tasks: [] }
    const tasks = spec.tasks || []
    const running = tasks.filter((task) => task.state === 'running').length
    const open = tasks.filter((task) => task.state === 'open').length
    const head = $('head')
    head.replaceChildren(
      node(
        'div',
        { class: 'title-row' },
        node('p', {
          class: 'sub',
          text: running
            ? t('spec_sub', { done: spec.done || 0, total: spec.total || tasks.length, running })
            : t('spec_done_only', { done: spec.done || 0, total: spec.total || tasks.length }),
        }),
        node('button', {
          type: 'button',
          class: 'btn solid',
          disabled: open === 0,
          text: t('start_rest'),
          onclick: () => startSpec(root, spec.id, 'run_rest', {}),
        }),
      ),
      state.specError ? node('p', { class: 'error', role: 'alert', text: state.specError }) : '',
      nextPlan(spec, root),
    )

    const tabs = node(
      'div',
      { class: 'tabs' },
      TABS.map(([name, key]) => {
        const sub =
          name === 'map' || name === 'requirements'
            ? counted(requirementsOf(spec).length, 'count_item', 'count_items')
            : name === 'tasks'
              ? `${spec.done || 0} / ${tasks.length}`
              : ''
        return node(
          'button',
          {
            type: 'button',
            class: 'tab',
            'aria-pressed': state.tab === name,
            onclick: () => {
              state.tab = name
              render()
            },
          },
          node('span', { text: t(key) }),
          sub ? node('span', { class: 'sub', text: sub }) : null,
        )
      }),
    )
    let panel
    if (state.tab === 'map') panel = mapView(spec, root)
    else if (state.tab === 'tasks') panel = taskList(spec, root)
    else if (state.tab === 'design' || state.tab === 'requirements') panel = passages(spec, root, state.tab)
    else panel = content(spec[state.tab])
    const commenting = state.tab === 'requirements' || state.tab === 'design'
    $('body').replaceChildren(tabs, (commenting && specCommentBar(spec, root)) || '', panel)

    const current =
      tasks.find((task) => task.n === state.task) ||
      tasks.find((task) => task.state === 'running') ||
      tasks.find((task) => task.state === 'open') ||
      tasks[0]
    const requirement = current && ((spec.map && spec.map.requirements) || []).find((item) => item.n === current.requirement)
    $('approvals').replaceChildren()
    $('box').hidden = true
    $('composer').hidden = true
    $('send-error').textContent = ''
    const detail = $('detail')
    detail.hidden = !requirement || state.tab !== 'tasks'
    detail.replaceChildren(
      ...(requirement
        ? [
            node('h3', { text: t('requirement_n', { n: requirement.n }) }),
            requirement.title ? node('p', {}, node('strong', { text: requirement.title })) : '',
            node('p', { text: requirement.text || '' }),
          ]
        : []),
    )
  }

  const requirementsOf = (spec) => (spec.map && spec.map.requirements) || []
  const STATE_MARKS = { proved: '\u2713', done: '\u2713', working: '\u25cf', open: '\u25cb', changed: '\u21bb', fails: '\u2715' }
  const REQUIREMENT_WORDS = {
    proved: 'req_proved',
    done: 'state_done',
    working: 'state_running',
    open: 'req_open',
    changed: 'req_changed',
    fails: 'req_fails',
  }
  const TASK_WORDS = { done: 'state_done', running: 'state_running', open: 'req_open', changed: 'req_changed' }

  // One row per requirement: its state in words and a mark, its sentence (a click changes it),
  // and, when opened, what stands behind it.
  const requirementRow = (root, spec, item) => {
    const tasks = (spec.tasks || []).filter((task) => (item.tasks || []).includes(task.n))
    const files = item.files || []
    const check = item.check
    const key = `${spec.id}|${item.n}`
    const open = state.openRequirements.has(key)
    const editing = state.editing === key
    const toggle = node('button', {
      type: 'button',
      class: 'btn link req-toggle',
      'aria-expanded': String(open),
      text: t(open ? 'req_hide' : 'req_details'),
      onclick: () => {
        if (open) state.openRequirements.delete(key)
        else state.openRequirements.add(key)
        render()
      },
    })
    const sentence = node('button', {
      type: 'button',
      class: 'req-text',
      title: t('req_change'),
      text: `${item.n}. ${item.text}`,
      onclick: () => {
        state.editing = key
        state.editError = ''
        render()
      },
    })
    return node(
      'li',
      { class: `req ${item.state}` },
      node(
        'div',
        { class: 'req-row' },
        node('span', { class: 'req-mark', 'aria-hidden': 'true', text: STATE_MARKS[item.state] || '' }),
        node('span', { class: 'req-state', text: t(REQUIREMENT_WORDS[item.state] || 'req_open') }),
        editing ? node('span', { class: 'req-text-slot' }) : sentence,
        toggle,
      ),
      editing ? sentenceForm(root, spec, item, key) : null,
      node(
        'div',
        { class: 'req-body', hidden: !open },
        item.why ? node('p', { class: 'muted', text: item.why }) : null,
        (item.criteria || []).length
          ? node('ul', { class: 'req-criteria' }, item.criteria.map((criterion) => criterionRow(root, spec, criterion)))
          : null,
        tasks.length
          ? node(
              'ul',
              { class: 'req-tasks' },
              tasks.map((task) =>
                node(
                  'li',
                  {},
                  node('strong', { text: `${t('task_n', { n: task.n })}: ${task.text}` }),
                  node('span', { class: 'sub', text: t(TASK_WORDS[task.state] || 'req_open') }),
                ),
              ),
            )
          : node('p', { class: 'muted', text: t('req_no_tasks') }),
        files.length
          ? node(
              'ul',
              { class: 'req-files' },
              files.map((file) =>
                node(
                  'li',
                  {},
                  node('button', {
                    type: 'button',
                    class: 'btn link',
                    text: file.path,
                    onclick: () => showSpecFile(root, file.path),
                  }),
                  node('span', { class: 'add', text: `+${file.added || 0}` }),
                  node('span', { class: 'del', text: `\u2212${file.removed || 0}` }),
                ),
              ),
            )
          : null,
        item.tests && item.tests.length
          ? node('ul', { class: 'req-tests' }, item.tests.map((name) => node('li', {}, node('code', { text: name }))))
          : node('p', { class: 'muted', text: t('req_no_tests') }),
        check
          ? node('p', {
              class: `req-check ${check.result}`,
              text: t(check.result === 'holds' ? 'req_check_holds' : 'req_check_fails', { input: check.input || '' }),
            })
          : null,
      ),
    )
  }

  // One acceptance criterion in the details: its number stays, its words change on their own line.
  const criterionRow = (root, spec, criterion) => {
    const key = `${spec.id}|${criterion.n}`
    if (state.editing === key) {
      return node('li', { class: 'criterion' }, node('span', { class: 'criterion-n', text: criterion.n }), sentenceForm(root, spec, criterion, key, true))
    }
    return node(
      'li',
      { class: 'criterion' },
      node('span', { class: 'criterion-n', text: criterion.n }),
      node('span', { class: 'criterion-text', text: criterion.text }),
      node('button', {
        type: 'button',
        class: 'btn link',
        text: t('criterion_change'),
        'aria-label': t('criterion_change_label', { n: criterion.n }),
        onclick: () => {
          state.editing = key
          state.editError = ''
          render()
        },
      }),
    )
  }

  // The sentence as a form: saved to the requirements file; nothing else starts.
  const sentenceForm = (root, spec, item, key, criterion = false) => {
    const box = node('textarea', {
      rows: '2',
      id: 'sentence-box',
      'aria-label': t('req_change_label', { n: item.n }),
      text: item.text,
      onkeydown: (event) => {
        if (event.key === 'Escape') cancel()
      },
    })
    const cancel = () => {
      state.editing = ''
      state.editError = ''
      state.editSuggestion = ''
      render()
    }
    const save = async () => {
      const text = box.value.trim()
      const answer = criterion
        ? await call('spec_edit_criterion', { root, spec: spec.id, key: String(item.n), text })
        : await call('spec_edit', { root, spec: spec.id, n: String(item.n), text })
      if (!answer.ok) {
        state.editError = answer.error
        return render()
      }
      state.editing = ''
      state.editError = ''
      state.editSuggestion = ''
      await refresh(root)
      render()
    }
    queueMicrotask(() => box.focus())
    return node(
      'form',
      {
        class: 'sentence-form',
        'aria-label': t('req_change_label', { n: item.n }),
        onsubmit: (event) => {
          event.preventDefault()
          save()
        },
      },
      box,
      state.editSuggestion ? node('p', { class: 'muted gap-suggestion', text: t('gap_suggestion', { text: state.editSuggestion }) }) : null,
      state.editError ? node('p', { class: 'error', role: 'alert', text: state.editError }) : null,
      node(
        'div',
        { class: 'buttons' },
        node('button', { type: 'submit', class: 'btn primary', text: t('req_save') }),
        node('button', { type: 'button', class: 'btn', text: t('req_cancel'), onclick: cancel }),
      ),
    )
  }

  // The bar of the requirements whose tasks were finished with the old text. Nothing starts by itself.
  const changedBar = (spec, root) => {
    const count = new Set(Object.values(spec.edited || {}).flat()).size
    if (!count) return null
    return node(
      'div',
      { class: 'changed-bar', role: 'status' },
      node('p', { text: counted(count, 'changed_one', 'changed_many') }),
      node('button', {
        type: 'button',
        class: 'btn primary',
        text: counted(count, 'redo_one', 'redo_many'),
        onclick: () => startSpec(root, spec.id, 'spec_update', {}),
      }),
    )
  }

  const GAP_WORDS = { contradiction: 'gap_contradiction', unclear: 'gap_unclear', missing: 'gap_missing' }

  // The gaps the check found before any work: a sentence to take, or to leave. Nothing changes until taken.
  const gapsView = (spec, root) => {
    // The core keeps the gaps left and the gaps of older words out; taking one changes the text.
    const gaps = (spec.map && spec.map.gaps) || []
    if (!gaps.length) return null
    // A missing case becomes the next criterion of its requirement, or a new requirement. Nothing
    // else changes. An unclear or contradicting sentence is not written: it opens for editing,
    // with the suggestion beside it.
    const takeGap = async (gap) => {
      state.gapError = ''
      if (gap.kind !== 'missing') {
        const key = `${spec.id}|${gap.requirement}`
        state.editing = key
        state.editError = ''
        state.editSuggestion = gap.text
        state.openRequirements.add(key)
        return render()
      }
      const answer = gap.requirement
        ? await call('spec_add_criterion', { root, spec: spec.id, n: String(gap.requirement), text: gap.text, key: gap.key })
        : await call('spec_add', { root, spec: spec.id, text: gap.text })
      if (!answer.ok) state.gapError = answer.error
      await refresh(root)
      render()
    }
    const leaveGap = async (gap) => {
      state.gapError = ''
      const answer = await call('spec_leave_gap', { root, spec: spec.id, key: gap.key })
      if (!answer.ok) state.gapError = answer.error
      await refresh(root)
      render()
    }
    return node(
      'section',
      { class: 'gaps', 'aria-label': t('gaps_title') },
      node('h3', { text: t('gaps_title') }),
      node('p', { class: 'muted', text: t('gaps_sub') }),
      state.gapError ? node('p', { class: 'error', role: 'alert', text: state.gapError }) : null,
      node(
        'ul',
        { class: 'gap-list' },
        gaps.map((gap) =>
          node(
            'li',
            { class: 'gap' },
            node(
              'p',
              {},
              node('span', { class: 'gap-kind', text: t(GAP_WORDS[gap.kind] || 'gap_unclear') }),
              node('span', { class: 'gap-where', text: gap.requirement ? t('gap_for', { n: gap.requirement }) : t('gap_new') }),
              node('span', { class: 'gap-text', text: gap.text }),
            ),
            node(
              'div',
              { class: 'buttons' },
              gap.kind === 'missing' || gap.requirement
                ? node('button', {
                    type: 'button',
                    class: 'btn',
                    text: t(gap.kind === 'missing' ? 'gap_take' : 'gap_open'),
                    onclick: () => takeGap(gap),
                  })
                : null,
              node('button', {
                type: 'button',
                class: 'btn link',
                text: t('gap_leave'),
                onclick: () => {
                  leaveGap(gap)
                },
              }),
            ),
          ),
        ),
      ),
    )
  }

  const undoBar = (spec, root) => {
    if (!spec.undo) return null
    return node(
      'p',
      { class: 'undo-bar' },
      node('button', {
        type: 'button',
        class: 'btn link',
        text: t('undo_spec'),
        onclick: async () => {
          state.gapError = ''
          const answer = await call('spec_undo', { root, spec: spec.id })
          if (!answer.ok) state.gapError = answer.error
          await refresh(root)
          render()
        },
      }),
    )
  }

  const mapView = (spec, root) => {
    const items = requirementsOf(spec)
    return node(
      'div',
      { class: 'map' },
      gapsView(spec, root),
      undoBar(spec, root),
      changedBar(spec, root),
      items.length
        ? node('ul', { class: 'reqs' }, items.map((item) => requirementRow(root, spec, item)))
        : node('p', { class: 'empty-note', text: t('map_empty') }),
    )
  }

  // A changed file of the spec replaces the running tasks in the changes column, until Back.
  const showSpecFile = (root, path) => {
    state.specFile = path
    state.specError = ''
    openSheet('changes', $('changes-pill'))
  }

  // Tasks in waves: the tasks of the first wave run side by side ("Together"), the next wave waits for
  // them ("Then"). Tasks that no wave names come last, so none is lost.
  const taskRow = (spec, root, task) => {
    const notes = [
      task.requirement ? t('requirement_n', { n: task.requirement }) : '',
      task.needs && task.needs.length ? t('task_needs', { list: task.needs.join(', ') }) : '',
    ].filter(Boolean)
    return node(
      'li',
      { class: `task ${task.state}` },
      node('span', { class: 'mark', 'aria-hidden': 'true' }),
      node(
        'button',
        {
          type: 'button',
          class: 'task-name',
          'aria-pressed': state.task === task.n,
          onclick: () => {
            state.task = task.n
            render()
          },
        },
        node('strong', { text: `${task.n}. ${task.text}` }),
        notes.length ? node('span', { class: 'sub', text: notes.join(' · ') }) : null,
        task.state === 'running' && task.last_step ? node('span', { class: 'last-step', text: task.last_step }) : null,
      ),
      task.state === 'done' ? node('span', { class: 'task-state', text: t('state_done') }) : null,
      task.state === 'running' ? node('span', { class: 'task-state', text: t('state_running') }) : null,
      task.state === 'changed' ? node('span', { class: 'task-state', text: t('req_changed') }) : null,
      task.state === 'open'
        ? node('button', {
            type: 'button',
            class: 'btn',
            text: t('task_start'),
            onclick: () => startSpec(root, spec.id, 'run_task', { n: task.n }),
          })
        : null,
    )
  }

  // The text of a requirements or design file, passage by passage: each passage takes a comment.
  const passagesOf = (text) => {
    const found = []
    let current = null
    ;(text || '').split('\n').forEach((value, index) => {
      if (!value.trim()) {
        current = null
        return
      }
      if (!current) {
        current = { line: index + 1, lines: [] }
        found.push(current)
      }
      current.lines.push(value)
    })
    return found
  }

  const passageView = (root, spec, file, passage) => {
    const path = (spec.paths || {})[file] || ''
    const key = commentKey(path, 'new', passage.line)
    const text = node('div', { class: 'passage-text' })
    renderMarkdown(text, passage.lines.join('\n'), openLink)
    const found = ((spec.map && spec.map.comments) || []).filter(
      (item) => item.file === file && item.line === passage.line,
    )
    const rows = found.map(specNote)
    if (state.commenting === key) rows.push(commentForm(root, path, 'new', passage.line, { spec: spec.id }))
    // The button shows on hover and keyboard focus, or always when the passage has a comment; not on headings.
    const heading = /^\s*#/.test(passage.lines[0] || '')
    const offered = !heading || found.length > 0
    return node(
      'section',
      { class: 'passage' },
      text,
      state.commenting === key || !offered
        ? ''
        : node('button', {
            type: 'button',
            class: found.length ? 'btn link passage-comment has-note' : 'btn link passage-comment',
            text: t('passage_comment'),
            'aria-label': t('comment_on_line', { line: passage.line }),
            onclick: () => {
              state.commenting = key
              state.reviewError = ''
              render()
            },
          }),
      rows.map((row) => node('div', { class: 'comment-row' }, row)),
    )
  }

  const passages = (spec, root, tab) => {
    const file = tab === 'design' ? 'design.md' : 'requirements.md'
    const found = passagesOf(spec[tab])
    return node(
      'div',
      { class: 'passages' },
      found.length
        ? found.map((passage) => passageView(root, spec, file, passage))
        : node('p', { class: 'empty-note', text: t('nothing_yet') }),
    )
  }

  // The comments on a spec's passages wait here until they are sent; the answer changes the files.
  const specCommentBar = (spec, root) => {
    const drafts = ((spec.map && spec.map.comments) || []).filter((item) => item.state === 'open')
    if (!drafts.length) return null
    return node(
      'div',
      { class: 'changed-bar', role: 'status' },
      node('p', { text: counted(drafts.length, 'spec_comments_one', 'spec_comments_many') }),
      node('button', {
        type: 'button',
        class: 'btn primary',
        text: `${t('comments_send')} (${drafts.length})`,
        onclick: async () => {
          const answer = await call('spec_send_comments', { root, spec: spec.id })
          if (answer.ok) {
            state.selected = { kind: 'conversation', root, id: answer.conversation }
            await refresh(root)
          } else {
            state.specError = answer.error
          }
          render()
        },
      }),
    )
  }

  const taskList = (spec, root) => {
    const tasks = spec.tasks || []
    const byNumber = new Map(tasks.map((task) => [task.n, task]))
    const waves = ((spec.map && spec.map.waves) || []).map((wave) => wave.filter((n) => byNumber.has(n)))
    const placed = new Set(waves.flat())
    const rest = tasks.map((task) => task.n).filter((n) => !placed.has(n))
    if (rest.length) waves.push(rest)
    const groups = waves
      .filter((wave) => wave.length)
      .map((wave, index) => {
        const heading = t(index === 0 ? 'wave_together' : 'wave_then')
        return node(
          'section',
          { class: 'wave', 'aria-label': heading },
          node('h3', { text: heading }),
          node('ul', { class: 'tasks' }, wave.map((n) => taskRow(spec, root, byNumber.get(n)))),
        )
      })
    return node('div', { class: 'waves' }, groups.length ? groups : [node('p', { class: 'empty-note', text: t('tasks_none') })])
  }

  const startSpec = async (root, spec, name, extra) => {
    state.specError = ''
    const answer = await call(name, { root, spec, ...extra })
    if (!answer.ok) state.specError = answer.error
    else await refresh(root)
    render()
  }

  const runCard = (title, sub) =>
    node(
      'div',
      { class: 'run' },
      node('div', { class: 'run-head' }, node('div', {}, node('strong', { text: title }), node('span', { text: sub }))),
    )

  const renderSpecAside = (spec, root) => {
    $('aside-title').textContent = t('running_now')
    $('aside-sub').textContent = ''
    $('undo').hidden = true
    $('aside-error').textContent = ''
    const file = state.specFile && (project(root).changes || { files: [] }).files.find((item) => item.path === state.specFile)
    if (state.specFile) {
      $('aside-title').textContent = state.specFile
      $('aside-sub').textContent = ''
      $('aside-body').replaceChildren(
        node('div', { class: 'buttons' }, node('button', { type: 'button', class: 'btn', text: t('spec_file_back'), onclick: () => { state.specFile = ''; render() } })),
        ...(file ? diffFile(file, root) : [node('p', { class: 'empty-note', text: t('spec_file_gone') })]),
      )
      $('aside-note').textContent = ''
      return
    }
    const items = (spec.tasks || [])
      .filter((task) => task.state === 'running')
      .map((task) => runCard(t('task_n', { n: task.n }), task.last_step || task.text))
    $('aside-body').replaceChildren(...(items.length ? items : [node('p', { class: 'empty-note', text: t('running_none') })]))
    $('aside-note').textContent = t('spec_note')
  }

  // Lines of a change. A line number opens a comment; the parts of the last change take back.
  const COMMENT_STATES = {
    draft: 'comment_state_draft',
    open: 'comment_state_open',
    done: 'comment_state_done',
  }
  const TAKE_BACK_WHY = {
    mixed: 'take_back_mixed',
    changed: 'take_back_changed',
    binary: 'take_back_binary',
  }
  const PROOF_MARKS = { ok: '\u2713', warning: '!', not_checked: '\u2013', info: '' }

  const conversationOf = (root) => {
    const sel = state.selected
    if (!sel || sel.kind !== 'conversation' || sel.root !== root || !sel.id) return null
    return (project(root).conversations || []).find((item) => item.id === sel.id) || null
  }

  const copyText = (text) => {
    if (navigator.clipboard) navigator.clipboard.writeText(text).catch(() => {})
  }

  const reviewed = async (answer, root) => {
    state.reviewError = answer.ok ? '' : answer.error
    if (answer.ok) await refresh(root)
    render()
  }

  const commentKey = (path, side, line) => `${path}|${side}|${line}`

  const lineNumber = (path, side, line, text, around) =>
    node('button', {
      type: 'button',
      class: 'n line-button',
      text: String(line),
      'aria-label': t('comment_on_line', { line }),
      onclick: () => {
        state.commenting = commentKey(path, side, line)
        state.reviewError = ''
        state.commentAround = { text, ...around }
        render()
      },
    })

  // A comment on a spec's passage: the core keeps it as "open", "sent" or "answered".
  const SPEC_COMMENT_STATES = { open: 'comment_state_draft', sent: 'comment_state_open', answered: 'comment_state_answered' }
  const specNote = (item) =>
    node(
      'div',
      { class: `comment-note ${item.state}` },
      node('span', { class: 'comment-state', text: t(SPEC_COMMENT_STATES[item.state] || 'comment_state_draft') }),
      node('p', { text: item.body }),
    )

  const commentNote = (item) =>
    node(
      'div',
      { class: `comment-note ${item.state}` },
      node('span', { class: 'comment-state', text: t(COMMENT_STATES[item.state] || 'comment_state_draft') }),
      node('p', { text: item.body }),
      item.state === 'draft'
        ? node('button', {
            type: 'button',
            class: 'btn link',
            text: t('comment_drop'),
            onclick: async () => {
              const root = currentRoot()
              await reviewed(await call('drop_comment', { root, id: item.id }), root)
            },
          })
        : '',
    )

  const commentForm = (root, path, side, line, extra = {}) => {
    const around = state.commentAround || {}
    const box = node('textarea', { rows: '2', id: 'comment-box', 'aria-label': t('comment_label', { line }) })
    const save = async () => {
      const body = box.value.trim()
      if (!body) return
      const args = { root, path, side, line, body, ...extra }
      if (side === 'old') Object.assign(args, { text: around.text, before: around.before, after: around.after })
      const answer = await call('comment', args)
      if (answer.ok) state.commenting = ''
      await reviewed(answer, root)
    }
    const cancel = () => {
      state.commenting = ''
      render()
    }
    queueMicrotask(() => box.focus())
    box.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        cancel()
      }
    })
    return node(
      'form',
      {
        class: 'comment-form',
        onsubmit: (event) => {
          event.preventDefault()
          save()
        },
      },
      node('label', { class: 'sr', for: 'comment-box', text: t('comment_label', { line }) }),
      box,
      node(
        'div',
        { class: 'comment-actions' },
        node('button', { type: 'submit', class: 'btn primary', text: t('comment_save') }),
        node('button', { type: 'button', class: 'btn', text: t('comment_cancel'), onclick: cancel }),
      ),
    )
  }

  const lineComments = (root, path, side, line, text, around) => {
    const found = (project(root).comments || []).filter(
      (item) => item.path === path && item.side === side && item.line === line,
    )
    const rows = found.map(commentNote)
    if (state.commenting === commentKey(path, side, line)) rows.push(commentForm(root, path, side, line))
    return rows.map((row) => node('div', { class: 'comment-row' }, row))
  }

  // The lines next to a removed line, from the same change, or from its context when none is there.
  const aroundOf = (list, index, context) => {
    const near = (step) => {
      for (let i = index + step; i >= 0 && i < list.length; i += step) {
        if (list[i].kind === ' ' || list[i].kind === '+') return list[i].text
      }
      return null
    }
    const before = near(-1)
    const after = near(1)
    return {
      before: before ?? (context ? context.before : null),
      after: after ?? (context ? context.after : null),
    }
  }

  const diffLines = (given, path = '', context = null) => {
    const list = given || []
    const rows = []
    const root = currentRoot()
    list.forEach((line, index) => {
      if (line.kind === '@') {
        if (!index) return // The line numbers say where it begins.
        rows.push(node('div', { class: 'diff-line hunk' }, node('span', { class: 'n' }), node('span', { class: 'sign' }), node('span', { class: 'code', text: '\u22ef' })))
        return
      }
      const kind = line.kind === '+' || line.kind === '-' ? line.kind : ' '
      const removed = kind === '-'
      const number = removed ? line.old : line.new
      const className = kind === '+' ? 'add' : removed ? 'del' : ''
      const side = removed ? 'old' : 'new'
      const commentable = Boolean(path) && number !== null && number !== undefined
      const around = removed ? aroundOf(list, index, context) : {}
      rows.push(
        node(
          'div',
          { class: `diff-line ${className}` },
          commentable ? lineNumber(path, side, number, line.text, around) : node('span', { class: 'n', text: number ?? '' }),
          node('span', { class: 'sign', text: kind }),
          node('span', { class: 'code', text: line.text }),
        ),
      )
      if (commentable) rows.push(...lineComments(root, path, side, number, line.text, around))
    })
    return rows
  }

  const takeBackButton = (root, path, part) =>
    node('button', {
      type: 'button',
      class: part === null ? 'btn quiet' : 'btn link',
      text: t(part === null ? 'take_back_file' : 'take_back_hunk'),
      onclick: async () => {
        const args = part === null ? { root, path } : { root, path, hunk: part }
        await reviewed(await call('take_back', args), root)
      },
    })

  const countsOf = (lines) => ({
    added: lines.filter((line) => line.kind === '+').length,
    removed: lines.filter((line) => line.kind === '-').length,
  })

  // A file of the last change: its parts, each with its own Take back.
  const lastChangeFile = (root, item) => {
    const whole = item.state === 'ok'
    const counts = item.hunks.reduce(
      (sum, hunk) => ({ added: sum.added + hunk.added, removed: sum.removed + hunk.removed }),
      { added: 0, removed: 0 },
    )
    return node(
      'section',
      { class: 'change-file' },
      node(
        'div',
        { class: 'file-head' },
        node('code', { text: item.path }),
        node('span', { class: 'add', text: `+${counts.added}` }),
        node('span', { class: 'del', text: `\u2212${counts.removed}` }),
        whole ? takeBackButton(root, item.path, null) : node('span', { class: 'note', text: t(TAKE_BACK_WHY[item.state] || 'take_back_changed') }),
      ),
      item.hunks.map((hunk, index) =>
        node(
          'div',
          { class: 'hunk-block' },
          node('div', { class: 'diff' }, diffLines(hunk.lines, item.path, hunk)),
          whole ? node('div', { class: 'hunk-action' }, takeBackButton(root, item.path, index)) : '',
        ),
      ),
    )
  }

  const isOffice = (name) => /\.(docx|pptx)$/i.test(name)
  const diffFile = (file, root = '') => {
    const lines = diffLines(file.lines, file.path)
    return [
      node(
        'div',
        { class: 'file-head' },
        node('code', { text: file.path }),
        node('span', { class: 'add', text: `+${file.added || 0}` }),
        node('span', { class: 'del', text: `\u2212${file.removed || 0}` }),
        ...(isOffice(file.path) ? [node('button', {
          type: 'button', class: 'btn quiet', text: t('office_preview'),
          onclick: async () => {
            const answer = await call('office_view', { root, path: file.path })
            if (!answer.ok) banner(answer.error || t('office_preview_failed'))
          },
        })] : []),
      ),
      lines.length ? node('div', { class: 'diff' }, lines) : node('p', { class: 'empty-note', text: t('no_diff') }),
    ]
  }

  // The Page view in the changes column: a picture of a page; a click on it marks the element there.
  const pointOf = (root) =>
    state.points[root] || (state.points[root] = { address: '', page: null, mark: null, check: null, error: '' })
  // A picture of the page. A click marks the place clicked; with the keys, the arrows move a
  // crosshair (Shift for bigger steps) and Enter marks the place it stands on.
  const pictureWith = (picture, box, onmark) => {
    const img = node('img', { src: picture, alt: t('point_image_alt'), tabindex: 0 })
    const outline = node('div', { class: 'point-box' })
    const cross = node('div', { class: 'point-cross', 'aria-hidden': 'true', hidden: !onmark })
    const frame = node('div', { class: 'point-frame' }, img, outline, cross)
    const at = { x: 0, y: 0 }
    const scale = () => img.clientWidth / (img.naturalWidth || 1)
    const place = () => {
      if (!img.naturalWidth) return
      const k = scale()
      if (box) Object.assign(outline.style, { left: `${box.x * k}px`, top: `${box.y * k}px`, width: `${box.width * k}px`, height: `${box.height * k}px` })
      Object.assign(cross.style, { left: `${at.x * k}px`, top: `${at.y * k}px` })
    }
    img.addEventListener('load', () => {
      at.x = Math.round(img.naturalWidth / 2)
      at.y = Math.round(img.naturalHeight / 2)
      place()
    })
    img.addEventListener('click', (event) => {
      const k = img.naturalWidth / img.clientWidth
      at.x = Math.round(event.offsetX * k)
      at.y = Math.round(event.offsetY * k)
      place()
      if (onmark) onmark(at.x, at.y)
    })
    img.addEventListener('keydown', (event) => {
      const step = event.shiftKey ? 16 : 4
      const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }
      if (moves[event.key]) {
        event.preventDefault()
        const [dx, dy] = moves[event.key]
        at.x = Math.min(Math.max(at.x + dx, 0), img.naturalWidth)
        at.y = Math.min(Math.max(at.y + dy, 0), img.naturalHeight)
        place()
      } else if (event.key === 'Enter' && onmark) {
        event.preventDefault()
        onmark(at.x, at.y)
      }
    })
    return frame
  }
  const pointLook = async (root, address) => {
    const point = pointOf(root)
    point.address = address.trim()
    point.error = ''
    const answer = await call('point_look', { root, address: point.address })
    point.page = answer.ok ? answer.page : null
    point.mark = null
    point.check = null
    point.error = answer.ok ? '' : answer.error
    render()
  }
  const pointMark = async (root, x, y) => {
    const point = pointOf(root)
    const answer = await call('point_mark', { root, address: point.address, x, y })
    point.error = answer.ok ? '' : answer.error
    point.mark = answer.ok ? answer.point : point.mark
    point.check = null
    render()
  }
  const pointAgain = async (root) => {
    const point = pointOf(root)
    const answer = await call('point_again', { root })
    point.error = answer.ok ? '' : answer.error
    point.check = answer.ok ? answer : null
    if (answer.ok) point.serial = answer.serial
    render()
  }
  const pointForget = async (root) => {
    const point = pointOf(root)
    await call('point_clear', { root })
    point.mark = null
    point.check = null
    render()
  }
  const pointProblems = (problems = []) =>
    problems.length
      ? [
          node('h4', { text: t('point_problems') }),
          node('ul', { class: 'point-lines' }, ...problems.map((item) => node('li', { text: item }))),
        ]
      : []
  const pointPage = (root, point) => [
    node('p', { class: 'point-hint', text: `${t('point_hint')} ${t('point_keys')}` }),
    point.page.picture
      ? pictureWith(point.page.picture, null, (x, y) => pointMark(root, x, y))
      : node('p', { class: 'empty-note', text: t('point_no_picture') }),
    ...pointProblems(point.page.problems),
  ]
  const pointMarked = (root, point) => {
    const mark = point.mark
    const el = mark.element
    const name = `${el.tag}${el.id ? `#${el.id}` : ''}${el.classes.map((item) => `.${item}`).join('')}`
    const facts = [
      [t('point_element'), name],
      [t('point_text'), el.text || '-'],
      [t('point_selector'), el.selector + (el.matches > 1 ? ` (${el.matches})` : '')],
      [t('point_box'), `${el.box.x}, ${el.box.y}, ${el.box.width} x ${el.box.height}`],
    ]
    return [
      pictureWith(mark.picture, el.box, (x, y) => pointMark(root, x, y)),
      node('p', { class: 'point-announce', role: 'status', text: t('point_marked', { element: name }) }),
      node('dl', { class: 'point-facts' }, ...facts.flatMap(([key, value]) => [node('dt', { text: key }), node('dd', { text: value })])),
      mark.sources.length
        ? node('div', {}, node('h4', { text: t('point_sources') }), node('ul', { class: 'point-lines' }, ...mark.sources.map((item) => node('li', { text: item }))))
        : null,
      mark.attach ? node('p', { class: 'point-attached', text: t('point_attached') }) : null,
      node(
        'div',
        { class: 'point-actions' },
        node('button', { type: 'button', class: 'btn primary', text: t('point_again'), onclick: () => pointAgain(root) }),
        node('button', { type: 'button', class: 'btn', text: t('point_forget'), onclick: () => pointForget(root) }),
      ),
    ]
  }
  const pointCompare = (root, point) => {
    const check = point.check
    const after = check.element && check.element.box
    return [
      node(
        'div',
        { class: 'point-compare' },
        node('figure', {}, node('figcaption', { text: t('point_before') }), pictureWith(check.before, point.mark.element.box)),
        node(
          'figure',
          {},
          node('figcaption', { text: t('point_after') }),
          check.after ? pictureWith(check.after, after) : node('p', { class: 'empty-note', text: t('point_no_picture') }),
        ),
      ),
      node('div', { class: 'point-lines' }, ...check.lines.map((item) => (item.startsWith('- ') ? node('p', { class: 'point-line', text: item.slice(2) }) : node('h4', { text: item })))),
      node(
        'div',
        { class: 'point-actions' },
        node('button', { type: 'button', class: 'btn', text: t('point_back'), onclick: () => { point.check = null; render() } }),
        node('button', { type: 'button', class: 'btn', text: t('point_forget'), onclick: () => pointForget(root) }),
      ),
    ]
  }
  const pointSection = (root) => {
    const point = pointOf(root)
    const address = node('input', {
      type: 'text',
      class: 'point-address',
      value: point.address,
      placeholder: t('point_address_placeholder'),
      'aria-label': t('point_address_label'),
      oninput: (event) => { point.address = event.target.value },
      onkeydown: (event) => { if (event.key === 'Enter') pointLook(root, address.value) },
    })
    const show = node('button', { type: 'button', class: 'btn', text: t('point_open'), onclick: () => pointLook(root, address.value) })
    const server = project(root).point
    if (server && server.serial !== point.serial) {
      point.serial = server.serial
      point.check = server.check
    }
    const body = point.check ? pointCompare(root, point) : point.mark ? pointMarked(root, point) : point.page ? pointPage(root, point) : []
    return node(
      'section',
      { class: 'point', 'aria-label': t('point_title'), 'aria-live': 'polite' },
      node('h3', { text: t('point_title') }),
      node('div', { class: 'point-row' }, address, show),
      point.error ? node('p', { class: 'error', role: 'alert', text: point.error }) : null,
      ...body,
    )
  }
  const reviewPanel = (data, conversation) => {
    const root = currentRoot()
    const comments = (data.comments || []).filter((item) => !item.spec)
    const drafts = comments.filter((item) => item.state === 'draft')
    if (!comments.length) return []
    return [
      node(
        'section',
        { class: 'review', 'aria-label': t('comments_title') },
        node('h3', { text: t('comments_title') }),
        node(
          'ul',
          { class: 'comment-list' },
          comments.map((item) =>
            node(
              'li',
              {},
              node('code', { text: `${item.path}:${item.line}` }),
              node('span', { class: 'comment-state', text: t(COMMENT_STATES[item.state] || 'comment_state_draft') }),
            ),
          ),
        ),
        node('p', { class: 'muted', text: conversation || !drafts.length ? '' : t('comments_need_conversation') }),
        drafts.length
          ? node('button', {
              type: 'button',
              class: 'btn primary',
              text: `${t('comments_send')} (${drafts.length})`,
              disabled: !conversation,
              onclick: async () => {
                await reviewed(await call('send_comments', { conversation: conversation.id }), root)
              },
            })
          : '',
      ),
    ]
  }

  // One word, or the warning if there is one; a click shows all that was checked.
  // The picture of a checked page: small, and one click shows it larger (a click again makes it small).
  const proofPicture = (src) => {
    const img = node('img', { class: 'proof-picture', src, alt: t('proof_picture_alt'), tabindex: 0, role: 'button', 'aria-expanded': 'false' })
    const toggle = () => {
      img.classList.toggle('large')
      img.setAttribute('aria-expanded', String(img.classList.contains('large')))
    }
    img.addEventListener('click', toggle)
    img.addEventListener('keydown', (event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); toggle() } })
    return img
  }

  const proofCard = (proof) => {
    const warning = proof.items.find((item) => item.state === 'warning')
    return node(
      'details',
      { class: 'proof', 'aria-label': t('proof_title'), ...remembered('proof') },
      warning
        ? node('summary', { class: 'warning', 'data-mark': PROOF_MARKS.warning, text: warning.text })
        : node('summary', { text: t('proof_title') }),
      node(
        'ul',
        {},
        proof.items.map((item) =>
          node(
            'li',
            { class: item.state, 'data-mark': PROOF_MARKS[item.state] || '', text: item.text },
            item.picture_url ? proofPicture(item.picture_url) : null,
          ),
        ),
      ),
      proof.choices && proof.choices.length
        ? node(
            'section',
            { class: 'choices', 'aria-label': t('choices_title') },
            node('h3', { text: t('choices_title') }),
            node(
              'ol',
              {},
              proof.choices.map((choice) =>
                node(
                  'li',
                  {},
                  node('span', { text: choice.text }),
                  node('button', { type: 'button', class: 'btn link', text: t('choices_other'), onclick: () => sendText(choice.request) }),
                ),
              ),
            ),
          )
        : '',
      proof.command
        ? node(
            'div',
            { class: 'proof-command' },
            node('span', { text: t('proof_try') }),
            node('code', { text: proof.command }),
            node('button', { type: 'button', class: 'btn', text: t('copy'), onclick: () => copyText(proof.command) }),
          )
        : '',
    )
  }

  // The proof of a conversation that ended is asked for once, when it is shown.
  const ensureProof = (id, log) => {
    if (!id || !log || log.proof !== undefined || log.proofAsked || log.running) return
    log.proofAsked = true
    call('proof', { conversation: id }).then((answer) => {
      log.proof = answer.ok && answer.proof ? answer.proof : null
      render()
    })
  }

  const openStored = async (root, item) => {
    const answer = await call('open_conversation', { root, session: item.id, title: item.title || '' })
    if (!answer.ok) {
      state.sendError = answer.error
      render()
      return
    }
    state.selected = { kind: 'conversation', root, id: item.id }
    state.pop = ''
    await refresh(root)
    await loadEarlier(root, true)
    render()
  }

  // Search over the earlier conversations of the current project: titles, requests and answers.
  const runFind = async () => {
    if (!state.selected) return
    const root = mainOf(state.selected.root)
    const answer = await call('find_conversations', { root, search: state.find.text })
    state.find.root = root
    state.find.results = answer.ok ? answer.conversations : []
    state.find.confirm = ''
    drawFind(answer.ok ? '' : answer.error)
  }

  const openFound = async (item) => {
    if (item.open) {
      state.selected = { kind: 'conversation', root: state.find.root, id: item.id }
      state.pop = ''
      render()
      return
    }
    await openStored(state.find.root, { id: item.id, title: item.title })
  }

  // A conversation is deleted for good only after the question below it is answered yes.
  const deleteFound = async (item) => {
    const answer = await call('delete_conversation', { root: state.find.root, session: item.id })
    if (!answer.ok) {
      // A refusal is a sentence in the search, the conversation stays in the list.
      state.find.confirm = ''
      drawFind(answer.error)
      return
    }
    await runFind()
  }

  const drawFind = (error = '') => {
    const text = state.find.text.trim()
    $('find-results').hidden = !text
    $('find-results').replaceChildren(...(text ? state.find.results : []).map((item) => {
      if (state.find.confirm === item.id) {
        return node(
          'li',
          { class: 'find-row' },
          node(
            'div',
            { class: 'find-confirm' },
            node('p', { text: t('find_confirm') }),
            node('button', { type: 'button', class: 'btn', text: t('find_keep'), onclick: () => { state.find.confirm = ''; drawFind() } }),
            node('button', { type: 'button', class: 'btn primary', text: t('find_delete_yes'), onclick: () => deleteFound(item) }),
          ),
        )
      }
      return node(
        'li',
        { class: 'find-row' },
        node(
          'div',
          { class: 'find-item' },
          node(
            'button',
            { type: 'button', class: 'find-open', onclick: () => openFound(item) },
            node('span', { class: 'find-title', text: item.title || t('untitled') }),
            node('span', { class: 'find-meta', text: item.open ? `${item.updated} · ${t('find_open')}` : `${item.updated} · ${t('earlier_conversation')}` }),
            item.snippet ? node('span', { class: 'find-snippet', text: item.snippet }) : null,
          ),
          node('button', { type: 'button', class: 'link-button find-delete', text: t('find_delete'), onclick: () => { state.find.confirm = item.id; drawFind() } }),
        ),
      )
    }))
    const empty = $('find-empty')
    empty.hidden = !text || (!error && state.find.results.length > 0)
    empty.textContent = error || t('find_none')
  }

  // Where a new job runs: in this folder, or in its own copy of it (a Git worktree the app made).
  const renderWhere = (root) => {
    const box = $('where')
    box.hidden = !root
    if (!root) {
      box.replaceChildren()
      return
    }
    const data = project(root)
    const mine = whereOf(root)
    const choice = (value, label, disabled) =>
      node(
        'label',
        {},
        node('input', {
          type: 'radio',
          name: 'where',
          value,
          checked: mine === value,
          disabled,
          onchange: () => {
            state.jobWhere[root] = value
            render()
          },
        }),
        node('span', { text: label }),
      )
    box.replaceChildren(
      node('legend', { text: t('where_legend') }),
      choice('here', t('where_here'), false),
      choice('own', t('where_own'), !data.can_copy),
      node('p', { class: 'why', text: data.can_copy ? (busyIn(root) ? t('where_busy') : t('where_own_note')) : t('where_cannot', { reason: data.copy_reason || '' }) }),
    )
  }

  // The bring-together card: the copies with changes, their checks, and what goes in.
  const togetherWords = (verdict) => {
    if (verdict.state === 'in') return t('together_in')
    if (verdict.state === 'fails_together') return t('together_fails')
    if (verdict.state === 'conflict') return t('together_conflict', { files: verdict.conflicts.join(', ') })
    return t('together_cannot', { reason: verdict.reason || '' })
  }

  const togetherSummary = (result) => {
    const lines = result.overlaps.map((pair) =>
      t('together_overlap', { first: pair.copies[0], second: pair.copies[1], files: pair.files.join(', ') }),
    )
    const tests = result.tests
    if (tests && tests.status === 'passed') lines.push(t('together_tests_passed'))
    else if (tests && tests.status === 'failed') {
      lines.push(t('together_tests_failed'))
      if (result.culprits.length) lines.push(t('together_culprit', { names: result.culprits.join(', ') }))
      else if (result.included.length) lines.push(t('together_failed_before'))
    } else if (tests) lines.push(t('together_tests_none', { reason: tests.reason || '' }))
    if (result.unchecked) lines.push(t('together_unchecked', { count: result.unchecked }))
    return lines
  }

  const togglePick = (root, name, on) => {
    const card = cardOf(root)
    const visible = copiesOf(root).filter(copyHasChanges).map((entry) => entry.name)
    const current = (card.picked || visible).filter((item) => visible.includes(item))
    card.picked = on ? [...new Set([...current, name])] : current.filter((item) => item !== name)
    render()
  }

  const pickedNames = (root) => {
    const visible = copiesOf(root).filter(copyHasChanges).map((entry) => entry.name)
    return cardOf(root).picked ? cardOf(root).picked.filter((name) => visible.includes(name)) : visible
  }

  // Each call waits for its answer; the rest of the window stays usable meanwhile.
  const togetherCall = async (root, name, args, done) => {
    const card = cardOf(root)
    card.busy = true
    card.error = ''
    card.sent = ''
    render()
    const answer = await call(name, args)
    card.busy = false
    if (answer.ok) done(answer)
    else card.error = answer.error
    render()
  }

  const checkCopies = (root) =>
    togetherCall(root, 'together', { root, names: pickedNames(root) }, (answer) => {
      const card = cardOf(root)
      card.result = answer.result
      card.brought = []
      card.question = ''
    })

  const bringCopies = (root) => {
    const card = cardOf(root)
    const names = card.result ? card.result.included : []
    return togetherCall(root, 'bring_in', { root, names }, (answer) => {
      cardOf(root).result = answer.result
      cardOf(root).brought = names
      refresh(root)
    })
  }

  const fitCopy = (root, name) => {
    const copy = copiesOf(root).find((entry) => entry.name === name)
    return togetherCall(root, 'fit', { root, name }, () => {
      cardOf(root).sent = name
      if (copy) refresh(copy.root)
    })
  }

  const removeCopy = (root, name) => {
    const copy = copiesOf(root).find((entry) => entry.name === name)
    return togetherCall(root, 'remove_copies', { root, names: [name], confirmed: true }, () => {
      const card = cardOf(root)
      card.question = ''
      card.brought = card.brought.filter((item) => item !== name)
      if (copy) {
        state.projects = state.projects.filter((entry) => entry.root !== copy.root)
        delete state.data[copy.root]
        if (state.selected && state.selected.root === copy.root) state.selected = firstSelection(root)
      }
    })
  }

  const togetherCard = (root) => {
    const card = cardOf(root)
    const copies = copiesOf(root).filter(copyHasChanges)
    const result = card.result
    const verdicts = new Map(((result && result.copies) || []).map((item) => [item.name, item]))
    const picked = pickedNames(root)
    const rows = copies.map((entry) => {
      const verdict = verdicts.get(entry.name)
      const files = (project(entry.root).changes || {}).files || []
      return node(
        'li',
        {},
        node(
          'label',
          {},
          node('input', {
            type: 'checkbox',
            checked: picked.includes(entry.name),
            disabled: card.busy,
            onchange: (event) => togglePick(root, entry.name, event.currentTarget.checked),
          }),
          node('span', { class: 't', text: entry.name }),
          node('span', { class: 'note', text: counted(files.length, 'count_file', 'count_files') }),
        ),
        verdict ? node('p', { class: 'row-note', text: togetherWords(verdict) }) : '',
        verdict && verdict.state === 'conflict'
          ? node('button', {
              type: 'button',
              class: 'btn link',
              text: t('together_fit'),
              disabled: card.busy,
              onclick: () => fitCopy(root, entry.name),
            })
          : '',
        card.sent === entry.name ? node('p', { class: 'row-note', role: 'status', text: t('together_fit_sent', { name: entry.name }) }) : '',
        card.brought.includes(entry.name) ? removeArea(root, entry.name) : '',
      )
    })
    const summary = result ? togetherSummary(result) : []
    const toBring = result ? result.included.filter((name) => !card.brought.includes(name)) : []
    const canBring = toBring.length > 0 && !card.busy
    return node(
      'section',
      { class: 'together', 'aria-label': t('together_title') },
      node('h3', { text: t('together_title') }),
      node('p', { class: 'muted', text: t('together_sub') }),
      node('ul', { class: 'copy-list' }, rows),
      card.busy ? node('p', { class: 'row-note', role: 'status', text: t('together_running') }) : '',
      node(
        'div',
        { class: 'actions' },
        node('button', {
          type: 'button',
          class: 'btn',
          text: t('together_check'),
          disabled: card.busy || !picked.length,
          onclick: () => checkCopies(root),
        }),
        node('button', {
          type: 'button',
          class: 'btn primary',
          text: t('together_bring'),
          disabled: !canBring,
          onclick: () => bringCopies(root),
        }),
      ),
      result && result.included.length ? node('p', { class: 'muted', text: t('together_bring_note') }) : '',
      summary.length ? node('ul', { class: 'words' }, summary.map((line) => node('li', { text: line }))) : '',
      card.brought.length ? node('p', { class: 'row-note', role: 'status', text: t('together_brought', { count: card.brought.length }) }) : '',
      card.error ? node('p', { class: 'error', role: 'alert', text: card.error }) : '',
    )
  }

  const removeArea = (root, name) => {
    const card = cardOf(root)
    if (card.question !== name) {
      return node('button', {
        type: 'button',
        class: 'btn link',
        text: t('together_remove'),
        disabled: card.busy,
        onclick: () => {
          card.question = name
          render()
        },
      })
    }
    return node(
      'div',
      { class: 'question', role: 'group', 'aria-label': t('together_remove_question', { name }) },
      node('p', { text: t('together_remove_question', { name }) }),
      node(
        'div',
        { class: 'actions' },
        node('button', { type: 'button', class: 'btn primary', text: t('together_remove_yes'), onclick: () => removeCopy(root, name) }),
        node('button', {
          type: 'button',
          class: 'btn',
          text: t('together_remove_no'),
          onclick: () => {
            card.question = ''
            render()
          },
        }),
      ),
    )
  }

  const shownTogether = (root) => {
    if (entryOf(root).copy_of) return false
    const card = cardOf(root)
    return copiesOf(root).some(copyHasChanges) || Boolean(card.result || card.brought.length)
  }

  // The top bar: the conversation, and its project with a small arrow that opens the list.
  const renderTitle = () => {
    if (!state.projects.length) {
      $('title').textContent = ''
      $('title-project').textContent = ''
      return
    }
    const sel = state.selected
    let title = t('new_job')
    if (sel && sel.kind === 'spec') {
      const spec = (project(sel.root).specs || []).find((item) => item.id === sel.id)
      title = (spec && spec.title) || t('specs')
    } else if (sel && sel.id) {
      const conversation = (project(sel.root).conversations || []).find((item) => item.id === sel.id)
      title = (conversation && conversation.title) || t('untitled')
    }
    const root = currentRoot()
    const names = [entryOf(mainOf(root)).name || '']
    if (entryOf(root).copy_of) names.push(t('own_copy'))
    $('title').textContent = title
    $('title-button').title = title // A long name is cut with "…"; the whole name shows on hover.
    $('title-project').textContent = names.filter(Boolean).join(' · ')
  }

  // The pill: only when files changed, with their count and the lines added and taken away.
  const renderPill = () => {
    const data = project(currentRoot())
    const changes = data.changes || {}
    const files = changes.files || []
    const pill = $('changes-pill')
    pill.hidden = !files.length
    pill.replaceChildren(
      node('span', { text: counted(files.length, 'count_file', 'count_files') }),
      node('span', { class: 'add', text: `+${changes.added || 0}` }),
      node('span', { class: 'del', text: `\u2212${changes.removed || 0}` }),
    )
    pill.setAttribute('aria-expanded', String(state.sheet === 'changes'))
    if (state.sheet === 'sessions' && docked()) $('aside-body').replaceChildren(overview())
    const strip = $('strip-changes')
    strip.hidden = !files.length || !docked() || (!sideOff('right') && state.sheet === 'sessions')
    strip.setAttribute('aria-expanded', String(state.sheet === 'changes'))
    strip.replaceChildren(
      node('span', { text: counted(files.length, 'count_file', 'count_files') }),
      node('span', { class: 'add', text: `+${changes.added || 0}` }),
      node('span', { class: 'del', text: `\u2212${changes.removed || 0}` }),
      node('span', { class: 'strip-go', text: t('changes') }),
    )
    const item = $('chat-changes')
    item.hidden = !files.length
    item.replaceChildren(
      node('span', { text: t('changes') }),
      node('span', { class: 'count', text: counted(files.length, 'count_file', 'count_files') }),
      node('span', { class: 'add', text: `+${changes.added || 0}` }),
      node('span', { class: 'del', text: `\u2212${changes.removed || 0}` }),
    )
  }

  // The look: "System" follows the computer while the window is open; the choice is kept as the user's setting.
  const renderLook = () => {
    for (const button of $('more-pop').querySelectorAll('[data-look]')) {
      button.setAttribute('aria-pressed', String(button.dataset.look === state.appearance))
    }
  }
  // A theme is the palette the console uses too; "Standard" is the plain look with no accent change.
  const renderTheme = () => {
    for (const button of document.querySelectorAll('[data-theme]')) {
      button.setAttribute('aria-pressed', String(button.dataset.theme === state.theme))
    }
  }
  const setTheme = async (theme) => {
    const before = state.theme
    state.theme = theme
    document.documentElement.dataset.theme = theme
    renderTheme()
    const answer = await call('set_theme', { theme })
    if (answer.ok) return
    state.theme = before
    document.documentElement.dataset.theme = before
    renderTheme()
  }
  const setLook = async (look) => {
    const before = state.appearance
    state.appearance = look
    document.documentElement.dataset.appearance = look
    renderLook()
    const answer = await call('set_appearance', { appearance: look })
    if (answer.ok) return
    state.appearance = before
    document.documentElement.dataset.appearance = before
    renderLook()
    sendError(answer.error)
  }

  // The "…" menu: what the bar does not show. Queue and cost are the sums of every project.
  const renderMore = () => {
    const sel = state.selected
    const composing = Boolean(sel && sel.kind === 'conversation')
    const queue = state.projects.reduce((sum, entry) => sum + (project(entry.root).queue || []).length, 0)
    const cost = state.projects.reduce((sum, entry) => sum + (Number(project(entry.root).cost_today) || 0), 0)
    $('queue-line').textContent = queue ? counted(queue, 'queue_one', 'queue_many') : ''
    $('queue-line').hidden = !queue
    $('cost-line').textContent = state.projects.length ? t('spent_today', { amount: money(cost) }) : ''
    $('page-item').hidden = !sel
    $('overview-item').hidden = !(sel && sel.kind === 'conversation')
    $('watch-item').hidden = !(sel && sel.kind === 'conversation')
    $('map-item').hidden = !state.projects.length
    $('cloud-item').hidden = !(state.cloud[currentRoot()] && state.cloud[currentRoot()].status && state.cloud[currentRoot()].status.connected)
    renderLook()
  }

  // The row under the text: "+" (file, picture, @, /), the mode, the model and send. The microphone
  // will go between the model and send, and is shown only where voice input works.
  const ALL_FILES = 'image/png,image/jpeg,image/gif,image/webp,application/pdf,.docx,.xlsx,.pptx'
  const shortModel = (name) => String(name || '').split('/').pop()
  const modelFor = () => {
    const id = modelKey()
    const chosen = id ? (state.models[id] || {}).current || '' : state.draftModel
    const info = state.modelInfo[`${id}|${chosen}`] || {}
    return { chosen, answering: id ? state.answering[id] || '' : '', info }
  }
  // Asked once per conversation and model: the default model and whether the one that answers sees pictures.
  const ensureModelInfo = async () => {
    const id = modelKey()
    const { chosen } = modelFor()
    const key = `${id}|${chosen}`
    if (key in state.modelInfo) return
    state.modelInfo[key] = {}
    const args = { model: chosen }
    if (id) args.conversation = id
    const answer = await call('models', args)
    if (answer.ok) state.modelInfo[key] = { default: answer.default || '', vision: Boolean(answer.vision) }
    else delete state.modelInfo[key]
    render()
  }
  const renderRow = () => {
    const mode = modeNow()
    const { chosen, answering, info } = modelFor()
    const known = shortModel(answering || chosen || info.default)
    const name = known || t('model_auto')
    const words = MODE_WORDS[mode]()
    $('mode-button').replaceChildren(
      node('span', { class: 'wide', text: words.name }),
      node('span', { class: 'narrow', text: words.short }),
    )
    $('mode-button').setAttribute('aria-label', `${t('mode_label')}: ${MODE_WORDS[mode]().name}`)
    // A wide window shows the three modes side by side, one press each, with the one in use filled.
    $('mode-seg').replaceChildren(...['plan', 'ask', 'auto'].map((value) => node('button', {
      type: 'button', role: 'radio', class: 'seg', 'aria-checked': String(value === mode), 'data-mode': value,
      title: MODE_WORDS[value]().line, onclick: () => value !== modeNow() && setMode(value),
    }, { plan: t('mode_seg_plan'), ask: t('mode_seg_ask'), auto: t('mode_seg_auto') }[value])))
    const model = $('model-button')
    model.replaceChildren(
      node('span', { class: 'name', text: name }),
      // Unnamed, the name already says automatic: the word is not said twice.
      chosen || !known ? '' : node('span', { class: 'auto', text: t('automatic') }),
    )
    model.setAttribute('aria-label', t('model_label', { model: name }))
    ensureModelInfo()
    renderRowPop(mode, Boolean(info.vision))
  }
  const rowItem = (name, line, action) => node(
    'button',
    {
      type: 'button',
      class: 'row-item',
      role: state.rowPop === 'mode' ? 'menuitemradio' : 'menuitem',
      'aria-disabled': String(!action),
      onclick: () => {
        if (!action) return
        state.rowPop = ''
        action()
        render()
      },
    },
    node('span', { class: 'name', text: name }),
    line ? node('span', { class: 'line', text: line }) : '',
  )
  const insertAtCaret = (text) => {
    const box = $('ask')
    const start = box.selectionStart
    box.value = box.value.slice(0, start) + text + box.value.slice(box.selectionEnd)
    box.setSelectionRange(start + text.length, start + text.length)
    box.focus()
    fitBox(box)
    updateSend()
  }
  const attachAs = (accept) => {
    $('attach-file').accept = accept
    $('attach-file').click()
  }
  const renderRowPop = (mode, vision) => {
    const pop = $('row-pop')
    const which = state.rowPop
    pop.hidden = !which
    $('plus-button').setAttribute('aria-expanded', String(which === 'plus'))
    $('mode-button').setAttribute('aria-expanded', String(which === 'mode'))
    if (!which) return pop.replaceChildren()
    if (which === 'mode') {
      return pop.replaceChildren(...MODES.map((value) => {
        const words = MODE_WORDS[value]()
        return rowItem(words.name, words.line, () => setMode(value))
      }))
    }
    pop.replaceChildren(
      rowItem(t('add_file'), '', () => attachAs(ALL_FILES)),
      rowItem(t('add_picture'), vision ? '' : t('picture_no'), vision ? () => attachAs('image/*') : null),
      rowItem(t('name_file'), '', () => insertAtCaret('@')),
      rowItem(t('command_item'), '', () => insertAtCaret('/')),
    )
  }
  const closeRowPop = (back = true) => {
    const was = state.rowPop
    state.rowPop = ''
    if (back && was) $(was === 'plus' ? 'plus-button' : 'mode-button').focus()
    render()
  }
  const toggleRowPop = (name, event) => {
    state.rowPop = state.rowPop === name ? '' : name
    state.pop = ''
    render()
    // Opened from the keyboard, the first item takes the focus; a pointer does not move it.
    if (state.rowPop && event && event.detail === 0) $('row-pop').querySelector('button').focus()
  }

  // The list, the menu and the sheets sit over the page. One of them is open at a time; Esc closes
  // it, a click outside closes a popover, and the keyboard goes back to what opened it.
  const POP_BACK = { list: 'title-button', more: 'more-button', chat: 'chat-button' }
  const closePop = (back = true) => {
    const was = state.pop
    state.pop = ''
    render()
    if (back && was) $(POP_BACK[was]).focus()
  }
  const togglePop = (name) => {
    if (name === 'list' && docked()) {
      if (sideOff('left')) setSide('left', true)
      state.pop = ''
      render()
      return $('find').focus()
    }
    if (state.pop === name) return closePop()
    if (!docked()) state.sheet = ''
    state.pop = name
    if (name === 'more') refreshCloud(currentRoot())
    render()
    const first = name === 'list' ? $('find') : $(name === 'chat' ? 'chat-pop' : 'more-pop').querySelector('button:not([hidden]), select:not([hidden])')
    if (first) first.focus()
  }
  const openSheet = (kind, back) => {
    if (docked() && sideOff('right')) setSide('right', true)
    state.pop = ''
    state.sheet = kind
    state.back = back
    render()
    $('aside').focus()
  }
  const closeSheet = (back = true) => {
    const target = state.back
    state.sheet = ''
    render()
    if (back && target && target.isConnected) target.focus()
  }
  // Tab stays inside an open sheet: from its last control it goes to the first, and back.
  const keepFocusInSheet = (event) => {
    const items = [...$('aside').querySelectorAll('button:not([hidden]), input:not([hidden]), select, textarea')]
    if (!items.length) return
    const first = items[0]
    const last = items[items.length - 1]
    const active = document.activeElement
    if (event.shiftKey && (active === first || active === $('aside'))) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && active === last) {
      event.preventDefault()
      first.focus()
    }
  }

  // The changes of the project, as the sheet opened from the pill shows them.
  const renderChanges = () => {
    const root = currentRoot()
    const data = project(root)
    const files = (data.changes && data.changes.files) || []
    const added = (data.changes && data.changes.added) || 0
    const last = (data.last_change && data.last_change.files) || []
    const elsewhere = files.filter((file) => !last.some((item) => item.path === file.path))
    $('aside-title').textContent = t('changes')
    $('aside-sub').textContent = files.length
      ? t('changes_sub', {
          files: counted(files.length, 'count_file', 'count_files'),
          added: counted(added, 'count_line', 'count_lines'),
        })
      : ''
    $('undo').hidden = !files.length && !last.length
    $('aside-error').textContent = state.undoError || state.reviewError
    const sections = [
      ...last.map((item) => lastChangeFile(root, item)),
      ...elsewhere.flatMap(diffFile),
    ]
    // The files come first; copies brought together are one line at the end that opens on a click.
    const togetherKey = `together-${root}`
    const togetherOpen = isOpen(togetherKey, false)
    const together = shownTogether(root)
      ? [node(
          'div',
          { class: 'together-line' },
          node('button', {
            type: 'button',
            class: 'link-button',
            'aria-expanded': String(togetherOpen),
            'data-key': togetherKey,
            text: t('together_title'),
            onclick: () => toggle(togetherKey, false),
          }),
          togetherOpen ? togetherCard(root) : '',
        )]
      : []
    $('aside-body').replaceChildren(
      ...(sections.length ? sections : [node('p', { class: 'empty-note', text: t('changes_none') })]),
      ...reviewPanel(data, conversationOf(root)),
      ...together,
    )
    $('aside-note').textContent = data.ok === false ? data.error : ''
  }

  // The plugins' pages, panels and commands: drawn from the page's own call; a page opens in its
  // window, a command's prompt goes into the box and is never sent.
  const fillAsk = (text) => {
    $('ask').value = text
    fitBox($('ask'))
    $('ask').focus()
  }
  const pluginsSection = () => {
    const box = node('section', { class: 'plugins' }, node('p', { class: 'info', text: t('plugins_loading') }))
    call('plugin_views').then((answer) => {
      const items = answer.ok ? answer.items : []
      box.replaceChildren(...(items.length ? items.map(pluginItem) : [node('p', { class: 'info', text: t('plugins_none') })]))
    })
    return box
  }
  const pluginItem = (item) => {
    if (item.kind === 'problem') return node('p', { class: 'info', text: item.title })
    if (item.kind === 'panel') {
      return node(
        'section',
        { class: 'plugin-panel' },
        node('h3', { text: item.title }),
        node('dl', {}, ...item.rows.flatMap((row) => [node('dt', { text: row.label }), node('dd', { text: row.text })])),
      )
    }
    if (item.kind === 'page') {
      const note = node('p', { class: 'info' })
      return node(
        'div',
        { class: 'plugin-item' },
        node('span', { text: item.title }),
        ' ',
        node('button', {
          type: 'button',
          class: 'btn',
          text: t('plugins_open_page'),
          onclick: async () => {
            const answer = await call('open_plugin_page', { ref: item.ref })
            note.textContent = answer.ok ? '' : answer.error
          },
        }),
        note,
      )
    }
    const words = node('input', { type: 'text', 'aria-label': item.title, placeholder: item.title })
    const note = node('p', { class: 'info' })
    return node(
      'div',
      { class: 'plugin-item' },
      node('span', { text: item.title }),
      ' ',
      words,
      ' ',
      node('button', {
        type: 'button',
        class: 'btn',
        text: t('plugins_put'),
        onclick: async () => {
          const answer = await call('plugin_command', { ref: item.ref, text: words.value })
          if (!answer.ok) note.textContent = answer.error
          else {
            closeSheet()
            fillAsk(answer.prompt)
          }
        },
      }),
      note,
    )
  }
  // The browser watch: the steps of the conversation's browser, forward and back, at 1x, 2x or 4x,
  // with the pointer of Anka drawn over the picture from the event's coordinates. A paused browser
  // holds its next step; taking over is not there yet, so the page is never opened here.
  const WATCH_SPEEDS = [1, 2, 4]
  const WATCH_STEP_MS = 1400
  const WATCH_POLL_MS = 1500
  const PRESS_KINDS = ['click', 'double_click', 'right_click', 'press', 'drag']
  const watchStop = () => {
    if (state.watch && state.watch.timer) clearInterval(state.watch.timer)
    if (state.watch) state.watch.timer = 0
  }
  const watchReset = (id) => {
    if (state.watch && state.watch.id === id) return state.watch
    watchStop()
    state.watch = { id, steps: [], index: -1, speed: 1, playing: false, paused: false, timer: 0, pictures: {}, after: 0 }
    return state.watch
  }
  const watchLoad = async (watch) => {
    const answer = await call('browse_steps', { session: watch.id, after: watch.after })
    if (!answer.ok) return false
    // Only the steps after the last one kept: two loads at once must not show a step twice.
    const fresh = (Array.isArray(answer.steps) ? answer.steps : []).filter((step) => step.n > watch.after)
    watch.paused = Boolean(answer.paused)
    watch.taken = Boolean(answer.taken)
    if (fresh.length) {
      const before = watch.steps.length
      watch.steps = [...watch.steps, ...fresh].slice(-200)
      watch.after = fresh[fresh.length - 1].n
      // A newer step is followed only when the viewer was on the newest one.
      if (watch.index < 0 || watch.index >= before - 1) watch.index = watch.steps.length - 1
    }
    return true
  }
  const watchPicture = async (watch, step) => {
    if (!step || !step.picture) return ''
    if (watch.pictures[step.n] !== undefined) return watch.pictures[step.n]
    const answer = await call('browse_picture', { session: watch.id, n: step.n })
    const data = answer.ok && answer.data ? `data:image/png;base64,${answer.data}` : ''
    watch.pictures[step.n] = data
    return data
  }
  // The pointer sits in percent of the picture, so it is right at any scale or phone width.
  // The event's x and y are the centre of the element in the page's pixels; width and height are the
  // element's own size. The page's size comes with the step; without it no pointer is drawn.
  const watchPointer = (event, view) => {
    if (!event || !view || !view.width || !view.height) return null
    const place = (value, size) => `${Math.min(100, Math.max(0, (value / size) * 100))}%`
    const pressing = PRESS_KINDS.includes(String(event.kind || ''))
    const layer = node('div', { class: 'watch-layer', 'aria-hidden': 'true' })
    if (pressing && event.width && event.height) {
      const frame = node('div', { class: 'watch-frame' })
      frame.style.left = place(event.x - event.width / 2, view.width)
      frame.style.top = place(event.y - event.height / 2, view.height)
      frame.style.width = place(event.width, view.width)
      frame.style.height = place(event.height, view.height)
      layer.append(frame)
    }
    // A carry: a dashed line from where it began to where it was let go, drawn in the picture's own size.
    if (String(event.kind || '') === 'drag' && typeof event.from_x === 'number') {
      // The page's own SVG namespace (the icons carry it); numbers only, the line in the picture's size.
      const svgNs = document.querySelector('svg').namespaceURI
      const svg = document.createElementNS(svgNs, 'svg')
      svg.setAttribute('class', 'watch-line')
      svg.setAttribute('viewBox', `0 0 ${Number(view.width)} ${Number(view.height)}`)
      svg.setAttribute('preserveAspectRatio', 'none')
      svg.setAttribute('aria-hidden', 'true')
      const line = document.createElementNS(svgNs, 'line')
      line.setAttribute('x1', String(Number(event.from_x) || 0))
      line.setAttribute('y1', String(Number(event.from_y) || 0))
      line.setAttribute('x2', String(Number(event.x) || 0))
      line.setAttribute('y2', String(Number(event.y) || 0))
      svg.append(line)
      layer.append(svg)
    }
    const mark = node('div', { class: 'watch-pointer', 'aria-hidden': 'true' },
      node('span', { class: 'watch-sign', text: 'Anka' }),
      pressing ? node('span', { class: 'watch-ring' }) : null)
    mark.style.left = place(event.x, view.width)
    mark.style.top = place(event.y, view.height)
    // Near the right or bottom edge the sign turns back, so that the picture's edge does not cut it.
    if (event.x > view.width * 0.7) mark.classList.add('watch-flip-x')
    if (event.y > view.height * 0.8) mark.classList.add('watch-flip-y')
    layer.append(mark)
    return layer
  }
  const watchNote = (step) => {
    const when = step.time ? new Date(step.time * 1000).toLocaleTimeString() : ''
    return [String(step.action || ''), step.address || '', when].filter(Boolean).join(' · ')
  }
  const watchSpeedBox = (watch, box) => {
    const select = node('select', { 'aria-label': t('watch_speed'),
      onchange: (event) => { watch.speed = Number(event.target.value) || 1; watchReplay(watch, box) } })
    for (const speed of WATCH_SPEEDS) {
      const option = node('option', { value: String(speed), text: `${speed}x` })
      if (speed === watch.speed) option.selected = true
      select.append(option)
    }
    return node('label', { class: 'watch-speed' }, node('span', { text: t('watch_speed') }), select)
  }
  const watchDraw = async (watch, box) => {
    const step = watch.steps[watch.index]
    const picture = await watchPicture(watch, step)
    const stage = node('div', { class: 'watch-stage' })
    if (picture) {
      const img = node('img', { class: 'watch-picture', src: picture, alt: t('watch_picture_alt') })
      // The page's own shape, known before the picture is read: the box keeps it at any width.
      if (step && step.view && step.view.width && step.view.height) img.style.aspectRatio = `${step.view.width} / ${step.view.height}`
      stage.append(img)
    }
    else stage.append(node('p', { class: 'info', text: t('watch_no_picture') }))
    const pointer = picture && step ? watchPointer(step.event, step.view) : null
    if (pointer) stage.append(pointer)
    const event = step && step.event
    const typed = event && event.kind === 'type' && event.text ? event.text : ''
    const caption = step
      ? node('p', { class: 'watch-caption', text: `${watchNote(step)} · ${step.note || ''}` })
      : node('p', { class: 'info', text: t('watch_none') })
    const typedLine = typed ? node('p', { class: 'watch-typed', text: picture ? typed : '••••' }) : null
    const controls = node('div', { class: 'watch-controls' },
      node('button', { type: 'button', class: 'menu-item', text: t('watch_back'), disabled: watch.index <= 0,
        onclick: () => watchMove(watch, box, -1) }),
      node('span', { class: 'info', text: t('watch_step_of', { n: step ? step.n : 0, count: watch.steps.length }) }),
      node('button', { type: 'button', class: 'menu-item', text: t('watch_forward'),
        disabled: watch.index >= watch.steps.length - 1, onclick: () => watchMove(watch, box, 1) }),
      node('button', { type: 'button', class: 'menu-item', text: watch.playing ? t('watch_stop_play') : t('watch_play'),
        onclick: () => watchTogglePlay(watch, box) }),
      watchSpeedBox(watch, box),
      node('button', { type: 'button', class: 'menu-item', text: watch.paused ? t('watch_go') : t('watch_pause'),
        onclick: () => watchPause(watch, box) }),
      watch.paused
        ? node('button', { type: 'button', class: 'menu-item', text: watch.taken ? t('watch_give_back') : t('watch_take_over'),
            onclick: () => watchTakeover(watch, box) })
        : null)
    box.replaceChildren(stage, caption, ...(typedLine ? [typedLine] : []), controls,
      node('p', { class: 'info', text: watch.paused ? t('watch_paused') : '' }),
      node('p', { class: 'info', text: watch.paused ? t('watch_takeover_note') : '' }))
  }
  const watchMove = (watch, box, delta) => {
    watch.index = Math.min(watch.steps.length - 1, Math.max(0, watch.index + delta))
    watchDraw(watch, box)
  }
  // Replay walks forward on its own, at the chosen speed, and stops at the newest step.
  const watchReplay = (watch, box) => {
    watchStop()
    if (!watch.playing) return watchDraw(watch, box)
    watch.timer = setInterval(() => {
      if (watch.index >= watch.steps.length - 1) { watch.playing = false; watchStop(); watchDraw(watch, box); return }
      watchMove(watch, box, 1)
    }, WATCH_STEP_MS / watch.speed)
    return watchDraw(watch, box)
  }
  const watchTogglePlay = (watch, box) => {
    watch.playing = !watch.playing
    if (watch.playing && watch.index >= watch.steps.length - 1) watch.index = 0
    watchReplay(watch, box)
  }
  // A pause is refreshed while this window is open; when the window goes, the flag goes stale and
  // the browser goes on by itself (see browse_record.paused).
  const WATCH_BEAT_MS = 10000
  const watchBeat = (watch) => {
    watchUnbeat(watch)
    watch.beat = setInterval(() => {
      call('browse_pause', { session: watch.id, on: true })
      if (watch.taken) call('browse_takeover', { session: watch.id, on: true, refresh: true })
    }, WATCH_BEAT_MS)
  }
  const watchUnbeat = (watch) => {
    if (watch && watch.beat) clearInterval(watch.beat)
    if (watch) watch.beat = 0
  }
  // Take over opens the paused page in a window of Anka's own browser; giving back closes it.
  const watchTakeover = async (watch, box) => {
    const answer = await call('browse_takeover', { session: watch.id, on: !watch.taken })
    if (answer.ok) watch.taken = Boolean(answer.taken)
    if (watch.taken) watchBeat(watch)
    else if (!watch.paused) watchUnbeat(watch)
    if (answer.ok && !watch.taken && answer.reason) box.append(node('p', { class: 'info', text: answer.reason }))
    if (answer.ok && answer.signed_in) box.append(node('p', { class: 'info', text: t('takeover_signed_in', { host: answer.signed_in.host }) }))
    watchDraw(watch, box)
  }
  const watchPause = async (watch, box) => {
    const answer = await call('browse_pause', { session: watch.id, on: !watch.paused })
    if (answer.ok) watch.paused = Boolean(answer.paused)
    if (watch.paused) watchBeat(watch)
    else watchUnbeat(watch)
    watchDraw(watch, box)
  }
  // While the conversation works, the record is read again every second and a new step is shown.
  const watchLive = (watch, box, conversation) => {
    watchStop()
    watch.timer = setInterval(async () => {
      if (!(await watchLoad(watch))) return
      if (!watch.playing) watchDraw(watch, box)
      if (!isRunning(conversation)) watchStop()
    }, WATCH_POLL_MS)
  }
  const watchSection = (conversation) => {
    const watch = watchReset(conversation.id)
    const box = node('section', { class: 'watch' }, node('p', { class: 'info', text: t('watch_loading') }))
    watchLoad(watch).then(() => {
      if (!watch.steps.length) box.replaceChildren(node('p', { class: 'info', text: t('watch_none') }))
      else watchDraw(watch, box)
      if (isRunning(conversation)) watchLive(watch, box, conversation)
    })
    return box
  }

  // What the sheet shows: the changes (or the running tasks of a spec), the page, or the models.
  // Lagari in the window: the rules are the console's; the sheet shows what the engine says and asks
  // the user. Nothing starts or stops without the user's yes.
  const cloudSession = () => (state.selected && state.selected.kind === 'conversation' ? state.selected.id : '')
  const cloudState = (root) => state.cloud[root] || { status: null, ui: {}, draft: '' }
  const refreshCloud = async (root) => {
    if (!root) return
    const entry = cloudState(root)
    const answer = await call('lagari_status', { root, session: cloudSession() })
    entry.status = answer.ok ? answer : { connected: false }
    if (!answer.ok) entry.ui = { notice: answer.error }
    state.cloud[root] = entry
    render()
  }
  // One change the user asked for; the engine answers with what must be asked next, or says it is done.
  const cloudUpdate = async (root, name, args) => {
    const entry = cloudState(root)
    const answer = await call(name, { root, session: cloudSession(), ...args })
    entry.ui = { notice: answer.ok ? (answer.line || '') : answer.error }
    if (answer.ok && answer.run) entry.draft = ''
    if (answer.ok) {
      if (answer.ask_permission) entry.ui.ask = true
      if (answer.choose) entry.ui.choose = answer.choose
      if (answer.question) entry.ui.question = { text: answer.question, args: { text: args.text || '', project: answer.project || '', agent: answer.agent || '' } }
    }
    state.cloud[root] = entry
    await refreshCloud(root)
  }
  const cloudButton = (text, onclick, primary = false) =>
    node('button', { type: 'button', class: primary ? 'btn primary' : 'btn', text, onclick })
  const cloudPermission = (root) =>
    node('div', { class: 'cloud-block' },
      node('p', { class: 'sub', text: t('cloud_ask_question') }),
      node('div', { class: 'cloud-row' },
        cloudButton(t('cloud_perm_ask'), () => cloudUpdate(root, 'lagari_permission', { mode: 'ask' })),
        cloudButton(t('cloud_perm_limits'), () => cloudUpdate(root, 'lagari_permission', { mode: 'limits' }), true)))
  const cloudChoose = (root, choose) => {
    const entry = cloudState(root)
    const project = entry.ui.pick || (choose.projects || [])[0] || ''
    return node('div', { class: 'cloud-block' },
      node('p', { class: 'sub', text: t('cloud_choose_project') }),
      node('div', { class: 'cloud-row' }, ...(choose.projects || []).map((name) =>
        cloudButton(name, () => { entry.ui.pick = name; render() }, name === project))),
      node('p', { class: 'sub', text: t('cloud_choose_agent') }),
      node('div', { class: 'cloud-row' }, ...(choose.agents || []).map((agent) =>
        cloudButton(agent, () => cloudUpdate(root, 'lagari_choose', { project, agent }), false))))
  }
  const cloudQuestion = (root, question) =>
    node('div', { class: 'cloud-block' },
      node('p', { text: question.text }),
      node('div', { class: 'cloud-row' },
        cloudButton(t('cloud_confirm'), () => cloudUpdate(root, 'lagari_start', { ...question.args, confirmed: true }), true),
        cloudButton(t('answer_cancel'), () => { state.cloud[root].ui = {}; render() })))
  const cloudStart = (root) => {
    const entry = cloudState(root)
    const area = node('textarea', { rows: '2', 'aria-label': t('cloud_start_label'), placeholder: t('cloud_start_label'),
      oninput: (event) => { entry.draft = event.currentTarget.value } })
    area.value = entry.draft || ''
    return node('div', { class: 'cloud-block' }, area,
      node('div', { class: 'cloud-row' }, cloudButton(t('cloud_start'), () => {
        const text = area.value.trim()
        if (!text) return
        cloudUpdate(root, 'lagari_start', { text }) // The text stays in the box until a job has started.
      }, true)))
  }
  const cloudJobs = (root, status) => {
    const entry = cloudState(root)
    const jobs = status.jobs || []
    if (!jobs.length) return node('p', { class: 'sub', text: t('cloud_no_jobs') })
    return node('ul', { class: 'cloud-jobs' }, ...jobs.map((job) => {
      const active = !['done', 'failed', 'stopped', 'cancelled'].includes(String(job.state || '').toLowerCase())
      const askStop = entry.ui.stopRun === job.run
      const actions = []
      if (active && !askStop) actions.push(cloudButton(t('cloud_stop'), () => { entry.ui = { stopRun: job.run }; render() }))
      if (askStop) {
        actions.push(node('span', { class: 'sub', text: t('cloud_stop_ask') }))
        actions.push(cloudButton(t('cloud_stop'), () => cloudUpdate(root, 'lagari_stop', { run: job.run, confirmed: true }), true))
        actions.push(cloudButton(t('answer_cancel'), () => { entry.ui = {}; render() }))
      }
      if (job.answer && !job.given) actions.push(cloudButton(t('cloud_use_here'), () => cloudUpdate(root, 'lagari_here', { run: job.run })))
      return node('li', { class: 'cloud-job' }, node('span', { text: job.line }), node('div', { class: 'cloud-row' }, ...actions))
    }))
  }
  // Places: the console's own question before anything is sent. The preview is kept on the engine side
  // until the yes, so the files sent are the ones the user was asked about.
  const loadPlaces = async () => {
    const answer = await call('place_list', {})
    state.placeUi.list = answer.ok ? answer.places : []
    state.placeUi.error = answer.ok ? '' : answer.error
    render()
  }
  const placesSection = () => {
    const ui = state.placeUi
    if (!ui.list) return node('p', { class: 'empty-note', text: t('cloud_loading') })
    if (!ui.list.length) return node('p', { class: 'empty-note', text: t('places_none') })
    const select = node('select', {
      'aria-label': t('places_pick'),
      onchange: (event) => { ui.place = event.target.value; ui.question = ''; render() },
    }, ...ui.list.map((place) => node('option', { value: place.name, text: `${place.name} · ${place.host}` })))
    const chosen = ui.list.find((place) => place.name === ui.place) || ui.list[0]
    select.value = chosen.name
    const area = node('textarea', {
      rows: '2',
      'aria-label': t('places_task_label'),
      placeholder: t('places_task_label'),
      oninput: (event) => { ui.task = event.target.value },
    })
    area.value = ui.task
    const parts = [
      select,
      area,
      node('div', { class: 'cloud-row' }, cloudButton(t('places_ask'), async () => {
        ui.question = ''
        ui.sent = ''
        const answer = await call('place_preview', { root: currentRoot(), place: chosen.name, task: ui.task })
        ui.error = answer.ok ? '' : answer.error
        ui.question = answer.ok ? answer.question : ''
        ui.pending = chosen.name
        render()
      }, true)),
    ]
    if (ui.question) {
      parts.push(
        node('p', { class: 'sub', text: ui.question }),
        node('div', { class: 'cloud-row' },
          cloudButton(t('places_send'), async () => {
            const answer = await call('place_start', { root: currentRoot(), place: ui.pending, task: ui.task, confirmed: true })
            ui.question = ''
            ui.error = answer.ok ? '' : answer.error
            ui.sent = answer.ok ? t('places_sent', { job: answer.job }) : ''
            render()
          }, true),
          cloudButton(t('answer_cancel'), () => { ui.question = ''; render() })),
      )
    }
    if (ui.error) parts.push(node('p', { class: 'sub', text: ui.error }))
    if (ui.sent) parts.push(node('p', { class: 'sub', text: ui.sent }))
    return node('div', { class: 'cloud' }, ...parts)
  }

  const cloudSection = (root) => {
    const entry = cloudState(root)
    const status = entry.status
    if (!status) return node('p', { class: 'sub', text: t('cloud_loading') })
    if (!status.connected) return node('p', { class: 'sub', text: t('cloud_not_set_up') })
    const ui = entry.ui || {}
    const parts = []
    if (ui.notice) parts.push(node('p', { class: 'sub', text: ui.notice }))
    if (!status.answered || ui.ask) parts.push(cloudPermission(root))
    if (ui.choose) parts.push(cloudChoose(root, ui.choose))
    if (ui.question) parts.push(cloudQuestion(root, ui.question))
    parts.push(cloudStart(root), cloudJobs(root, status))
    return node('div', { class: 'cloud' }, ...parts)
  }

  // The settings of the sheet. Each change is written the way /config writes it; a change that
  // asks first shows its question here, and No is the default.
  const loadSettings = async () => {
    const answer = await call('settings_view', {})
    if (answer.ok) state.settingsView = answer
    else state.settingsError = answer.error
  }
  const saveSetting = async (key, value, confirmed = false) => {
    state.settingsError = ''
    const answer = await call('settings_set', { key, value, confirmed })
    if (!answer.ok) {
      state.settingsError = answer.error
      return render()
    }
    if (answer.question) {
      state.settingAsk = { key, value, question: answer.question }
      return render()
    }
    state.settingAsk = null
    if (key === 'language') return window.location.reload() // the window's own texts are read at start
    await loadSettings()
    render()
  }
  // A mode that lets Anka change files without asking is a loosening: it is asked first.
  const chooseMode = (mode) => {
    if (mode === 'auto' && modeNow() !== 'auto') {
      state.settingAsk = { key: 'mode', value: mode, question: t('settings_mode_ask') }
      return render()
    }
    setMode(mode)
  }
  const choiceSegment = (label, options, current, onpick) =>
    node('span', { class: 'segment', role: 'group', 'aria-label': label },
      options.map(([value, name]) =>
        node('button', { type: 'button', class: 'segment-button', 'aria-pressed': String(value === current), text: name, onclick: () => onpick(value) })))
  const settingsSection = () => {
    const view = state.settingsView
    if (!view) return node('p', { class: 'empty-note', text: state.settingsError || t('settings_loading') })
    const row = (label, control) => node('div', { class: 'menu-row settings-row' }, node('span', { text: label }), control)
    const language = node('select', {
      'aria-label': t('settings_language'),
      onchange: (event) => saveSetting('language', event.target.value),
    }, ...view.languages.map(([code, name]) => node('option', { value: code, text: name })))
    language.value = view.language
    const quiet = node('input', {
      type: 'text',
      'aria-label': t('settings_quiet'),
      placeholder: '22:00-08:00',
      maxlength: '20',
      value: view.quiet_hours || '',
      onkeydown: (event) => {
        if (event.key === 'Enter') {
          event.preventDefault()
          saveSetting('quiet_hours', event.currentTarget.value.trim())
        }
      },
    })
    const parts = [
      row(t('settings_language'), language),
      row(t('appearance'), choiceSegment(t('appearance'), [['system', t('appearance_system')], ['dark', t('appearance_dark')], ['light', t('appearance_light')]], state.appearance, (look) => setLook(look))),
      row(t('model_title'), node('span', { class: 'row-end' },
        node('span', { class: 'sub', text: currentModel() || t('model_auto') }),
        node('button', { type: 'button', class: 'link-button', text: t('settings_model_change'), onclick: () => openModels() }))),
      row(t('mode_label'), choiceSegment(t('mode_label'), MODES.map((mode) => [mode, MODE_WORDS[mode]().short]), modeNow(), chooseMode)),
      row(t('settings_notify'), choiceSegment(t('settings_notify'), [
        ['bell', t('settings_notify_bell')],
        ['desktop', t('settings_notify_desktop')],
        ['off', t('settings_notify_off')],
      ], view.notify, (value) => saveSetting('notify', value))),
      row(t('settings_quiet'), node('span', { class: 'row-end' }, quiet,
        cloudButton(t('settings_quiet_save'), () => saveSetting('quiet_hours', quiet.value.trim())))),
    ]
    if (state.settingAsk) {
      const ask = state.settingAsk
      parts.push(node('div', { class: 'settings-ask' },
        node('p', { class: 'sub', text: ask.question }),
        node('div', { class: 'cloud-row' },
          cloudButton(t('settings_no'), () => { state.settingAsk = null; render() }, true),
          cloudButton(t('settings_yes'), () => {
            state.settingAsk = null
            if (ask.key === 'mode') return setMode(ask.value)
            return saveSetting(ask.key, ask.value, true)
          }))))
    }
    if (state.settingsError) parts.push(node('p', { class: 'sub', text: state.settingsError }))
    parts.push(node('div', { class: 'cloud-row' },
      cloudButton(t('settings_file'), async () => {
        const answer = await call('open_settings', {})
        if (!answer.ok) sendError(answer.error)
      })))
    return node('div', { class: 'settings' }, ...parts)
  }

  const renderSheet = () => {
    const sheet = state.sheet
    if (sheet !== 'watch') {
      watchStop()
      watchUnbeat(state.watch)
    }
    $('scrim').hidden = !sheet || docked()
    $('aside').hidden = !sheet
    $('aside').setAttribute('aria-modal', String(!docked()))
    $('sheet-back').hidden = !docked() || !sheet || sheet === 'sessions'
    $('side-tabs').classList.remove('open')
    $('views-toggle').setAttribute('aria-expanded', 'false')
    markTabs()
    $('models').hidden = sheet !== 'models'
    $('aside-body').hidden = !sheet || sheet === 'models'
    $('aside-note').textContent = ''
    $('aside-error').textContent = ''
    if (!sheet) return
    const root = currentRoot()
    if (sheet === 'models') {
      $('aside-title').textContent = t('model_title')
      $('aside-sub').textContent = ''
      $('undo').hidden = true
      drawModels()
    } else if (sheet === 'sessions') {
      $('aside-title').textContent = t('this_conversation')
      $('aside-sub').textContent = ''
      $('undo').hidden = true
      $('aside-body').replaceChildren(overview())
    } else if (sheet === 'page') {
      $('aside-title').textContent = t('point_title')
      $('aside-sub').textContent = ''
      $('undo').hidden = true
      $('aside-body').replaceChildren(pointSection(root))
    } else if (sheet === 'plugins') {
      $('aside-title').textContent = t('plugins_title')
      $('aside-sub').textContent = ''
      $('undo').hidden = true
      $('aside-body').replaceChildren(pluginsSection())
    } else if (sheet === 'watch') {
      $('aside-title').textContent = t('watch_title')
      $('aside-sub').textContent = ''
      $('undo').hidden = true
      $('aside-body').replaceChildren(watchSection(state.selected))
    } else if (sheet === 'settings') {
      $('aside-title').textContent = t('settings')
      $('aside-sub').textContent = t('settings_sub')
      $('undo').hidden = true
      $('aside-body').replaceChildren(settingsSection())
    } else if (sheet === 'places') {
      $('aside-title').textContent = t('places_title')
      $('aside-sub').textContent = ''
      $('undo').hidden = true
      $('aside-body').replaceChildren(placesSection())
    } else if (sheet === 'cloud') {
      $('aside-title').textContent = t('cloud_title')
      $('aside-sub').textContent = ''
      $('undo').hidden = true
      $('aside-body').replaceChildren(cloudSection(root))
    } else if (sheet === 'map') {
      $('aside-title').textContent = t('map_title')
      $('aside-sub').textContent = ''
      $('undo').hidden = true
      $('aside-body').replaceChildren(mapSection(root))
    } else if (state.selected && state.selected.kind === 'spec') {
      const spec = (project(state.selected.root).specs || []).find((item) => item.id === state.selected.id)
      renderSpecAside(spec || { tasks: [] }, state.selected.root)
    } else {
      renderChanges()
    }
  }

  // The project map: rows from the page's own call, drawn as bars in SVG and as a table of the
  // same numbers for screen readers. Names are text; nothing from the project is markup.
  const MAP_LIMIT = { rows: 40, name: 60 }
  const mapSection = (root) => {
    const box = node('section', { class: 'map' }, node('p', { class: 'info', text: t('map_loading') }))
    call('project_map', { root }).then((answer) => {
      if (!answer.ok) {
        box.replaceChildren(node('p', { class: 'info', text: t('map_failed') }))
        return
      }
      box.replaceChildren(...drawMap(answer))
    })
    return node('div', { class: 'map-all' }, box, noteGraphSection(root))
  }

  // The memory graph: notes as dots, a line where two notes name each other or share words. The
  // list under it carries the same notes for screen readers. Names are text; nothing is markup.
  const NOTE_LIMIT = 60
  const noteGraphSection = (root) => {
    const box = node('section', { class: 'notes-graph' }, node('p', { class: 'info', text: t('notes_graph_loading') }))
    call('note_graph', { root }).then((answer) => {
      if (!answer || !answer.ok) {
        box.replaceChildren(node('p', { class: 'info', text: t('notes_graph_failed') }))
        return
      }
      box.replaceChildren(...drawNoteGraph(answer))
    })
    return box
  }
  const drawNoteGraph = (answer) => {
    const nodes = (answer.nodes || []).slice(0, NOTE_LIMIT)
    if (!nodes.length) return [node('p', { class: 'info', text: t('notes_graph_none') })]
    const svgNs = $('mascot').content.firstElementChild.namespaceURI
    const svg = document.createElementNS(svgNs, 'svg')
    svg.setAttribute('viewBox', '0 0 100 100')
    svg.setAttribute('class', 'note-graph')
    svg.setAttribute('aria-hidden', 'true') // The list below carries the same notes.
    svg.setAttribute('focusable', 'false')
    const place = new Map(nodes.map((item) => [Number(item.id), item]))
    for (const link of answer.links || []) {
      const from = place.get(Number(link.a))
      const to = place.get(Number(link.b))
      if (!from || !to) continue
      const line = document.createElementNS(svgNs, 'line')
      line.setAttribute('x1', from.x)
      line.setAttribute('y1', from.y)
      line.setAttribute('x2', to.x)
      line.setAttribute('y2', to.y)
      line.setAttribute('class', link.why === 'named' ? 'note-link named' : 'note-link shared')
      svg.appendChild(line)
    }
    for (const item of nodes) {
      const dot = document.createElementNS(svgNs, 'circle')
      dot.setAttribute('cx', item.x)
      dot.setAttribute('cy', item.y)
      dot.setAttribute('r', 2.4)
      dot.setAttribute('class', 'note-dot')
      svg.appendChild(dot)
    }
    const total = Math.max(0, Number(answer.total) || 0)
    const links = (answer.links || []).length
    const hidden = Math.max(0, Number(answer.hidden) || 0)
    const parts = [node('h3', { text: t('notes_graph_title') }), svg,
      node('p', { class: 'sub', text: t('notes_graph_summary', { notes: total, links }) })]
    if (hidden) parts.push(node('p', { class: 'sub', text: t('notes_graph_hidden', { count: hidden }) }))
    parts.push(node('ul', { class: 'note-list' }, nodes.map((item) =>
      node('li', { text: String(item.label).replace(/[\u0000-\u001f\u007f]/g, ' ') }))))
    return parts
  }
  const drawMap = (answer) => {
    const rows = (answer.entries || []).slice(0, MAP_LIMIT.rows).map((row) => ({
      name: row.top ? t('map_top') : String(row.name).replace(/[\u0000-\u001f\u007f]/g, ' ').slice(0, MAP_LIMIT.name),
      files: Math.max(0, Number(row.files) || 0),
      items: Math.max(0, Number(row.items) || 0),
    }))
    if (!rows.length) return [node('p', { class: 'info', text: t('map_none') })]
    const svgNs = $('mascot').content.firstElementChild.namespaceURI
    const max = Math.max(...rows.map((row) => row.files), 1)
    const row = 24
    const left = 160
    const width = 260
    const svg = document.createElementNS(svgNs, 'svg')
    svg.setAttribute('viewBox', `0 0 ${left + width + 60} ${rows.length * row + 6}`)
    svg.setAttribute('aria-hidden', 'true') // The table below carries the same numbers.
    svg.setAttribute('focusable', 'false')
    rows.forEach((item, index) => {
      const y = 4 + index * row
      const size = (item.files / max) * width
      const label = document.createElementNS(svgNs, 'text')
      label.setAttribute('x', left - 8)
      label.setAttribute('y', y + row / 2)
      label.setAttribute('text-anchor', 'end')
      label.setAttribute('dominant-baseline', 'middle')
      label.style.fill = 'var(--ink)'
      label.style.fontSize = '12px'
      label.textContent = item.name
      const bar = document.createElementNS(svgNs, 'rect')
      bar.setAttribute('x', left)
      bar.setAttribute('y', y + 5)
      bar.setAttribute('width', size.toFixed(2))
      bar.setAttribute('height', 13)
      bar.setAttribute('rx', 2)
      bar.style.fill = 'var(--link)'
      svg.append(label, bar)
    })
    const table = node(
      'table',
      { class: 'chart-table' },
      node('caption', { text: t('map_caption') }),
      node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: t('map_folder') }), node('th', { scope: 'col', text: t('map_files') }), node('th', { scope: 'col', text: t('map_items') }))),
      node('tbody', {}, ...rows.map((item) => node('tr', {}, node('th', { scope: 'row', text: item.name }), node('td', { text: String(item.files) }), node('td', { text: String(item.items) }))))
    )
    const parts = [node('figure', { class: 'chart' }, svg), table]
    const hidden = Math.max(0, Number(answer.hidden) || 0)
    if (hidden) parts.push(node('p', { class: 'info', text: t('map_more', { count: hidden }) }))
    return parts
  }

  // Everything is drawn anew, so the keyboard goes back to where it was.
  const PARTS = ['list-pop', 'more-pop', 'body', 'approvals', 'aside-body', 'models']
  const FOCUSABLE = 'button, summary, a, input, select, textarea, [tabindex]'
  const place = () => {
    const active = document.activeElement
    const part = PARTS.map($).find((element) => element && element.contains(active))
    if (!part || active === part) return null
    return { part, index: [...part.querySelectorAll(FOCUSABLE)].indexOf(active), text: active.textContent }
  }

  // The Lagari sheet looks again every 10 seconds while it is open, and the timer stops when it closes.
  let cloudTimer = 0
  const watchCloud = () => {
    if (state.sheet === 'cloud') {
      if (!cloudTimer) cloudTimer = setInterval(() => refreshCloud(currentRoot()), 10000)
    } else if (cloudTimer) {
      clearInterval(cloudTimer)
      cloudTimer = 0
    }
  }
  // The sessions board: other open conversations, what they sent, work waiting for a yes, and the
  // sessions this conversation started. Its own functions; every value is put in as text.
  const BOARD_MS = 8000
  const boardKey = () => (state.selected && state.selected.id ? { root: currentRoot(), session: state.selected.id } : null)
  const loadBoard = async () => {
    const key = boardKey()
    if (!key || !state.projects.length) return
    const answer = await call('sessions_board', key)
    if (!answer.ok) return
    state.board = { session: key.session, ...answer.board }
    state.elsewhere = new Set(answer.board.open.map((item) => item.session))
    renderBoard()
    renderNav()
    if (modeNow() === 'auto') autoCommit(key, answer.board.started)
  }
  // In the automatic mode a finished agent's work is committed by itself, as Claude works: only
  // its own files, never pushed, and taken back from its chip. A task whose files hold changes it
  // may not have made is left for the person, with its Commit button.
  const autoCommit = async (key, started) => {
    for (const item of started) {
      if (item.status !== 'succeeded' || state.boardCommitted[item.id] || state.autoTried[item.id]) continue
      state.autoTried[item.id] = true
      const check = await call('session_commit_check', { ...key, task: item.id })
      if (!check.ok || (check.proposal.mixed || []).length) continue
      const done = await call('session_commit', { ...key, task: item.id, confirmed: true, shown: check.proposal })
      if (done.ok) state.boardCommitted[item.id] = done.hash
    }
    renderBoard()
  }
  // One commit at a press: the press is the yes, and what is committed is what was just checked.
  const commitNow = async (item) => {
    const key = boardKey()
    const check = await call('session_commit_check', { ...key, task: item.id })
    if (!check.ok) return sendError(check.error)
    const done = await call('session_commit', { ...key, task: item.id, confirmed: true, shown: check.proposal })
    if (!done.ok) return sendError(done.error)
    state.boardCommitted[item.id] = done.hash
    renderBoard()
  }
  const uncommit = async (item) => {
    const answer = await call('session_uncommit', { ...boardKey(), task: item.id, hash: state.boardCommitted[item.id] })
    if (!answer.ok) return sendError(answer.error)
    delete state.boardCommitted[item.id]
    state.autoTried[item.id] = true
    state.chipsGone[item.id] = false
    renderBoard()
  }
  const chip = (item, kind, ...rest) => node('div', { class: `chip ${kind}` },
    kind === 'running' ? node('span', { class: 'ov-spin', 'aria-hidden': 'true' }) : tabIcon(OV_ICONS[kind === 'done' ? 'succeeded' : kind === 'failed' ? 'failed' : 'queued']),
    node('span', { class: 'chip-title', text: item.title }), ...rest)
  const chipButton = (label, onclick, icon) => node('button', { type: 'button', class: 'chip-btn', onclick, title: label, 'aria-label': label }, icon ? tabIcon(icon) : label)
  const activityChips = (data) => data.started.flatMap((item) => {
    if (state.chipsGone[item.id]) return []
    const gone = () => { state.chipsGone[item.id] = true; renderBoard() }
    if (item.status === 'running' || item.status === 'queued') {
      return [chip(item, 'running', node('span', { class: 'chip-sub', text: boardStatus(item.status) }),
        chipButton(t('board_stop'), async () => { await call('session_stop', { ...boardKey(), task: item.id }); await loadBoard() }, OV_ICONS.stop))]
    }
    if (item.status === 'succeeded') {
      const hash = state.boardCommitted[item.id]
      return [chip(item, 'done',
        hash ? node('span', { class: 'chip-sub', text: t('board_committed', { hash }) }) : node('span', { class: 'chip-sub', text: boardStatus(item.status) }),
        hash ? node('button', { type: 'button', class: 'chip-act', text: t('undo'), onclick: () => uncommit(item) })
          : node('button', { type: 'button', class: 'chip-act solid', text: t('board_commit'), onclick: () => commitNow(item) }),
        chipButton(t('close'), gone, OV_ICONS.failed))]
    }
    if (item.status === 'failed') return [chip(item, 'failed', node('span', { class: 'chip-sub', text: boardStatus(item.status) }), chipButton(t('close'), gone, OV_ICONS.failed))]
    return []
  })
  const startBoard = () => {
    loadBoard()
    setInterval(loadBoard, BOARD_MS)
  }
  const boardStatus = (status) => {
    if (status === 'queued') return t('board_status_queued')
    if (status === 'running') return t('board_status_running')
    if (status === 'succeeded') return t('board_status_succeeded')
    if (status === 'failed') return t('board_status_failed')
    if (status === 'cancelled') return t('board_status_cancelled')
    return t('board_status_gone')
  }
  const boardCard = (...children) => node('section', { class: 'board-card' }, ...children)
  const workCard = (item) =>
    boardCard(
      node('p', { class: 'board-from', text: t('board_work_asked', { name: item.from }) }),
      node('p', { class: 'board-text', text: item.text }),
      node(
        'div',
        { class: 'board-actions' },
        node('button', {
          type: 'button',
          class: 'btn solid',
          onclick: async () => {
            const answer = await call('session_work', { ...boardKey(), item: item.id, yes: true })
            if (answer.ok && answer.text) {
              if (state.pop === 'chat') closePop(false)
              $('ask').value = answer.text
              $('ask').focus()
            }
            await loadBoard()
          },
        }, t('board_yes')),
        node('button', {
          type: 'button',
          class: 'btn quiet',
          onclick: async () => {
            await call('session_work', { ...boardKey(), item: item.id, yes: false })
            await loadBoard()
          },
        }, t('board_no')),
      ),
    )
  const messageCard = (card) =>
    boardCard(
      node('p', { class: 'board-from', text: card.label ? t('board_from', { name: card.label }) : t('board_program') }),
      node('p', { class: 'board-text', text: card.text }),
    )
  // "After this one": the user's own words, queued to start once this task has succeeded. The words
  // stay in state, so the board's refresh does not clear them.
  const afterRow = (item) => {
    const open = state.boardAfter && state.boardAfter.task === item.id
    if (!open) {
      return node('button', {
        type: 'button',
        class: 'btn quiet',
        onclick: () => { state.boardAfter = { task: item.id, text: '' }; renderBoard() },
      }, t('board_after'))
    }
    const area = node('textarea', {
      rows: '2',
      'aria-label': t('board_after_placeholder'),
      placeholder: t('board_after_placeholder'),
      oninput: (event) => { state.boardAfter.text = event.target.value },
    })
    area.value = state.boardAfter.text
    return node('div', { class: 'board-after' }, area,
      node('button', {
        type: 'button',
        class: 'btn',
        onclick: async () => {
          const text = state.boardAfter.text.trim()
          if (!text) return
          const answer = await call('session_after', { ...boardKey(), task: item.id, text })
          if (answer.ok) state.boardAfter = null
          await loadBoard()
        },
      }, t('board_after_queue')))
  }
  // "Commit": the files a finished task changed and its message, shown before one yes. Nothing is
  // pushed, and only those files go in the commit.
  const commitRow = (item) => {
    if (state.boardCommitted[item.id]) return node('p', { class: 'note', text: t('board_committed', { hash: state.boardCommitted[item.id] }) })
    const open = state.boardCommit && state.boardCommit.task === item.id
    if (!open) {
      return node('button', {
        type: 'button',
        class: 'btn quiet',
        onclick: async () => {
          const answer = await call('session_commit_check', { ...boardKey(), task: item.id })
          state.boardCommit = answer.ok ? { task: item.id, proposal: answer.proposal, error: '' } : { task: item.id, proposal: null, error: answer.error }
          renderBoard()
        },
      }, t('board_commit'))
    }
    const proposal = state.boardCommit.proposal
    if (!proposal) return node('p', { class: 'board-error', text: state.boardCommit.error })
    return node('div', { class: 'board-commit' },
      node('p', { class: 'board-from', text: t('board_commit_message', { message: proposal.message }) }),
      node('ul', { class: 'board-files' }, ...proposal.files.map((name) => node('li', { text: name }))),
      proposal.mixed && proposal.mixed.length ? node('p', { class: 'board-from', text: t('board_mixed', { files: proposal.mixed.join(', ') }) }) : '',
      node('p', { class: 'board-error', text: state.boardCommit.error }),
      node('div', { class: 'board-row' },
        node('button', {
          type: 'button',
          class: 'btn',
          onclick: async () => {
            const answer = await call('session_commit', { ...boardKey(), task: item.id, confirmed: true, shown: proposal })
            if (answer.ok) {
              state.boardCommitted[item.id] = answer.hash
              state.boardCommit = null
            } else state.boardCommit.error = answer.error
            await loadBoard()
          },
        }, t('board_commit_yes')),
        node('button', {
          type: 'button',
          class: 'btn quiet',
          onclick: () => { state.boardCommit = null; renderBoard() },
        }, t('answer_cancel')),
      ),
    )
  }
  const startedCard = (items, named = true) =>
    boardCard(
      named ? node('p', { class: 'board-from', text: t('board_started') }) : '',
      ...items.map((item) =>
        node(
          'div',
          { class: 'board-row', 'data-status': item.status },
          node('span', { class: 'board-title', text: item.title }),
          node('span', { class: 'board-state', text: boardStatus(item.status) }),
          ['queued', 'running'].includes(item.status)
            ? node('button', {
                type: 'button',
                class: 'btn quiet',
                onclick: async () => {
                  await call('session_stop', { ...boardKey(), task: item.id })
                  await loadBoard()
                },
              }, t('board_stop'))
            : '',
          item.status === 'gone' ? '' : afterRow(item),
          item.status === 'succeeded' ? commitRow(item) : '',
        ),
      ),
    )
  const renderBoard = () => {
    const box = $('board')
    const chat = $('chat-board')
    const data = state.board
    const current = boardKey()
    if (!data || !current || data.session !== current.session) {
      box.hidden = true
      box.replaceChildren()
      chat.hidden = true
      chat.replaceChildren()
      return
    }
    const cards = [
      ...data.work.map(workCard),
      ...data.cards.map(messageCard),
      ...(data.started.length ? [startedCard(data.started)] : []),
    ]
    // One quiet line above the conversation: what waits, counted. Its cards and their buttons open
    // behind it: in the conversation's menu at the top right on a wide window, under the line here.
    const wide = docked()
    const parts = [
      data.work.length ? counted(data.work.length, 'board_count_work_one', 'board_count_work_many') : '',
      data.cards.length ? counted(data.cards.length, 'board_count_msg_one', 'board_count_msg_many') : '',
      data.started.length && !wide ? counted(data.started.length, 'board_count_started_one', 'board_count_started_many') : '',
    ].filter(Boolean)
    const open = wide ? state.sheet === 'sessions' : state.boardOpen
    const line = node('button', {
      type: 'button',
      class: 'board-line' + (data.work.length ? ' asks' : ''),
      'aria-expanded': String(Boolean(open)),
      'aria-controls': wide ? 'aside' : undefined,
      onclick: () => {
        if (!docked()) { state.boardOpen = !state.boardOpen; return renderBoard() }
        if (state.sheet !== 'sessions') openSheet('sessions', line)
      },
    }, node('span', { class: 'board-dot', 'aria-hidden': 'true' }), node('span', { text: parts.join(' · ') }))
    // When the right column already shows this conversation, the line would only repeat it.
    const shown = wide && !sideOff('right') && state.sheet === 'sessions'
    box.hidden = cards.length === 0 || shown
    chat.replaceChildren()
    chat.hidden = true
    if (wide) {
      // A wide window works as Claude does: agents run on their own and show only as small chips
      // above the box; a request or a message opens the right column.
      const chips = activityChips(data)
      const asks = data.work.length || data.cards.length
      box.hidden = !chips.length && (!asks || shown)
      box.replaceChildren(...(asks && !shown ? [line] : []), ...chips)
      if (state.sheet === 'sessions') $('aside-body').replaceChildren(overview())
    } else {
      box.replaceChildren(line, open ? node('div', { class: 'board-list' }, ...cards) : '')
    }
  }
  const boardGroup = (title, items) =>
    items.length ? node('section', { class: 'board-group' }, node('h3', { class: 'board-head', text: title }), ...items) : ''
  // The right column's first view, after Claude Code's session rail and Kiro's side panel: this
  // conversation at a glance. One card for the files it changed, with a bar for each; one for the
  // agents it started, with a dot for each. A row shows the one step that fits its state; the rest
  // wait behind its "More options".
  // Each agent's state as a small badge with its own mark: a turning ring while it runs, a tick
  // when done, a cross when it failed; its one step as a real button with an icon.
  const OV_ICONS = {
    queued: 'M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z',
    succeeded: 'M5 12.5l4.5 4.5L19 7.5',
    failed: 'M7 7l10 10M17 7L7 17',
    stop: 'M7 7h10v10H7z',
    commit: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM3 12h5M16 12h5',
  }
  const fileBar = (added, removed, most) => {
    const width = (count) => `${Math.max(count ? 3 : 0, Math.round((count / Math.max(most, 1)) * 64))}px`
    // Widths go through the style object: the page's policy refuses a style attribute.
    const add = node('span', { class: 'ov-add' })
    const del = node('span', { class: 'ov-del' })
    add.style.width = width(added)
    del.style.width = width(removed)
    return node('span', { class: 'ov-bar', 'aria-hidden': 'true' }, add, del)
  }
  const overview = () => {
    const changes = project(currentRoot()).changes || {}
    const files = changes.files || []
    const data = state.board && boardKey() && state.board.session === boardKey().session ? state.board : null
    // A row that opens in place: a name, a quiet summary, a chevron. Shut until it is pressed.
    const fold = (key, title, summary, body) => {
      const open = Boolean(state.ovOpen[key])
      return node('section', { class: 'ov-fold' + (open ? ' open' : '') },
        node('button', {
          type: 'button', class: 'ov-row-head', 'aria-expanded': String(open),
          onclick: () => { state.ovOpen[key] = !open; $('aside-body').replaceChildren(overview()) },
        }, node('span', { class: 'ov-name-head', text: title }), node('span', { class: 'ov-sum' }, ...summary), node('span', { class: 'ov-chev', 'aria-hidden': 'true' })),
        open ? node('div', { class: 'ov-body' }, ...body) : '')
    }
    const parts = []
    // What waits on them is never folded away: it shows first, with its buttons.
    if (data) parts.push(...data.work.map((item) => { const card = workCard(item); card.className = 'ov-ask'; return card }))
    const rows = []
    if (files.length) {
      const most = Math.max(...files.map((file) => (file.added || 0) + (file.removed || 0)))
      rows.push(fold('changes', t('changes'), [
        node('span', { text: counted(files.length, 'count_file', 'count_files') }),
        node('span', { class: 'add', text: `+${changes.added || 0}` }),
        node('span', { class: 'del', text: `\u2212${changes.removed || 0}` }),
      ], [
        ...files.map((file) => {
          const path = file.path || ''
          const cut = path.lastIndexOf('/')
          return node('button', { type: 'button', class: 'ov-file', onclick: () => openSheet('changes', $('aside')) },
            node('span', { class: 'ov-name' }, node('span', { text: path.slice(cut + 1) }), cut > 0 ? node('span', { class: 'ov-dir', text: path.slice(0, cut) }) : ''),
            fileBar(file.added || 0, file.removed || 0, most))
        }),
        node('button', { type: 'button', class: 'ov-link', text: t('overview_all'), onclick: () => openSheet('changes', $('aside')) }),
      ]))
    }
    if (data && data.cards.length) {
      const notes = data.cards.map((card) => node('p', { class: 'ov-note' },
        node('span', { class: 'ov-from', text: card.label || t('board_program') }), node('span', { text: card.text })))
      rows.push(fold('messages', t('board_messages'), [node('span', { text: counted(data.cards.length, 'board_count_msg_one', 'board_count_msg_many') })], notes))
    }
    if (rows.length) parts.push(node('div', { class: 'ov-group' }, ...rows))
    if (!parts.length) parts.push(node('p', { class: 'ov-empty', text: t('overview_empty') }))
    return node('div', { class: 'ov' }, ...parts)
  }
  const boardPanel = (data) =>
    node('div', { class: 'board-panel' },
      boardGroup(t('board_requests'), data.work.map(workCard)),
      boardGroup(t('board_messages'), data.cards.map(messageCard)),
      boardGroup(t('board_started'), data.started.length ? [startedCard(data.started, false)] : []),
    )
  const elsewhereMark = (conversation) =>
    state.elsewhere && state.elsewhere.has(conversation.id)
      ? node('span', { class: 'open-elsewhere', title: t('board_open_elsewhere'), 'aria-label': t('board_open_elsewhere') })
      : null

  const render = () => {
    const before = place()
    watchCloud()
    draw()
    if (!before || before.part.contains(document.activeElement)) return
    const again = before.part.querySelectorAll(FOCUSABLE)[before.index]
    // Another question may stand there now; its buttons must not get a key meant for the last one.
    if (again && again.textContent === before.text && before.part.id !== 'approvals') again.focus()
    else if (before.part.id === 'approvals') $('ask').focus()
  }

  const draw = () => {
    renderNav()
    renderTitle()
    renderPill()
    renderMore()
    renderRow()
    $('title-button').setAttribute('aria-expanded', String(state.pop === 'list' || docked()))
    $('more-button').setAttribute('aria-expanded', String(state.pop === 'more'))
    $('side-settings').setAttribute('aria-expanded', String(state.pop === 'more'))
    $('chat-pop').hidden = state.pop !== 'chat'
    const boardLine = document.querySelector('#board .board-line')
    if (boardLine && docked()) boardLine.setAttribute('aria-expanded', String(state.sheet === 'sessions'))
    $('list-pop').hidden = state.pop !== 'list' && !docked()
    $('list-pop').setAttribute('role', docked() ? 'navigation' : 'dialog')
    $('more-pop').hidden = state.pop !== 'more'
    const sel = state.selected
    if (!state.projects.length) {
      $('head').replaceChildren()
      $('body').replaceChildren(
        node(
          'div',
          { class: 'empty' },
          mascot(),
          node('h2', { text: t('no_projects_title') }),
          node('p', { text: t('no_projects_text') }),
          node('button', { type: 'button', class: 'btn primary', text: t('open_folder'), onclick: openFolder }),
        ),
      )
      $('approvals').replaceChildren()
      $('box').hidden = true
      $('detail').hidden = true
    } else if (sel && sel.kind === 'spec') {
      renderSpec()
    } else {
      renderConversation()
    }
    renderSheet()
    $('split-item').hidden = docked() || !(sel && sel.kind === 'conversation')
    $('chat-split').hidden = !(sel && sel.kind === 'conversation')
    $('chat-button').hidden = !docked() || !(sel && sel.kind === 'conversation')
    $('chat-button').title = t('split_title')
    $('chat-button').setAttribute('aria-pressed', String($('panes').classList.contains('split')))
    paneFollow()
  }

  const sendError = (error) => {
    state.sendError = error
    render()
  }

  const submit = async (event) => {
    event.preventDefault()
    const text = $('ask').value.trim()
    if (!text && !state.attachments.length) return
    const files = state.attachments
    state.attachments = []
    renderAttachments()
    await sendText(text, files)
    if (state.sendError && files.length) {
      state.attachments = files.concat(state.attachments)
      renderAttachments()
    }
  }

  // Files come from the user's own drop, paste or choice, never from a path in a message.
  const ATTACH_TYPE = /^(image\/(png|jpeg|gif|webp)|application\/pdf)$/
  const ATTACH_NAME = /\.(png|jpe?g|gif|webp|pdf|docx|xlsx|pptx)$/i
  const MAX_ATTACH_FILES = 10
  const MAX_ATTACH_BYTES = 50 * 1024 * 1024

  // The box grows with its text, up to about eight lines.
  const fitBox = (box) => {
    box.style.height = 'auto'
    box.style.height = `${Math.min(box.scrollHeight, 208)}px`
  }

  const readAsBase64 = (file) => new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '')
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(file)
  })

  // A refused file is skipped; the others are kept, and the first refusal is said.
  const addFiles = async (files) => {
    let problem = ''
    for (const file of Array.from(files)) {
      if (state.attachments.length >= MAX_ATTACH_FILES) {
        problem = problem || t('attachments_many', { count: MAX_ATTACH_FILES })
        break
      }
      // A sound file is not sent: its words go into the box, as if they were typed.
      if (/^audio\//.test(file.type) || /\.(wav|mp3|m4a|ogg|flac|webm)$/i.test(file.name)) {
        const heard = file.size > MAX_ATTACH_BYTES
          ? { ok: false, error: t('attachment_size', { name: file.name }) }
          : await call('voice', { action: 'file', name: file.name, data: await readAsBase64(file) })
        if (!heard.ok) problem = problem || heard.error
        else {
          const box = $('ask')
          box.value = [box.value.trim(), heard.text].filter(Boolean).join(' ')
          box.dispatchEvent(new Event('input'))
        }
        continue
      }
      if (!ATTACH_TYPE.test(file.type) && !ATTACH_NAME.test(file.name)) {
        problem = problem || t('attachment_type', { name: file.name })
        continue
      }
      if (file.size > MAX_ATTACH_BYTES) {
        problem = problem || t('attachment_size', { name: file.name })
        continue
      }
      const data = await readAsBase64(file)
      state.attachments.push({ name: file.name, data })
    }
    renderAttachments()
    if (problem) return sendError(problem)
    state.sendError = ''
  }

  // A CSV or Excel file shows its first rows as a table; the page asks Anka for them once per file.
  const previewOf = (file) => {
    if (!/\.(csv|xlsx)$/i.test(file.name)) return null
    if (!file.preview) {
      file.preview = { ok: true, rows: [], pending: true }
      call('preview_table', { name: file.name, data: file.data }).then((answer) => {
        file.preview = answer.ok ? { ok: true, rows: answer.rows || [], note: answer.note || '' } : { ok: false, error: answer.error || '' }
        renderAttachments()
      })
    }
    if (file.preview.pending) return null
    if (!file.preview.ok) return node('p', { class: 'note', text: file.preview.error })
    const rows = file.preview.rows
    if (!rows.length) return null
    const table = node('table', { class: 'answer-table' }, ...rows.map((row, index) =>
      node('tr', {}, ...row.map((cell) => node(index === 0 ? 'th' : 'td', { text: cell })))))
    const parts = [node('div', { class: 'table-scroll' }, table)]
    if (file.preview.note) parts.push(node('p', { class: 'note', text: file.preview.note }))
    return node('div', { class: 'table-box' }, ...parts)
  }

  // A Word or PowerPoint file opens as a readable page in a window of its own (the API checks it).
  const previewOffice = async (name, data) => {
    const answer = await call('office_preview', { name, data })
    if (!answer.ok) banner(answer.error || t('office_preview_failed'))
  }

  const renderAttachments = () => {
    const box = $('attachments')
    box.replaceChildren(...state.attachments.map((file, index) => {
      const label = t('attachment_remove', { name: file.name })
      return node('span', { class: 'chip' },
        node('span', { text: file.name }),
        ...(isOffice(file.name) ? [node('button', {
          type: 'button', class: 'btn quiet', text: t('office_preview'),
          onclick: () => previewOffice(file.name, file.data),
        })] : []),
        node('button', {
          type: 'button', class: 'chip-x', 'aria-label': label, title: label, text: '\u00d7',
          onclick: () => {
            state.attachments.splice(index, 1)
            renderAttachments()
          },
        }))
    }))
    for (const file of state.attachments) {
      const shown = previewOf(file)
      if (shown) box.append(shown)
    }
    box.hidden = !state.attachments.length
  }

  // A message goes to the conversation. While Anka works it waits in the box's queue; a question
  // that waits is answered "No" by what is typed, so typing never says yes.
  const flushQueued = () => {
    for (const [id, item] of Object.entries(state.queued)) {
      const log = state.logs[id]
      if (!log || log.running || log.pending.length || !log.root) continue
      delete state.queued[id]
      deliver(log.root, id, item.text, item.files).then((answer) => {
        if (answer.ok) return
        state.queued[id] = item
        sendError(answer.error)
      })
    }
  }

  // One message to a conversation that exists: shown at once, sent to Anka, the answer comes later.
  const deliver = async (root, id, text, files = []) => {
    const log = logOf(id)
    log.root = root
    const message = { type: 'user', text: text || files.map((file) => file.name).join(', ') }
    log.items.push(message)
    log.planReady = false
    log.running = true
    log.turnStarted = Date.now()
    state.scrollEnd = true // What you just wrote shows at the bottom, over the box.
    render()
    const answer = await call('send', { conversation: id, text, attachments: files })
    if (!answer.ok) {
      log.items = log.items.filter((item) => item !== message)
      log.running = false
      render()
      return answer
    }
    if (pointOf(currentRoot()).mark) pointOf(currentRoot()).mark.attach = false
    await refresh(root) // The first request names the conversation.
    render()
    return answer
  }

  // Also used by "Take the other option": the words are sent as a message of their own.
  const sendText = async (text, files = []) => {
    const input = $('ask')
    if ((!text && !files.length) || !state.selected || state.selected.kind !== 'conversation') return
    state.sendError = ''
    let root = state.selected.root
    let id = state.selected.id
    if (!id) {
      const created = await call('new_conversation', { root, copy: whereOf(root) })
      if (!created.ok) {
        await checkTrust(root) // A question about the project's files may be what stopped the job.
        return sendError(created.error)
      }
      id = typeof created.conversation === 'string' ? created.conversation : created.conversation.id
      root = created.root || root
      if (!state.projects.some((entry) => entry.root === root)) {
        state.projects.push({ root, name: created.name || root, ...(created.copy_of ? { copy_of: created.copy_of } : {}) })
      }
      state.selected = { kind: 'conversation', root, id }
      if (state.draftModel) {
        const picked = await call('set_model', { conversation: id, model: state.draftModel })
        if (!picked.ok) return sendError(picked.error)
        state.draftModel = ''
      }
      await refresh(root)
      // The mode was chosen before there was a conversation; without it nothing may start.
      const mode = state.modes[''] || 'ask'
      const set = await call('set_mode', { conversation: id, mode })
      if (!set.ok) return sendError(set.error)
      state.modes[id] = mode
    }
    const log = logOf(id)
    log.root = root
    const pending = log.pending[0]
    if (pending && text) {
      const reject = pending.options.find((option) => /^reject/.test(option.kind || ''))
      if (!reject) return sendError(t('choose_above'))
      const answer = await call('answer', { request: pending.request, option: reject.id })
      if (!answer.ok) return sendError(answer.error)
      for (const item of Object.values(state.logs)) {
        item.pending = item.pending.filter((other) => other.request !== pending.request)
      }
    }
    if (input.value.trim() === text) input.value = ''
    fitBox(input)
    if (log.running) {
      // Anka takes a message during its work: a stop word stops it, a question is answered at its
      // next step, the rest goes into the request. Only a message it refuses waits here, as before.
      const message = { type: 'user', text: text || files.map((file) => file.name).join(', ') }
      log.items.push(message)
      state.scrollEnd = true
      render()
      const taken = await call('send', { conversation: id, text, attachments: files })
      if (taken.ok) return render()
      log.items = log.items.filter((item) => item !== message)
      const item = state.queued[id] || { text: '', files: [] }
      state.queued[id] = {
        text: [item.text, text].filter(Boolean).join('\n\n'),
        files: item.files.concat(files),
      }
      return render()
    }
    const answer = await deliver(root, id, text, files)
    if (!answer.ok) {
      if (!input.value) input.value = text
      await checkTrust(root)
      return sendError(answer.error)
    }
  }

  // Whether a project's own files (instructions, skills, agents, commands) count: asked once.
  const checkTrust = async (root) => {
    const answer = await call('trust_state', { root })
    if (!answer.ok) return sendError(answer.error)
    state.trust[root] = { question: answer.question, declined: answer.declined, shown: null }
    render()
  }

  const showTrust = async (root) => {
    const answer = await call('trust_shown', { root })
    if (!answer.ok) return sendError(answer.error)
    state.trust[root].shown = answer.shown
    render()
  }

  const answerTrust = async (root, yes) => {
    const answer = await call('trust_answer', { root, yes })
    if (!answer.ok) return sendError(answer.error)
    state.trust[root] = { question: null, declined: !yes, shown: null }
    state.sendError = ''
    render()
  }

  // The names and the texts of the files are data: they are shown as text, never as markup.
  const trustCard = (root, trust) => {
    const names = trust.question.names.join(', ')
    return node(
      'section',
      { class: 'card', role: 'alertdialog', tabindex: '-1', 'aria-labelledby': 'trust-title' },
      node(
        'div',
        { class: 'card-head' },
        node(
          'div',
          { class: 'card-text' },
          node('h2', { id: 'trust-title', text: trust.question.changed ? t('trust_changed', { list: names }) : t('trust_new', { list: names }) }),
        ),
      ),
      trust.shown
        ? node(
            'div',
            { class: 'trust-shown' },
            trust.shown.map((item) =>
              node('div', { class: 'trust-file' }, node('strong', { text: item.label }), node('pre', { text: item.text })),
            ),
          )
        : null,
      node(
        'div',
        { class: 'buttons' },
        node('button', { type: 'button', class: 'btn', text: t('trust_show'), onclick: () => showTrust(root) }),
        node('button', { type: 'button', class: 'btn primary', text: t('trust_yes'), onclick: () => answerTrust(root, true) }),
        node('button', { type: 'button', class: 'btn', text: t('trust_no'), onclick: () => answerTrust(root, false) }),
      ),
    )
  }

  const trustOff = (root) =>
    node(
      'p',
      { class: 'trust-off' },
      node('span', { text: t('trust_off') }),
      ' ',
      node('button', { type: 'button', class: 'btn link', text: t('trust_use'), onclick: () => answerTrust(root, true) }),
    )

  // The model of this conversation, as /model chooses it. Names and groups only.
  const modelKey = () => (state.selected && state.selected.id) || ''
  const currentModel = () => {
    const key = modelKey()
    return key ? (state.models[key] || {}).current || '' : state.draftModel
  }

  const openModels = async () => {
    const key = modelKey()
    const answer = await call('models', key ? { conversation: key } : {})
    if (!answer.ok) return sendError(answer.error)
    if (key) state.models[key] = { current: answer.current }
    state.modelList = answer.models
    state.modelNone = answer.no_model || []
    state.modelSetup = answer.setup && answer.setup.providers ? answer.setup : null
    state.modelFilter = ''
    state.modelOpenFor = key
    openSheet('models', $('more-button'))
    $('model-search').value = ''
    $('model-search').focus()
  }

  const closeModels = () => closeSheet()

  const chooseModel = async (model) => {
    const key = modelKey()
    if (key) {
      const answer = await call('set_model', { conversation: key, model })
      if (!answer.ok) return sendError(answer.error)
      state.models[key] = { current: model }
    } else {
      state.draftModel = model
    }
    closeSheet(false)
    $('ask').focus()
  }

  const shownModels = () => {
    const filter = state.modelFilter.trim().toLowerCase()
    return state.modelList.filter((item) => item.id.toLowerCase().includes(filter))
  }

  const groupLabel = (group) => {
    if (group === 'free') return t('model_group_free')
    if (group === 'local') return t('model_group_local')
    if (group === 'own') return t('model_group_own')
    return t('model_group_paid')
  }

  // With no model ready: one free way in the browser, a key typed here, or a model on this computer.
  // Nothing goes to any company before one of them is pressed.
  const setupDone = async (answer) => {
    state.setupBusy = ''
    if (!answer.ok) {
      state.setupError = answer.error
      return drawModels()
    }
    state.setupError = ''
    state.setupWay = ''
    state.modelList = answer.models || []
    state.modelSetup = state.modelList.length ? null : state.modelSetup
    drawModels()
    if (state.modelList.length) $('model-search').focus()
  }
  const setupBrowser = async () => {
    state.setupBusy = 'browser'
    state.setupError = ''
    drawModels()
    setupDone(await call('model_setup_openrouter', {}))
  }
  const setupKey = async (provider, key, free) => {
    state.setupBusy = 'key'
    state.setupError = ''
    drawModels()
    setupDone(await call('model_setup_key', { provider, key, free }))
  }
  const setupAgain = async () => {
    const answer = await call('models', modelKey() ? { conversation: modelKey() } : {})
    if (!answer.ok) return sendError(answer.error)
    state.modelList = answer.models
    state.modelSetup = answer.setup && answer.setup.providers ? answer.setup : null
    if (!state.modelList.length) state.setupError = t('setup_still_none')
    drawModels()
  }
  const drawSetup = () => {
    const box = $('model-setup')
    const setup = state.modelSetup
    box.hidden = !setup || state.modelList.length > 0
    $('model-search').hidden = !box.hidden
    if (box.hidden) return box.replaceChildren()
    const busy = state.setupBusy
    const way = (name, title, line, onclick, primary) =>
      node(
        'button',
        { type: 'button', class: 'setup-way' + (primary ? ' primary' : ''), disabled: busy ? 'disabled' : null, onclick },
        node('span', { class: 'n', text: title }),
        node('span', { class: 's', text: line }),
      )
    const parts = [
      node('p', { class: 'setup-title', text: t('setup_title') }),
      busy === 'browser'
        ? node('p', { class: 'setup-wait', role: 'status', text: t('setup_waiting') })
        : way('free', t('setup_free'), t('setup_free_line'), setupBrowser, true),
      way('key', t('setup_key'), t('setup_key_line'), () => {
        state.setupWay = state.setupWay === 'key' ? '' : 'key'
        drawModels()
        if (state.setupWay === 'key') $('setup-key').focus()
      }),
    ]
    if (state.setupWay === 'key') {
      const providers = setup.providers
      const chosen = providers.find((item) => item.id === state.setupProvider) || providers[0]
      const select = node(
        'select',
        { id: 'setup-provider', 'aria-label': t('setup_provider') },
        ...providers.map((item) =>
          node('option', { value: item.id, text: item.name, selected: item.id === chosen.id ? 'selected' : null }),
        ),
      )
      select.addEventListener('change', () => {
        state.setupProvider = select.value
        drawModels()
      })
      const input = node('input', {
        type: 'password',
        id: 'setup-key',
        autocomplete: 'off',
        spellcheck: 'false',
        'aria-label': t('setup_key_box'),
        placeholder: t('setup_key_box'),
      })
      const tick = chosen.free ? node('input', { type: 'checkbox', id: 'setup-free' }) : null
      const save = () => {
        if (input.value.trim()) setupKey(chosen.id, input.value.trim(), tick ? tick.checked : false)
      }
      input.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') save()
      })
      parts.push(
        node(
          'div',
          { class: 'setup-form' },
          select,
          input,
          tick ? node('label', { class: 'setup-tick' }, tick, node('span', { text: chosen.free })) : null,
          node('button', { type: 'button', class: 'btn primary', disabled: busy ? 'disabled' : null, text: t('setup_save'), onclick: save }),
        ),
      )
    }
    parts.push(
      way('local', t('setup_local'), t('setup_local_line'), () => {
        state.setupWay = state.setupWay === 'local' ? '' : 'local'
        drawModels()
      }),
    )
    if (state.setupWay === 'local') {
      parts.push(
        node(
          'div',
          { class: 'setup-form' },
          node('p', { class: 'setup-how', text: t('setup_local_how') }),
          node('button', { type: 'button', class: 'btn', text: t('setup_again'), onclick: setupAgain }),
        ),
      )
    }
    if (state.setupError) parts.push(node('p', { class: 'error', role: 'alert', text: state.setupError }))
    box.replaceChildren(...parts.filter(Boolean))
  }

  const drawModels = () => {
    drawSetup()
    const current = currentModel()
    const shown = shownModels()
    $('model-items').replaceChildren(...shown.map((item) =>
      node(
        'li',
        {},
        node(
          'button',
          {
            type: 'button',
            class: 'model-item',
            role: 'option',
            'aria-selected': item.id === current ? 'true' : 'false',
            onclick: () => chooseModel(item.id),
          },
          node('span', { text: item.id }),
          node('span', { class: 'model-group', text: groupLabel(item.group) }),
        ),
      ),
    ))
    const empty = $('model-empty')
    empty.hidden = shown.length > 0 || !$('model-setup').hidden
    empty.textContent = state.modelList.length
      ? t('model_none')
      : state.modelNone && state.modelNone.length
        ? state.modelNone.join(' ')
        : t('model_empty')
    renderRow()
    // A sheet of another conversation's models is closed: its choice would go to the wrong one.
    if (state.sheet === 'models' && state.modelOpenFor !== modelKey()) state.sheet = ''
  }

  const stop = async () => {
    const id = state.selected && state.selected.id
    if (!id) return
    const answer = await call('stop', { conversation: id })
    if (!answer.ok) sendError(answer.error)
  }

  // The mode of the conversation in view; before a conversation exists, the mode chosen for the new one.
  const modeNow = () => state.modes[modelKey()] || state.modes[''] || 'ask'
  // The words of each mode, with the keys written out so that every text can be found by its key.
  const MODE_WORDS = {
    ask: () => ({ name: t('mode_ask'), short: t('mode_ask_short'), line: t('mode_ask_line') }),
    auto: () => ({ name: t('mode_auto'), short: t('mode_auto_short'), line: t('mode_auto_line') }),
    plan: () => ({ name: t('mode_plan'), short: t('mode_plan_short'), line: t('mode_plan_line') }),
  }
  const setMode = async (mode) => {
    const id = modelKey()
    if (!id) {
      state.modes[''] = mode
      return render()
    }
    const answer = await call('set_mode', { conversation: id, mode })
    if (answer.ok) state.modes[id] = mode
    else sendError(answer.error)
    render()
  }

  const undo = async () => {
    const root = currentRoot()
    const answer = await call('undo', { root })
    state.undoError = answer.ok ? '' : answer.error
    if (answer.ok) await refresh(root)
    render()
  }

  // A page a model made in an answer is a line to open it in a window of its own, and its code on
  // demand: the page itself is never put into this page (see view_window.py).
  const ANSWER_PAGE = /^```anka-page[ \t]*\n([\s\S]*?)^```[ \t]*$/gm
  const splitPages = (text) => {
    const parts = []
    let last = 0
    for (const match of text.matchAll(ANSWER_PAGE)) {
      parts.push({ text: text.slice(last, match.index) })
      parts.push({ page: match[1].replace(/\n+$/, '') })
      last = match.index + match[0].length
    }
    parts.push({ text: text.slice(last) })
    return parts
  }
  // The pages on screen: each checks its files again when the window gets the focus.
  const pageChecks = new Set()
  window.addEventListener('focus', () => {
    for (const check of [...pageChecks]) check()
  })

  const pageLine = (html) => {
    const owner = pageLog
    const note = node('p', { class: 'info' })
    const changed = node('p', { class: 'info', hidden: true })
    const again = node('button', {
      type: 'button',
      class: 'btn',
      hidden: true,
      text: t('page_draw_again'),
      onclick: () => {
        if (owner && owner.id) deliver(owner.root, owner.id, t('page_draw_again_request', { files: again.dataset.files }))
      },
    })
    const card = node('div', { class: 'answer-page' }, changed, again)
    const check = async () => {
      if (!card.isConnected) return pageChecks.delete(check)
      const answer = await call('page_changed', { html })
      const files = answer.ok && Array.isArray(answer.changed) ? answer.changed : []
      changed.hidden = again.hidden = files.length === 0
      changed.textContent = files.length ? t('page_data_changed') : ''
      again.dataset.files = files.join(', ')
    }
    pageChecks.add(check)
    check()
    const code = node('pre', { class: 'answer-page-code', hidden: true }, node('code', { text: html }))
    const open = node('button', {
      type: 'button',
      class: 'btn',
      text: t('answer_page_open'),
      onclick: async () => {
        const answer = await call('open_answer_page', { html })
        note.textContent = answer.ok ? '' : answer.error
      },
    })
    const show = node('button', {
      type: 'button',
      class: 'link',
      text: t('answer_page_code'),
      'aria-expanded': 'false',
      onclick: () => {
        code.hidden = !code.hidden
        show.setAttribute('aria-expanded', String(!code.hidden))
      },
    })
    card.prepend(node('p', { class: 'muted' }, t('answer_page_here'), ' ', open, ' ', show), note, code)
    return card
  }

  const renderMarkdown = (target, text, onLink) => {
    for (const part of splitPages(text)) {
      if (part.page === undefined) renderText(target, part.text, onLink)
      else target.append(pageLine(part.page))
    }
  }
  const renderText = (target, text, onLink) => {
    const make = (tag, content) => {
      const element = document.createElement(tag)
      if (content !== undefined) element.textContent = content
      return element
    }
    const fill = (element, parts) => {
      for (const part of parts) {
        if (part.type === 'text') element.append(part.text)
        else if (part.type === 'code') element.append(make('code', part.text))
        else if (part.type === 'bold') element.append(fill(make('strong'), part.parts))
        else {
          const link = make('button', part.text)
          link.className = 'link'
          link.type = 'button'
          link.title = part.url // The text can claim to lead elsewhere.
          link.addEventListener('click', () => onLink(part.url))
          element.append(link)
        }
      }
      return element
    }
    // The table with its copy buttons; the table scrolls sideways inside its own box.
    const tableBox = (rows) => {
      const box = make('div')
      box.className = 'table-box'
      const bar = make('div')
      bar.className = 'table-bar'
      bar.append(
        Object.assign(make('button', t('table_copy_csv')), { type: 'button', className: 'btn', onclick: () => copyText(tableCsv(rows)) }),
        Object.assign(make('button', t('table_copy_md')), { type: 'button', className: 'btn', onclick: () => copyText(tableMarkdown(rows)) }),
      )
      const scroll = make('div')
      scroll.className = 'table-scroll'
      const table = make('table')
      table.className = 'answer-table'
      rows.forEach((row, index) => {
        const tr = make('tr')
        for (const cell of row) tr.append(fill(make(index === 0 ? 'th' : 'td'), parseInline(cell)))
        table.append(tr)
      })
      scroll.append(table)
      box.append(bar, scroll)
      return box
    }
    for (const block of parseMarkdown(text)) {
      if (block.type === 'code') {
        const pre = make('pre')
        pre.append(make('code', block.text))
        target.append(pre)
      } else if (block.type === 'chart') {
        target.append(chartFigure(block.text))
      } else if (block.type === 'table') {
        target.append(tableBox(block.rows))
      } else if (block.type === 'heading') {
        target.append(fill(make('p'), block.parts))
      } else if (block.type === 'list') {
        const list = make(block.items[0].number === null ? 'ul' : 'ol')
        for (const { number, parts } of block.items) {
          const item = fill(make('li'), parts)
          if (number !== null) item.value = number
          list.append(item)
        }
        target.append(list)
      } else target.append(fill(make('p'), block.parts))
    }
  }

  // A small part of Markdown for text that nobody vouches for: whatever is not known stays text.
  const INLINE =
    /`([^`\n]{1,1000})`|\*\*([^*\n]{1,1000})\*\*|\[([^[\]\n]{1,500})\]\((https?:\/\/[^\s()]{1,1500})\)|(https?:\/\/[^\s<>"'`()[\]*]{1,1500})/gi

  const parseInline = (text, inBold = false) => {
    const parts = []
    let done = 0
    const plain = (end) => end > done && parts.push({ type: 'text', text: text.slice(done, end) })
    for (const match of text.matchAll(INLINE)) {
      const [all, code, bold, label, target, bare] = match
      if (bold !== undefined && inBold) continue
      plain(match.index)
      done = match.index + all.length
      if (code !== undefined) parts.push({ type: 'code', text: code })
      else if (bold !== undefined) parts.push({ type: 'bold', parts: parseInline(bold, true) })
      else if (label !== undefined) parts.push({ type: 'link', text: label, url: target })
      else {
        const url = bare.replace(/[.,;:!?]+$/, '')
        parts.push({ type: 'link', text: url, url })
        done -= bare.length - url.length
      }
    }
    plain(text.length)
    return parts
  }

  // Charts are SVG made here from checked numbers; labels and title are text, never markup.
  const CHART = { bars: 20, label: 30, title: 80, number: 1e12 }
  const checkedChart = (source) => {
    let data
    try {
      data = JSON.parse(source)
    } catch (error) {
      return null
    }
    if (!data || typeof data !== 'object' || Array.isArray(data)) return null
    const { labels, values, title = '' } = data
    if (!Array.isArray(labels) || !Array.isArray(values) || labels.length !== values.length) return null
    if (labels.length < 1 || labels.length > CHART.bars) return null
    if (typeof title !== 'string' || title.length > CHART.title) return null
    const numbers = values.every((value) => typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= CHART.number)
    const names = labels.every((label) => typeof label === 'string')
    if (!numbers || !names) return null
    const oneLine = (text) => text.replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ').trim()
    return {
      title: oneLine(title),
      labels: labels.map((label) => oneLine(label).slice(0, CHART.label)),
      values,
    }
  }
  const chartFigure = (source) => {
    const data = checkedChart(source)
    if (!data) return node('pre', {}, node('code', { text: source }))
    const max = Math.max(...data.values, 1)
    const row = 26
    const left = 170
    const width = 300
    const top = data.title ? 28 : 6
    const height = top + data.labels.length * row + 6
    const svgNs = $('mascot').content.firstElementChild.namespaceURI // The SVG namespace of the page's own mascot.
    const svg = document.createElementNS(svgNs, 'svg')
    svg.setAttribute('viewBox', `0 0 ${left + width + 70} ${height}`)
    svg.setAttribute('aria-hidden', 'true') // The table below carries the same numbers.
    svg.setAttribute('focusable', 'false')
    const text = (x, y, value, anchor = 'start') => {
      const item = document.createElementNS(svgNs, 'text')
      item.setAttribute('x', x)
      item.setAttribute('y', y)
      item.setAttribute('text-anchor', anchor)
      item.setAttribute('dominant-baseline', 'middle')
      item.style.fill = 'var(--ink)'
      item.style.fontSize = '12px'
      item.textContent = value
      return item
    }
    if (data.title) svg.append(text(0, 12, data.title))
    data.labels.forEach((label, index) => {
      const y = top + index * row
      const size = Math.max(0, (data.values[index] / max) * width)
      const bar = document.createElementNS(svgNs, 'rect')
      bar.setAttribute('x', left)
      bar.setAttribute('y', y + 5)
      bar.setAttribute('width', size.toFixed(2))
      bar.setAttribute('height', 14)
      bar.setAttribute('rx', 2)
      bar.style.fill = 'var(--link)'
      svg.append(text(left - 8, y + row / 2, label, 'end'), bar, text(left + size + 6, y + row / 2, String(data.values[index])))
    })
    const body = data.labels.map((label, index) =>
      node('tr', {}, node('th', { scope: 'row', text: label }), node('td', { text: String(data.values[index]) }))
    )
    const table = node(
      'table',
      { class: 'chart-table' },
      node('caption', { text: data.title || t('chart_default') }),
      node('thead', {}, node('tr', {}, node('th', { scope: 'col', text: t('chart_item') }), node('th', { scope: 'col', text: t('chart_value') }))),
      node('tbody', {}, ...body)
    )
    return node('figure', { class: 'chart' }, svg, table)
  }

  const MAX_TABLE_ROWS = 2000
  const TABLE_SEPARATOR = /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)*\|?\s*$/
  // The cells of a pipe row; a backslash before a bar keeps the bar inside the cell.
  const splitRow = (line) => {
    let body = line.trim()
    if (body.startsWith('|')) body = body.slice(1)
    if (body.endsWith('|') && !body.endsWith('\\|')) body = body.slice(0, -1)
    return body.split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, '|'))
  }
  const parseMarkdown = (text) => {
    const blocks = []
    const lines = String(text).split(/\r?\n/)
    const last = () => blocks[blocks.length - 1]
    let open = false
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i]
      const fence = line.match(/^ {0,12}(`{3,}|~{3,})/)
      if (fence) {
        const code = []
        const info = line.trim().slice(fence[1].length).trim().toLowerCase()
        const isEnd = (one) => one.trim().startsWith(fence[1]) && !one.trim().slice(3).match(/[^`~]/)
        while (++i < lines.length && !isEnd(lines[i])) code.push(lines[i])
        // A chart is drawn from its numbers; anything else that does not check stays code.
        blocks.push(info === 'chart' ? { type: 'chart', text: code.join('\n') } : { type: 'code', text: code.join('\n') })
        open = false
        continue
      }
      if (line.trim().startsWith('|') && lines[i + 1] !== undefined && TABLE_SEPARATOR.test(lines[i + 1])) {
        // A pipe table is a table of its own, with its own copy buttons, not code.
        const rows = [splitRow(line)]
        i += 2
        while (i < lines.length && lines[i].trim().startsWith('|') && rows.length < MAX_TABLE_ROWS) rows.push(splitRow(lines[i++]))
        i--
        blocks.push({ type: 'table', rows })
        open = false
        continue
      }
      if (!line.trim()) {
        open = false
        continue
      }
      const heading = line.match(/^(#{1,6}) (.*)$/)
      const item = line.match(/^( {0,12})(?:[-*+]|(\d{1,6})[.)]) (.*)$/)
      if (heading) {
        blocks.push({ type: 'heading', level: heading[1].length, source: heading[2] })
        open = false
      } else if (item) {
        const [, , number, rest] = item
        if (last()?.type !== 'list') blocks.push({ type: 'list', items: [] })
        last().items.push({ number: number ? Number(number) : null, source: rest })
        open = true
      } else if (open && last().type === 'list') {
        last().items[last().items.length - 1].source += `\n${line.trim()}`
      } else if (open && last().type === 'text') last().source += `\n${line}`
      else if (line.startsWith('|')) {
        if (!open || last().type !== 'code') blocks.push({ type: 'code', text: line })
        else last().text += `\n${line}`
        open = true
      } else {
        blocks.push({ type: 'text', source: line })
        open = true
      }
    }
    const finish = ({ source, ...rest }) => (source === undefined ? rest : { ...rest, parts: parseInline(source) })
    return blocks.map((block) =>
      block.type === 'list' ? { type: 'list', items: block.items.map(finish) } : finish(block),
    )
  }

  const tableCsv = (rows) =>
    rows.map((row) => row.map((cell) => (/[",\n]/.test(cell) ? `"${cell.replace(/"/g, '""')}"` : cell)).join(',')).join('\n')
  const tableMarkdown = (rows) => {
    const line = (row) => `| ${row.map((cell) => cell.replace(/\|/g, '\\|')).join(' | ')} |`
    return [line(rows[0]), `|${rows[0].map(() => ' --- ').join('|')}|`, ...rows.slice(1).map(line)].join('\n')
  }
  // The split: a second copy of this page beside the first, for another conversation. Each copy keeps
  // its own box and scroll; the engine's events for the pane's conversation are handed on by this page,
  // and two copies never show the same conversation.
  const SHARED_EVENTS = ['changed', 'projects']
  const paneFrame = () => document.querySelector('iframe.pane')
  const paneSync = (events) => {
    const frame = paneFrame()
    if (!frame || !frame.contentWindow || !frame.contentWindow.__paneNow) return
    const now = frame.contentWindow.__paneNow()
    for (const event of events) {
      if (SHARED_EVENTS.includes(event.type) || (event.conversation && event.conversation === now)) {
        frame.contentWindow.__paneHandle(event)
      }
    }
  }
  const paneOther = (selected) => {
    const found = (project(selected.root).conversations || []).find((conversation) => conversation.id !== selected.id)
    return found ? { kind: 'conversation', root: selected.root, id: found.id } : null
  }
  // With no other conversation open, the newest saved one of this project is shown beside this one.
  const paneSaved = async (selected) => {
    const root = mainOf(selected.root)
    const answer = await call('find_conversations', { root, search: '' })
    const found = ((answer.ok && answer.conversations) || []).find((item) => item.id !== selected.id)
    return found ? { kind: 'conversation', root, id: found.id } : null
  }
  // The pane gets the window's own record of the conversation, so that its turns are there at once;
  // an earlier conversation that the window has not loaded is opened by the pane itself.
  const paneSelect = (selection) => {
    const frame = paneFrame()
    if (!frame) return
    const log = state.logs[selection.id]
    frame.contentWindow.__paneSelect(selection.root, selection.id, log ? structuredClone(log) : null)
  }
  const paneFocus = (inside) => {
    const app = $('panes')
    app.classList.toggle('pane-focus', Boolean(inside) && paneFrame() !== null)
    markAlone()
  }
  // Alone at a narrow width the pane has its own bar and no "…" of the window beside it.
  const markAlone = () => {
    const frame = paneFrame()
    const doc = frame && frame.contentDocument
    if (doc) doc.documentElement.classList.toggle('alone', $('panes').classList.contains('pane-focus') && window.matchMedia('(max-width: 899px)').matches)
  }
  window.addEventListener('resize', markAlone)
  // While split, the window's own pill sits in its copy, at the right edge of its half, not in the header.
  const copyPill = (inside) => {
    const pill = $('changes-pill')
    if (inside) {
      let head = document.querySelector('.copy-head')
      if (!head) {
        head = node('div', { class: 'copy-head' })
        $('work').prepend(head)
      }
      head.append(pill)
    } else {
      document.querySelector('.bar-end').prepend(pill)
      document.querySelector('.copy-head')?.remove()
    }
  }
  const closePane = () => {
    const frame = paneFrame()
    if (frame) frame.remove()
    copyPill(false)
    $('panes').classList.remove('split', 'pane-focus')
    paneFocus(false)
  }
  const openPane = async () => {
    if (paneFrame() || !state.selected || state.selected.kind !== 'conversation') return
    const other = paneOther(state.selected) || (await paneSaved(state.selected))
    if (!other) {
      banner(t('pane_none'))
      return
    }
    // The pane is a srcdoc, which must also pass this page's policy: it takes this page's nonce.
    const nonce = (document.querySelector('style[nonce]') || {}).nonce || ''
    const answer = await call('pane_page', { nonce })
    if (!answer.ok || !answer.html) return
    const frame = node('iframe', { class: 'pane', name: 'anka-pane', title: t('pane_title') })
    frame.addEventListener('load', () => paneSelect(other))
    frame.srcdoc = answer.html
    $('panes').append(frame)
    $('panes').classList.add('split')
    copyPill(true)
    paneFocus(false)
  }
  const togglePane = () => (paneFrame() ? closePane() : openPane())
  // The window's own selection took the pane's conversation: the pane takes the one before it.
  const paneFollow = () => {
    const frame = paneFrame()
    if (!frame || !state.selected || !frame.contentWindow || !frame.contentWindow.__paneNow) return
    if (frame.contentWindow.__paneNow() !== state.selected.id) return
    const other = paneOther(state.selected)
    if (other) paneSelect(other)
    else closePane()
  }
  // Ctrl+Alt+\ moves the focus between the two copies, which matters below 900 px where one shows.
  const paneSwap = () => {
    const frame = paneFrame()
    if (!frame) return
    const toPane = !$('panes').classList.contains('pane-focus')
    paneFocus(toPane)
    if (toPane) frame.contentWindow.focus()
    else $('ask').focus()
  }
  window.__ankaSwap = paneSwap
  document.addEventListener('keydown', (event) => {
    if (event.key === '\\' && (event.metaKey || event.ctrlKey) && event.altKey) {
      event.preventDefault()
      if (inPane) window.parent.__ankaSwap()
      else paneSwap()
      return
    }
    if (event.key !== '\\' || !(event.metaKey || event.ctrlKey) || event.altKey) return
    event.preventDefault()
    if (inPane) window.parent.__ankaSplit()
    else togglePane()
  })
  $('work').addEventListener('pointerdown', () => paneFocus(false))
  if (!inPane) window.__ankaSplit = togglePane
  window.__paneFocus = paneFocus
  if (inPane) {
    document.documentElement.classList.add('in-pane')
    window.__paneNow = () => (state.selected && state.selected.id) || ''
    window.__paneHandle = (event) => applyEvents([event])
    window.__paneSelect = (root, id, log) => {
      paneWanted = { kind: 'conversation', root, id }
      if (log && !state.logs[id]) state.logs[id] = log
      if (!state.projects.length) return
      state.selected = paneWanted
      refresh(root).then(() => {
        const known = (project(root).conversations || []).some((item) => item.id === id)
        if (!known && !state.logs[id]) openStored(root, { id, title: '' })
        else render()
      })
    }
    window.addEventListener('focus', () => window.parent.__paneFocus(true))
    $('work').addEventListener('pointerdown', () => window.parent.__paneFocus(true))
  }
  // The menu closes when the window is split, so that the two conversations are what is seen.
  $('split-item').addEventListener('click', () => { closePop(false); togglePane() })

  const boot = async () => {
    placeViews()
    WIDE.addEventListener('change', () => {
      placeViews()
      if (docked() && state.pop === 'list') state.pop = ''
      render()
    })
    const ready = await Promise.race([bridge(), pause(8000).then(() => false)])
    if (!ready) {
      banner(t('no_bridge'))
      return
    }
    const answer = await call('start')
    if (!answer.ok) {
      banner(answer.error)
      return
    }
    showMic()
    // The company rules' one line, once, when the window starts (an untrusted rules folder says so).
    const rules = await call('company_line')
    if (rules.ok && rules.line) banner(rules.line)
    state.texts = answer.texts || {}
    state.language = answer.language || 'en'
    state.projects = answer.projects || []
    state.appearance = answer.appearance || 'system'
    document.documentElement.lang = state.language
    translate()
    await Promise.all(state.projects.map((entry) => refresh(entry.root)))
    if (inPane) state.selected = paneWanted || (state.projects.length ? firstSelection(state.projects[0].root) : null)
    else if (state.projects.length) state.selected = firstSelection(state.projects[0].root)
    // After the selection: the list is drawn when each folder's saved conversations arrive.
    await Promise.all(state.projects.map((entry) => loadEarlier(entry.root, true)))
    await Promise.all(state.projects.map((entry) => checkTrust(entry.root)))
    const newer = inPane ? { ok: false } : await call('update_state')
    if (newer.ok && newer.newer) {
      showNote(t('update_line'), [
        [t('update_go'), runUpdate],
        [t('update_later'), () => call('update_later')],
      ])
    }
    $('body').replaceChildren()
    render()
    // Named before this copy had its projects: opened now, since a saved one is not loaded yet.
    if (inPane && paneWanted) window.__paneSelect(paneWanted.root, paneWanted.id, null)
    startBoard()
    if (!inPane) pump()
    // The first start, with no model to answer: the ways to get one, before anything is typed.
    if (!inPane) {
      const models = await call('models', {})
      if (models.ok && !(models.models || []).length && models.setup) openModels()
    }
    setInterval(() => {
      for (const element of document.querySelectorAll('[data-since]')) {
        element.textContent = clockOf(Date.now() - Number(element.dataset.since))
      }
    }, 1000)
  }

  $('title-button').addEventListener('click', () => togglePop('list'))
  $('more-button').addEventListener('click', () => togglePop('more'))
  $('changes-pill').addEventListener('click', () =>
    state.sheet === 'changes' ? closeSheet() : openSheet('changes', $('changes-pill')),
  )
  $('sheet-close').addEventListener('click', () => closeSheet())
  $('sheet-back').addEventListener('click', () => openSheet('sessions', $('sheet-back')))
  $('views-toggle').addEventListener('click', (event) => {
    event.stopPropagation()
    const open = $('side-tabs').classList.toggle('open')
    $('views-toggle').setAttribute('aria-expanded', String(open))
  })
  document.addEventListener('click', (event) => {
    if (!$('side-tabs').contains(event.target)) { $('side-tabs').classList.remove('open'); $('views-toggle').setAttribute('aria-expanded', 'false') }
  })
  $('scrim').addEventListener('click', () => closeSheet())
  $('new-job').addEventListener('click', () => {
    if (!state.projects.length) return
    state.pop = ''
    state.planOpen = false
    state.selected = { kind: 'conversation', root: mainOf(currentRoot()), id: null }
    render()
    checkTrust(state.selected.root)
  })
  $('open-folder').addEventListener('click', () => {
    state.pop = ''
    openFolder()
  })
  $('page-item').addEventListener('click', () => openSheet('page', $('more-button')))
  $('overview-item').addEventListener('click', () => openSheet('sessions', $('more-button')))
  $('map-item').addEventListener('click', () => openSheet('map', $('more-button')))
  $('cloud-item').addEventListener('click', () => { refreshCloud(currentRoot()); openSheet('cloud', $('more-button')) })
  $('places-item').addEventListener('click', () => {
    state.placeUi = { ...state.placeUi, list: null, question: '', error: '', sent: '' }
    loadPlaces()
    openSheet('places', $('more-button'))
  })
  $('plugins-item').addEventListener('click', () => openSheet('plugins', $('more-button')))
  $('watch-item').addEventListener('click', () => openSheet('watch', $('more-button')))
  $('model-button').addEventListener('click', () => openModels())
  $('composer').addEventListener('submit', submit)
  $('model-search').addEventListener('input', (event) => {
    state.modelFilter = event.target.value
    drawModels()
  })
  $('model-search').addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeModels()
    if (event.key === 'Enter' && shownModels().length) chooseModel(shownModels()[0].id)
  })
  $('find').addEventListener('input', (event) => {
    state.find.text = event.target.value
    renderNav()
    clearTimeout(state.find.timer)
    state.find.timer = setTimeout(runFind, 200)
  })
  // The first Esc clears the search; the next one closes the list.
  $('find').addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && state.find.text) {
      event.stopPropagation()
      event.target.value = ''
      state.find.text = ''
      renderNav()
      drawFind()
    }
  })
  $('attach-file').addEventListener('change', (event) => {
    addFiles(event.target.files)
    event.target.value = ''
  })
  $('ask').addEventListener('input', () => {
    fitBox($('ask'))
    updateSend()
  })
  $('ask').addEventListener('paste', (event) => {
    const files = event.clipboardData && event.clipboardData.files
    if (files && files.length) {
      event.preventDefault()
      addFiles(files)
    }
  })
  // A file dropped outside the box must not open in the window; only the box takes files.
  window.addEventListener('dragover', (event) => event.preventDefault())
  window.addEventListener('drop', (event) => event.preventDefault())
  $('composer').addEventListener('drop', (event) => {
    if (event.dataTransfer && event.dataTransfer.files.length) addFiles(event.dataTransfer.files)
  })
  $('ask').addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault()
      $('composer').requestSubmit()
    }
  })
  // While the box is empty the button stops the work; with text in it, the button sends.
  $('send').addEventListener('click', (event) => {
    if ($('send').type === 'button') {
      event.preventDefault()
      stop()
    }
  })
  $('mode-button').addEventListener('click', (event) => toggleRowPop('mode', event))
  $('plus-button').addEventListener('click', (event) => toggleRowPop('plus', event))
  // Answers read aloud (the setting decides): a quiet stop sign shows only while one is read; Esc,
  // the sign and a new request stop it.
  const quietStop = $('quiet-stop')
  let readingTimer = 0
  const showReading = (on) => {
    quietStop.hidden = !on
    if (!on && readingTimer) {
      clearInterval(readingTimer)
      readingTimer = 0
    }
  }
  const watchReading = () => {
    if (readingTimer) return
    readingTimer = setInterval(async () => {
      const answer = await call('voice', { action: 'state' })
      if (!answer.ok || !answer.reading) showReading(false)
    }, 1000)
  }
  const speakAnswer = async (text) => {
    if (!text) return
    const answer = await call('voice', { action: 'say', text })
    if (answer.ok && answer.reading) {
      showReading(true)
      watchReading()
    }
  }
  const stopReading = async () => {
    showReading(false)
    await call('voice', { action: 'hush' })
  }
  quietStop.addEventListener('click', stopReading)
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !quietStop.hidden) stopReading()
  })

  // The microphone: shown only where voice input works. A press starts a recording, the next press
  // puts the words in the box; nothing is sent by itself.
  const showMic = async () => {
    const answer = await call('voice', { action: 'state' })
    if (answer.ok && answer.usable) $('mic-button').hidden = false
  }
  $('mic-button').addEventListener('click', async () => {
    const button = $('mic-button')
    button.disabled = true
    const answer = await call('voice', { action: 'toggle' })
    button.disabled = false
    if (!answer.ok) {
      $('send-error').textContent = answer.error
      return
    }
    button.setAttribute('aria-pressed', String(Boolean(answer.recording)))
    if (answer.text) {
      const box = $('ask')
      box.value = [box.value.trim(), answer.text].filter(Boolean).join(' ')
      box.dispatchEvent(new Event('input'))
      box.focus()
    }
  })
  // Shift+Tab goes to the next mode, as the row shows it; the box keeps its other keys.
  $('ask').addEventListener('keydown', (event) => {
    if (event.key !== 'Tab' || !event.shiftKey) return
    event.preventDefault()
    setMode(MODES[(MODES.indexOf(modeNow()) + 1) % MODES.length])
  })
  // The most used settings, in a sheet; the settings file opens from a button in it.
  const openSettings = async (from) => {
    openSheet('settings', from)
    await loadSettings()
    render()
  }
  $('settings-item').addEventListener('click', () => openSettings($('more-button')))
  $('side-settings').addEventListener('click', () => togglePop('more'))
  $('chat-button').addEventListener('click', () => { togglePane(); render() })
  $('strip-changes').addEventListener('click', () =>
    state.sheet === 'changes' ? closeSheet() : openSheet('changes', $('strip-changes')),
  )
  $('left-toggle').addEventListener('click', () => setSide('left', sideOff('left')))
  $('right-toggle').addEventListener('click', () => {
    setSide('right', sideOff('right'))
    if (!sideOff('right') && !state.sheet) state.sheet = 'sessions'
    render()
  })
  $('chat-split').addEventListener('click', () => { closePop(false); togglePane() })
  $('chat-changes').addEventListener('click', () => openSheet('changes', $('chat-button')))
  // Focus rings show for the keyboard only: a pointer press turns them off.
  document.addEventListener('keydown', () => document.documentElement.classList.add('keys'), true)
  document.addEventListener('pointerdown', () => document.documentElement.classList.remove('keys'), true)
  for (const button of document.querySelectorAll('[data-look]')) {
    button.addEventListener('click', () => setLook(button.dataset.look))
  }
  for (const button of document.querySelectorAll('[data-theme]')) {
    button.addEventListener('click', () => setTheme(button.dataset.theme))
  }
  renderTheme()
  $('undo').addEventListener('click', undo)
  document.addEventListener('keydown', (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault()
      togglePop('list')
    } else if (event.key === 'Escape') {
      if (state.sheet) closeSheet()
      else if (state.convMenu) closeConvMenu()
      else if (state.pop) closePop()
      else if (state.rowPop) closeRowPop()
    } else if (event.key === 'Tab' && state.sheet && !docked()) {
      keepFocusInSheet(event)
    }
  })
  document.addEventListener('pointerdown', (event) => {
    if (state.rowPop && event.target.closest && !event.target.closest('#row-pop, #plus-button, #mode-button')) closeRowPop(false)
    if (state.convMenu && event.target.closest && !event.target.closest('.row-menu, .row-more')) closeConvMenu(false)
    if (!state.pop || !event.target.closest) return
    if (event.target.closest('#list-pop, #more-pop, #chat-pop, #title-button, #more-button, #side-settings, #chat-button')) return
    closePop(false)
  })

  boot()
})()
