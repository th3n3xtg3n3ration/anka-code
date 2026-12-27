// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// The page of Anka Desktop. Anka answers only through window.pywebview.api.call(name, args).
// Every text comes from start().texts; every value is written with textContent, never as markup.
// A link from an answer never opens in this window: it goes through open_link.
(() => {
  'use strict'

  const state = {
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
    sheet: '', // '', 'changes', 'page' or 'models': the sheet over the page
    pop: '', // '', 'list' or 'more': the popover under the bar
    back: null, // what gets the keyboard back when the sheet closes
    queued: {}, // conversation id -> {text, files}: written while Anka works, sent when it is done
    planOpen: false, // the plan card of a new job is shown
    appearance: 'system', // 'system', 'dark' or 'light': the user's own setting
    answering: {}, // conversation -> the model that really answers its last turn
    modelInfo: {}, // conversation -> what the window knows of its models (default, vision)
    rowPop: '', // '', 'plus' or 'mode': the small menu over the row under the text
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
  const money = (value) =>
    new Intl.NumberFormat(state.language, {
      style: 'currency',
      currency: 'USD',
      currencyDisplay: 'narrowSymbol',
    }).format(value)
  const pause = (ms) => new Promise((done) => setTimeout(done, ms))

  const call = async (name, args = {}) => {
    try {
      const answer = await window.pywebview.api.call(name, args)
      if (answer && typeof answer === 'object') return answer
    } catch (error) {
      // The window did not answer; the plain text below says so.
    }
    return { ok: false, error: t('no_answer') }
  }

  const bridge = () =>
    new Promise((resolve) => {
      if (window.pywebview && window.pywebview.api) resolve(true)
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

  const logOf = (id) => {
    state.logs[id] ||= { items: [], plan: [], pending: [], running: false, root: '' }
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
      for (const event of answer.events || []) handle(event)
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
  const rowTitle = (row) => (row.spec ? row.spec.title : row.conversation.title || t('untitled'))
  const listRows = () => {
    const rows = []
    for (const entry of state.projects.filter((item) => !item.copy_of)) {
      for (const conversation of project(entry.root).conversations || []) {
        rows.push({ root: entry.root, name: entry.name, conversation, copy: '' })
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
      if (row.spec) return 2
      if (isWaiting(row.conversation)) return 0
      return isRunning(row.conversation) ? 1 : 2
    }
    return rows.sort((first, second) => rank(first) - rank(second))
  }

  const listRow = (row) => {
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
      : () => {
          state.selected = { kind: 'conversation', root: row.root, id: row.conversation.id }
          closePop(false)
        }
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

  const renderNav = () => {
    const text = state.find.text.trim().toLowerCase()
    const rows = listRows().filter((row) => !text || rowTitle(row).toLowerCase().includes(text))
    $('list').replaceChildren(...rows.map(listRow))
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
    const items = log ? groupItems(log.items, log) : []
    if (log && log.running && id) {
      const from = log.items.map((item) => item.type).lastIndexOf('user')
      const block = activityBlock(log, id)
      if (block) items.push(block)
    }
    // A finished plan waits for the go: the same message as typing "go" in the box.
    if (log && log.planReady && !log.running && id) {
      items.push(node('div', { class: 'plan-go' }, node('button', { type: 'button', class: 'btn', onclick: () => sendText('go') }, t('plan_go'))))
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
    if (atBottom) body.scrollTop = body.scrollHeight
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

  const detailOf = (step) => {
    const parts = []
    if (step.diff && typeof step.diff === 'object') parts.push(node('div', { class: 'diff' }, diffLines(step.diff.lines)))
    if (step.output) parts.push(node('pre', { text: step.output }))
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
      const rendered = renderItem(entry)
      if (rendered) out.push(rendered)
    }
    return out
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
        ...(file ? diffFile(file) : [node('p', { class: 'empty-note', text: t('spec_file_gone') })]),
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

  const diffFile = (file) => {
    const lines = diffLines(file.lines, file.path)
    return [
      node(
        'div',
        { class: 'file-head' },
        node('code', { text: file.path }),
        node('span', { class: 'add', text: `+${file.added || 0}` }),
        node('span', { class: 'del', text: `\u2212${file.removed || 0}` }),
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

  // One line that says the most important thing; a click shows all that was checked.
  const proofCard = (proof) => {
    const first = proof.items.find((item) => item.state === 'warning') || proof.items[0]
    return node(
      'details',
      { class: 'proof', 'aria-label': t('proof_title'), ...remembered('proof') },
      first
        ? node('summary', { class: first.state, 'data-mark': PROOF_MARKS[first.state] || '', text: first.text })
        : node('summary', { text: t('proof_title') }),
      node(
        'ul',
        {},
        proof.items.map((item) =>
          node(
            'li',
            { class: item.state, 'data-mark': PROOF_MARKS[item.state] || '', text: item.text },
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
  }

  // The look: "System" follows the computer while the window is open; the choice is kept as the user's setting.
  const renderLook = () => {
    for (const button of $('more-pop').querySelectorAll('[data-look]')) {
      button.setAttribute('aria-pressed', String(button.dataset.look === state.appearance))
    }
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
    const name = shortModel(answering || chosen || info.default) || t('model_auto')
    const words = MODE_WORDS[mode]()
    $('mode-button').replaceChildren(
      node('span', { class: 'wide', text: words.name }),
      node('span', { class: 'narrow', text: words.short }),
    )
    $('mode-button').setAttribute('aria-label', `${t('mode_label')}: ${MODE_WORDS[mode]().name}`)
    const model = $('model-button')
    model.replaceChildren(
      node('span', { class: 'name', text: name }),
      chosen ? '' : node('span', { class: 'auto', text: t('automatic') }),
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
  const POP_BACK = { list: 'title-button', more: 'more-button' }
  const closePop = (back = true) => {
    const was = state.pop
    state.pop = ''
    render()
    if (back && was) $(POP_BACK[was]).focus()
  }
  const togglePop = (name) => {
    if (state.pop === name) return closePop()
    state.sheet = ''
    state.pop = name
    render()
    const first = name === 'list' ? $('find') : $('more-pop').querySelector('button:not([hidden]), select:not([hidden])')
    if (first) first.focus()
  }
  const openSheet = (kind, back) => {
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

  // What the sheet shows: the changes (or the running tasks of a spec), the page, or the models.
  const renderSheet = () => {
    const sheet = state.sheet
    $('scrim').hidden = !sheet
    $('aside').hidden = !sheet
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
    } else if (sheet === 'page') {
      $('aside-title').textContent = t('point_title')
      $('aside-sub').textContent = ''
      $('undo').hidden = true
      $('aside-body').replaceChildren(pointSection(root))
    } else if (state.selected && state.selected.kind === 'spec') {
      const spec = (project(state.selected.root).specs || []).find((item) => item.id === state.selected.id)
      renderSpecAside(spec || { tasks: [] }, state.selected.root)
    } else {
      renderChanges()
    }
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

  const render = () => {
    const before = place()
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
    $('title-button').setAttribute('aria-expanded', String(state.pop === 'list'))
    $('more-button').setAttribute('aria-expanded', String(state.pop === 'more'))
    $('list-pop').hidden = state.pop !== 'list'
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

  const renderAttachments = () => {
    const box = $('attachments')
    box.replaceChildren(...state.attachments.map((file, index) => {
      const label = t('attachment_remove', { name: file.name })
      return node('span', { class: 'chip' },
        node('span', { text: file.name }),
        node('button', {
          type: 'button', class: 'chip-x', 'aria-label': label, title: label, text: '\u00d7',
          onclick: () => {
            state.attachments.splice(index, 1)
            renderAttachments()
          },
        }))
    }))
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

  const drawModels = () => {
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
    empty.hidden = shown.length > 0
    empty.textContent = state.modelList.length ? t('model_none') : t('model_empty')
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

  const renderMarkdown = (target, text, onLink) => {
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
    for (const block of parseMarkdown(text)) {
      if (block.type === 'code') {
        const pre = make('pre')
        pre.append(make('code', block.text))
        target.append(pre)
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
        const isEnd = (one) => one.trim().startsWith(fence[1]) && !one.trim().slice(3).match(/[^`~]/)
        while (++i < lines.length && !isEnd(lines[i])) code.push(lines[i])
        blocks.push({ type: 'code', text: code.join('\n') })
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

  const boot = async () => {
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
    state.texts = answer.texts || {}
    state.language = answer.language || 'en'
    state.projects = answer.projects || []
    state.appearance = answer.appearance || 'system'
    document.documentElement.lang = state.language
    translate()
    await Promise.all(state.projects.map((entry) => refresh(entry.root)))
    if (state.projects.length) state.selected = firstSelection(state.projects[0].root)
    await Promise.all(state.projects.map((entry) => checkTrust(entry.root)))
    const newer = await call('update_state')
    if (newer.ok && newer.newer) {
      showNote(newer.newer, [
        [t('update_go'), runUpdate],
        [t('dismiss_go'), () => {}],
      ])
    }
    $('body').replaceChildren()
    render()
    pump()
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
  // Shift+Tab goes to the next mode, as the row shows it; the box keeps its other keys.
  $('ask').addEventListener('keydown', (event) => {
    if (event.key !== 'Tab' || !event.shiftKey) return
    event.preventDefault()
    setMode(MODES[(MODES.indexOf(modeNow()) + 1) % MODES.length])
  })
  // The settings file opens in the user's editor; the page names no path.
  $('settings-item').addEventListener('click', async () => {
    const answer = await call('open_settings', {})
    if (!answer.ok) sendError(answer.error)
  })
  // Focus rings show for the keyboard only: a pointer press turns them off.
  document.addEventListener('keydown', () => document.documentElement.classList.add('keys'), true)
  document.addEventListener('pointerdown', () => document.documentElement.classList.remove('keys'), true)
  for (const button of document.querySelectorAll('[data-look]')) {
    button.addEventListener('click', () => setLook(button.dataset.look))
  }
  $('undo').addEventListener('click', undo)
  document.addEventListener('keydown', (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault()
      togglePop('list')
    } else if (event.key === 'Escape') {
      if (state.sheet) closeSheet()
      else if (state.pop) closePop()
      else if (state.rowPop) closeRowPop()
    } else if (event.key === 'Tab' && state.sheet) {
      keepFocusInSheet(event)
    }
  })
  document.addEventListener('pointerdown', (event) => {
    if (state.rowPop && event.target.closest && !event.target.closest('#row-pop, #plus-button, #mode-button')) closeRowPop(false)
    if (!state.pop || !event.target.closest) return
    if (event.target.closest('#list-pop, #more-pop, #title-button, #more-button')) return
    closePop(false)
  })

  boot()
})()
