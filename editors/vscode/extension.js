// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Anka Code for VS Code: ask, look at the change as a diff, apply it or not.
const crypto = require('node:crypto')
const path = require('node:path')
const { spawn } = require('node:child_process')
const vscode = require('vscode')
const {
  contentsOf,
  describe,
  editorNotes,
  reviewRequest,
  startTask,
  uncommitted,
  verdict,
} = require('./core')
const { parseSuggestion, requestFor, suggestionAllowed } = require('./nextedit')
const { Conversation, accept, addStep, nameOf, page, stepReader, viewOf } = require('./conversation')
const { createPlanPanel } = require('./plan-panel')

const SCHEME = 'anka'
const VIEW = 'anka.conversation'
const PLAN_VIEW = 'anka.plan'
const talks = new Map() // The conversation of each folder.
let change = null // The change that the commands are about: { id, entry, root, items, outcome, state }
let busy = null // The one task at a time: { root, stop() }
let deciding = false // While a change is being applied.
let shown = null // The folder whose conversation the panel shows.
let view = null
let ready = false // Whether the script in the panel runs.
let media
let output
let plan = null // The plan and questions view, over `anka acp`.
let status

// Ghost text: `anka next-edit` asks a model on this computer, within the time it is given.
// Off unless anka.nextEdit.enabled is set; VS Code shows the text, Tab takes it, Escape drops it.
const NEXT_EDIT_SECONDS = 2.5

function nextEditProvider() {
  return {
    async provideInlineCompletionItems(document, position, _context, token) {
      const settings = vscode.workspace.getConfiguration('anka')
      const model = String(settings.get('nextEdit.model', ''))
      const file = vscode.workspace.asRelativePath(document.uri, false)
      if (!suggestionAllowed({ enabled: settings.get('nextEdit.enabled', false) === true, model, file }).ok) return []
      const offset = document.offsetAt(position)
      const text = document.getText()
      const body = requestFor({
        file,
        before: text.slice(0, offset),
        after: text.slice(offset),
        model,
      })
      const reply = await runNextEdit(settings.get('command', 'anka'), body, token)
      if (!reply) return []
      return [new vscode.InlineCompletionItem(reply, new vscode.Range(position, position))]
    },
  }
}

// The text the command printed, or '' when it failed, ran too long or the editor cancelled.
function runNextEdit(command, body, token) {
  return new Promise((resolve) => {
    let out = ''
    const child = spawn(command, ['next-edit'], { stdio: ['pipe', 'pipe', 'ignore'], windowsHide: true })
    const stop = () => child.kill()
    const timer = setTimeout(stop, NEXT_EDIT_SECONDS * 1000)
    const done = (text) => {
      clearTimeout(timer)
      resolve(text)
    }
    child.stdout.on('data', (chunk) => {
      out += chunk
      if (out.length > 64 * 1024) stop()
    })
    child.on('error', () => done(''))
    child.on('close', () => done(parseSuggestion(out)))
    token.onCancellationRequested(stop)
    child.stdin.end(body)
  })
}

function activate(context) {
  media = vscode.Uri.joinPath(context.extensionUri, 'media')
  plan = createPlanPanel({
    vscode,
    media,
    command: vscode.workspace.getConfiguration('anka').get('command') || 'anka',
    cwd: vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || process.cwd(),
    reveal: `${PLAN_VIEW}.focus`,
  })
  output = vscode.window.createOutputChannel('Anka')
  status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 90)
  shown = rootOf(vscode.window.activeTextEditor?.document.uri)
  refresh()
  status.show()
  const provider = { provideTextDocumentContent: (uri) => textFor(uri) }
  // A menu passes on what it was opened on, which is not for these.
  const commands = {
    'anka.ask': ask,
    'anka.console': openConsole,
    'anka.continue': followUp,
    'anka.review': review,
    'anka.apply': () => apply(),
    'anka.discard': () => discard(),
    'anka.fix': fix,
    'anka.waiting': showWaiting, // For the status bar.
  }
  let soon
  context.subscriptions.push(
    output,
    status,
    vscode.workspace.onDidChangeTextDocument(noteEdit),
    vscode.workspace.registerTextDocumentContentProvider(SCHEME, provider),
    vscode.languages.registerCodeActionsProvider({ scheme: 'file' }, { provideCodeActions }, {
      providedCodeActionKinds: [vscode.CodeActionKind.QuickFix],
    }),
    vscode.window.registerWebviewViewProvider(VIEW, { resolveWebviewView }),
    vscode.window.registerWebviewViewProvider(PLAN_VIEW, { resolveWebviewView: plan.resolveWebviewView }),
    { dispose: () => plan.dispose() },
    vscode.window.onDidChangeActiveTextEditor((editor) => {
      const folder = editor && vscode.workspace.getWorkspaceFolder(editor.document.uri)
      if (folder) shown = folder.uri.fsPath
      push()
    }),
    vscode.window.onDidChangeTextEditorSelection(() => {
      clearTimeout(soon)
      soon = setTimeout(() => send({ type: 'about', about: nameOf(placeShown()) }), 100)
    }),
    vscode.workspace.onDidChangeWorkspaceFolders(() => push()),
    ...Object.entries(commands).map(([name, work]) => vscode.commands.registerCommand(name, work)),
    { dispose: () => busy?.stop() },
    vscode.languages.registerInlineCompletionItemProvider({ pattern: '**' }, nextEditProvider()),
  )
  // For the tests.
  return { current: () => change, isReady: () => ready, receive, state: stateOfPanel }
}

const waiting = () => [...talks.values()].flatMap((talk) => talk.waiting())

// Bring everything outside the diff in line with what is true now.
function refresh() {
  const count = waiting().length
  if (busy) {
    status.text = '$(sync~spin) Anka'
    status.tooltip = 'Anka is working'
    status.command = `${VIEW}.focus`
  } else if (change?.seen) {
    status.text = '$(diff) Anka: apply?'
    status.tooltip = 'Apply the change'
    status.command = 'anka.apply'
  } else if (count) {
    status.text = `$(diff) Anka: ${count} waiting`
    status.tooltip = 'Look at what waits for a decision'
    status.command = 'anka.waiting'
  } else {
    status.text = '$(sparkle) Anka'
    status.tooltip = 'Ask, or change something'
    status.command = 'anka.ask'
  }
  if (view) {
    const tooltip = `${count} ${count === 1 ? 'change waits' : 'changes wait'} for a decision`
    view.badge = count ? { value: count, tooltip } : undefined
  }
  push()
  return vscode.commands.executeCommand('setContext', 'anka.hasChange', Boolean(change && !busy))
}

async function showWaiting() {
  const entry = change?.entry || waiting()[0]
  if (entry) shown = entry.change.root
  push()
  await vscode.commands.executeCommand(`${VIEW}.focus`)
}

function resolveWebviewView(given) {
  view = given
  ready = false
  view.webview.options = { enableScripts: true, localResourceRoots: [media] }
  view.webview.onDidReceiveMessage(receive)
  view.onDidDispose(() => {
    if (view === given) view = null
  })
  view.webview.html = page({
    nonce: crypto.randomBytes(16).toString('base64'),
    source: view.webview.cspSource,
    media: (name) => view.webview.asWebviewUri(vscode.Uri.joinPath(media, name)),
  })
  refresh()
}

// The panel asks for everything when it opens, so nothing is lost while it is hidden.
function send(message) {
  view?.webview.postMessage(message)
}

const push = () => send({ type: 'state', state: stateOfPanel() })

function folders() {
  const open = (vscode.workspace.workspaceFolders || []).map((folder) => folder.uri.fsPath)
  // A folder that was closed is still listed while a change waits there.
  const left = [...talks].filter(([, talk]) => talk.waiting().length).map(([root]) => root)
  return [...new Set([...open, ...left])]
}

function stateOfPanel() {
  const root = rootOf() || ''
  const talk = talks.get(root) || new Conversation()
  return {
    root,
    folders: folders().map((one) => ({ root: one, name: path.basename(one) })),
    about: nameOf(placeShown()),
    entries: talk.entries.map(viewOf),
    busy: Boolean(busy),
    elsewhere: busy && busy.root !== root ? path.basename(busy.root) : '',
    canGoOn: Boolean(talk.base),
    next: talk.next(),
    basis: `${talk.base?.id} ${talk.next()}`,
    hint: talk.hint(),
  }
}

async function receive(given) {
  const message = accept(given)
  if (!message) return
  const { type, id, text } = message
  if (type === 'ready') {
    ready = true
    return push()
  }
  if (type === 'stop') return busy?.stop()
  if (type === 'details') return output.show()
  if (type === 'open') return vscode.env.openExternal(vscode.Uri.parse(message.url, true))
  if (type === 'folder') {
    if (folders().includes(message.root)) shown = message.root
    return push()
  }
  if (type === 'send') {
    const root = rootOf()
    if (!root || busy || deciding) return push()
    const place = message.about ? placeShown() : null
    const options = { asked: text, about: nameOf(place), panel: true }
    options.followUp = message.mode === 'continue' && Boolean(talks.get(root)?.base)
    send({ type: 'sent', text })
    return work(root, describe(text, place), options)
  }
  const entry = [...talks.values()].flatMap((talk) => talk.entries).find((one) => one.id === id)
  if (type === 'document') return entry?.text ? showAnswer(entry.text) : undefined
  if (entry?.change?.state !== 'waiting' || busy || deciding) return push()
  if (type === 'show') return showChange(entry.change)
  if (type === 'apply') return apply(entry.change)
  if (type === 'discard') return discard(entry.change)
}

function rootOf(uri) {
  const folder = uri && vscode.workspace.getWorkspaceFolder(uri)
  return folder?.uri.fsPath || (folders().includes(shown) ? shown : folders()[0])
}

// What a request from the panel would be about.
function placeShown() {
  const editor = vscode.window.activeTextEditor
  const root = rootOf()
  return editor && root && rootOf(editor.document.uri) === root ? placeOf(editor, root) : null
}

function placeOf(editor, root) {
  if (!editor || editor.document.uri.scheme !== 'file') return null
  const file = path.relative(root, editor.document.uri.fsPath)
  if (file.startsWith('..') || path.isAbsolute(file)) return null
  const { selection, document } = editor
  if (selection.isEmpty) return { file }
  const [start, end] = [selection.start.line + 1, selection.end.line + 1]
  return { file, start, end, text: document.getText(selection) }
}

// The last edits made in the editor, for the next request: the model may use them as a hint.
const recentEdits = []

function noteEdit(event) {
  const { uri } = event.document
  const root = uri.scheme === 'file' ? rootOf(uri) : null
  if (!root) return
  const file = path.relative(root, uri.fsPath)
  for (const change of event.contentChanges) {
    recentEdits.push({ root, file, start: change.range.start.line + 1, end: change.range.end.line + 1, text: change.text })
  }
  recentEdits.splice(0, Math.max(0, recentEdits.length - 20))
}

// What the editor shows for one folder: its last edits and its open errors.
function editorNotesFor(root) {
  const edits = recentEdits.filter((item) => item.root === root).slice(-5)
  const errors = []
  for (const [uri, diagnostics] of vscode.languages.getDiagnostics()) {
    const file = uri.scheme === 'file' && rootOf(uri) === root ? path.relative(root, uri.fsPath) : null
    if (!file) continue
    for (const item of diagnostics) {
      if (item.severity === vscode.DiagnosticSeverity.Error) {
        errors.push({ file, line: item.range.start.line + 1, message: item.message })
      }
    }
  }
  return editorNotes({ edits, errors: errors.slice(0, 10) })
}

async function ask(given) {
  const editor = vscode.window.activeTextEditor
  const root = rootOf(editor?.document.uri)
  if (!root) return vscode.window.showWarningMessage('Anka needs an open folder.')
  const place = placeOf(editor, root)
  const about = place ? (place.text ? 'the selection' : path.basename(place.file)) : 'this project'
  const request =
    typeof given === 'string'
      ? given
      : await vscode.window.showInputBox({
          title: 'Anka',
          prompt: `A question or a change, about ${about}`,
          placeHolder: 'handle an empty list and add a test',
        })
  if (!request?.trim()) return
  const options = { asked: request.trim(), about: nameOf(place) }
  await work(root, describe(request.trim(), place, editorNotesFor(root)), options)
}

async function followUp(given) {
  const root = change?.root || rootOf(vscode.window.activeTextEditor?.document.uri)
  const talk = talks.get(root)
  if (!talk?.base) return ask(given)
  if (change && change.entry !== talk.base) {
    const why = 'Anka: apply or discard this change first; you asked something else since.'
    return void vscode.window.showWarningMessage(why)
  }
  const request =
    typeof given === 'string'
      ? given
      : await vscode.window.showInputBox({
          title: 'Anka: go on',
          prompt: change
            ? 'What should be different about this change?'
            : talk.hint() || 'What comes next?',
          placeHolder: 'also handle negative numbers',
        })
  // Follow-ups carry the same editor notes as a new request (see ask).
  if (request?.trim()) await work(root, describe(request.trim(), null, editorNotesFor(root)), { followUp: true })
}

async function review() {
  const root = rootOf(vscode.window.activeTextEditor?.document.uri)
  if (!root) return vscode.window.showWarningMessage('Anka needs an open folder.')
  await vscode.workspace.saveAll(false)
  const diff = await uncommitted(root).catch(() => '')
  if (!diff) return vscode.window.showInformationMessage('Anka: there are no uncommitted changes.')
  await work(root, reviewRequest(diff), { asked: 'Review my changes' })
}

async function fix(uri, message, line) {
  const root = rootOf(uri)
  if (!root) return
  const file = path.relative(root, uri.fsPath)
  await work(root, `Fix this problem in ${file}, line ${line}: ${message}`)
}

function provideCodeActions(document, _range, { diagnostics }) {
  return diagnostics
    .filter((item) => item.severity <= vscode.DiagnosticSeverity.Warning)
    .slice(0, 3)
    .map((item) => {
      const title = `Fix with Anka: ${item.message.split('\n')[0].slice(0, 60)}`
      const action = new vscode.CodeAction(title, vscode.CodeActionKind.QuickFix)
      action.diagnostics = [item]
      const line = item.range.start.line + 1
      action.command = { command: 'anka.fix', title, arguments: [document.uri, item.message, line] }
      return action
    })
}

async function work(root, request, { asked = request, about = '', followUp = false, panel = false } = {}) {
  if (busy || deciding) return vscode.window.showInformationMessage('Anka is still working.')
  if (!talks.has(root)) talks.set(root, new Conversation())
  const talk = talks.get(root)
  const { base } = talk
  const entry = talk.add({ asked, about, followUp })
  let task = null
  let stopped = false
  busy = {
    root,
    stop() {
      stopped = true
      task?.stop()
    },
  }
  const held = change // It comes back if nothing better takes its place.
  change = null
  shown = root
  refresh()
  output.appendLine(`\n> ${asked.split('\n')[0]}`)
  const start = async (progress, token) => {
    token?.onCancellationRequested(() => busy?.stop())
    await vscode.workspace.saveAll(false) // Anka reads what is on the disk.
    if (stopped) return { status: 'stopped' }
    const settings = vscode.workspace.getConfiguration('anka')
    const read = stepReader((step) => {
      addStep(entry, step)
      progress.report({ message: step.slice(0, 80) })
      if (rootOf() === root) send({ type: 'step', id: entry.id, text: step })
    })
    task = startTask({
      command: settings.get('command'),
      model: settings.get('model'),
      budget: settings.get('budget'),
      root,
      request,
      followUp,
      taskId: base?.taskId,
      onOutput(text) {
        output.append(text)
        read(text)
      },
    })
    return task.promise
  }
  const options = panel
    ? { location: { viewId: VIEW } } // The steps and "Stop" are in the panel.
    : { location: vscode.ProgressLocation.Notification, title: 'Anka', cancellable: true }
  let next = held
  try {
    const outcome = await vscode.window.withProgress(options, start)
    if (outcome.status === 'failed') throw new Error(outcome.error || 'The task failed')
    if (outcome.status === 'stopped') entry.state = 'stopped'
    else {
      entry.text = outcome.text || ''
      entry.taskId = outcome.task_id
      talk.base = entry // Anka continues what came last, whether or not it can be shown.
      if (outcome.files?.length) {
        const items = await itemsOf(root, outcome)
        entry.change = { id: entry.id, entry, root, outcome, items, state: 'waiting', note: '' }
        // The new change contains the one that it continues. Any other waits on its card.
        if (followUp && base?.change?.state === 'waiting') settle(base.change, 'replaced')
        next = entry.change
      } else if (followUp && held && held === base?.change) next = null // It stays on its card, for the answer may have taken it back.
      entry.state = 'answered'
    }
  } catch (error) {
    entry.state = 'failed'
    entry.error = error.message
  }
  busy = null
  change = next
  // A diff that is not about the present change any more would only mislead.
  if (held && held !== change) await closeDiffs()
  await refresh()
  if (panel) return tellIfHidden(entry)
  if (change && (change !== held || !diffs().length)) await showChange(change)
  if (change) announce(change)
  if (entry.state === 'failed') return failed(entry.error)
  if (entry.state === 'answered' && !entry.change) await showAnswer(entry.text)
}

async function itemsOf(root, { files, diff }) {
  if (!diff) throw new Error('The change is too large to show; use the console')
  try {
    return await contentsOf(root, files, diff)
  } catch (error) {
    throw new Error(`The change does not fit the files any more: ${error.message}`)
  }
}

// None of these waits for the user, who may never press a button.
function failed(message) {
  vscode.window.showErrorMessage(`Anka: ${message}`, 'Details').then((choice) => {
    if (choice) output.show()
  })
}

function tellIfHidden({ state, error, change: made }) {
  if (view?.visible || state === 'stopped') return
  const news = made ? verdict(made.outcome) : state === 'failed' ? error : 'the answer is there'
  vscode.window.showInformationMessage(`Anka: ${news}`, 'Show').then((choice) => {
    if (choice) return vscode.commands.executeCommand(`${VIEW}.focus`)
  })
}

async function showAnswer(text) {
  const document = await vscode.workspace.openTextDocument({ language: 'markdown', content: text })
  await vscode.window.showTextDocument(document, vscode.ViewColumn.Beside, true)
}

const uriOf = (file, side, id) =>
  vscode.Uri.from({ scheme: SCHEME, path: `/${file}`, query: `${side}-${id}` })

function textFor(uri) {
  const [side, id] = uri.query.split('-')
  const made = waiting().find((entry) => entry.id === Number(id))?.change
  const item = made?.items.find((one) => `/${one.file}` === uri.path)
  return item?.[side === 'before' ? 'before' : 'after']?.toString('utf8') ?? ''
}

const diffs = () =>
  vscode.window.tabGroups.all
    .flatMap((group) => group.tabs)
    .filter((tab) => tab.label.startsWith('Anka: '))

const closeDiffs = () => vscode.window.tabGroups.close(diffs())

async function showChange(which) {
  await closeDiffs()
  if (which.state !== 'waiting') return
  change = which
  change.seen = true
  await refresh()
  const sides = which.items.map(({ file }) => [
    vscode.Uri.file(path.join(which.root, file)),
    uriOf(file, 'before', which.id),
    uriOf(file, 'after', which.id),
  ])
  await vscode.commands.executeCommand('vscode.changes', `Anka: ${verdict(which.outcome)}`, sides)
}

function announce(which) {
  output.appendLine(which.outcome.text || '')
  const more = waiting().length - 1
  const others = more ? ` · ${more} earlier ${more === 1 ? 'change waits' : 'changes wait'} in the Anka panel` : ''
  // Not awaited: the diff can be read as long as one likes.
  const show =
    which.outcome.validation === 'passed'
      ? vscode.window.showInformationMessage
      : vscode.window.showWarningMessage
  const summary = `Anka: ${verdict(which.outcome)}${others}`
  show(summary, 'Apply', 'Go on…', 'Discard').then(async (choice) => {
    // By now another change may be the present one; this is about the one it names.
    if (!choice || which.state !== 'waiting') return
    if (choice === 'Apply') return apply(which)
    if (choice === 'Discard') return discard(which)
    if (!busy && change !== which) await showChange(which)
    return followUp()
  })
}

async function apply(which = change) {
  if (which?.state !== 'waiting' || busy || deciding) return
  deciding = true
  try {
    const problem = await write(which)
    if (!problem) return await finish(which, 'applied')
    which.note = problem
    push()
    vscode.window.showErrorMessage(`Anka: ${problem}`)
  } finally {
    deciding = false
  }
}

// Not the old version that a Git diff shows, which has the same path.
const openFile = (name) =>
  vscode.workspace.textDocuments.find(({ uri }) => uri.scheme === 'file' && uri.fsPath === name)

// Put a change into the files, or return why not.
async function write({ root, items }) {
  const edit = new vscode.WorkspaceEdit()
  for (const { file, before, after } of items) {
    const uri = vscode.Uri.file(path.join(root, file))
    const now = await vscode.workspace.fs.readFile(uri).then((data) => Buffer.from(data), () => null)
    const open = openFile(uri.fsPath)
    const same = now === null ? before === null : before !== null && now.equals(before)
    if (!same || open?.isDirty) return `${file} was changed meanwhile. Ask again.`
    if (after === null) edit.deleteFile(uri)
    else if (before === null) edit.createFile(uri, { contents: after })
    else {
      const document = await vscode.workspace.openTextDocument(uri)
      const all = new vscode.Range(0, 0, document.lineCount, 0)
      edit.replace(uri, document.validateRange(all), after.toString('utf8').replace(/^\uFEFF/, ''))
    }
  }
  // One edit, so that one "Undo" in the editor takes it back.
  if (!(await vscode.workspace.applyEdit(edit))) return 'The editor refused the change.'
  for (const { file } of items) {
    await openFile(path.join(root, file))?.save()
  }
  return ''
}

async function discard(which = change) {
  if (which?.state !== 'waiting' || busy || deciding) return
  await finish(which, 'discarded')
}

function settle(which, state) {
  which.state = state
  which.note = ''
  which.items = [] // The contents are not needed any more.
}

async function finish(which, state) {
  settle(which, state)
  const present = change === which
  if (present) change = null
  await refresh()
  if (present) await closeDiffs()
}

function openConsole() {
  const root = rootOf(vscode.window.activeTextEditor?.document.uri)
  const terminal = vscode.window.createTerminal({
    name: 'Anka',
    cwd: root,
    location: { viewColumn: vscode.ViewColumn.Beside },
    shellPath: vscode.workspace.getConfiguration('anka').get('command'),
  })
  terminal.show()
}

module.exports = { activate, deactivate() {} }
