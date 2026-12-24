// Anka Code for VS Code: ask, look at the change as a diff, apply it or not.
const path = require('node:path')
const vscode = require('vscode')
const { contentsOf, describe, reviewRequest, startTask, uncommitted, verdict } = require('./core')

const SCHEME = 'anka'
let change = null // { root, items, outcome } while one waits for a decision
let running = null
let last = null // The folder of the last request, which can be continued.
let output
let status

function activate(context) {
  output = vscode.window.createOutputChannel('Anka')
  status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 90)
  idle()
  status.show()
  const provider = { provideTextDocumentContent: (uri) => textFor(uri) }
  const commands = {
    'anka.ask': ask,
    'anka.console': openConsole,
    'anka.continue': followUp,
    'anka.review': review,
    'anka.apply': apply,
    'anka.discard': discard,
    'anka.fix': fix,
  }
  context.subscriptions.push(
    output,
    status,
    vscode.workspace.registerTextDocumentContentProvider(SCHEME, provider),
    vscode.languages.registerCodeActionsProvider({ scheme: 'file' }, { provideCodeActions }, {
      providedCodeActionKinds: [vscode.CodeActionKind.QuickFix],
    }),
    ...Object.entries(commands).map(([name, work]) => vscode.commands.registerCommand(name, work)),
    { dispose: () => running?.stop() },
  )
  return { current: () => change } // For the tests.
}

function idle() {
  status.text = change ? '$(diff) Anka: apply?' : '$(sparkle) Anka'
  status.tooltip = change ? 'Apply the change' : 'Ask, or change something'
  status.command = change ? 'anka.apply' : 'anka.ask'
}

function rootOf(uri) {
  const folder = uri && vscode.workspace.getWorkspaceFolder(uri)
  return (folder || vscode.workspace.workspaceFolders?.[0])?.uri.fsPath
}

function placeOf(editor, root) {
  if (!editor || editor.document.uri.scheme !== 'file') return null
  const file = path.relative(root, editor.document.uri.fsPath)
  if (file.startsWith('..')) return null
  const { selection, document } = editor
  if (selection.isEmpty) return { file }
  const [start, end] = [selection.start.line + 1, selection.end.line + 1]
  return { file, start, end, text: document.getText(selection) }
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
  if (request?.trim()) await work(root, describe(request.trim(), place))
}

async function followUp(given) {
  if (!last) return ask()
  if (change?.passed) {
    const why = 'Anka: apply or discard this change first; you asked something else since.'
    return void vscode.window.showWarningMessage(why)
  }
  const request =
    typeof given === 'string'
      ? given
      : await vscode.window.showInputBox({
          title: 'Anka: go on',
          prompt: change ? 'What should be different about this change?' : 'What comes next?',
          placeHolder: 'also handle negative numbers',
        })
  if (request?.trim()) await work(last, request.trim(), true)
}

async function review() {
  const root = rootOf(vscode.window.activeTextEditor?.document.uri)
  if (!root) return vscode.window.showWarningMessage('Anka needs an open folder.')
  await vscode.workspace.saveAll(false)
  const diff = await uncommitted(root).catch(() => '')
  if (!diff) return vscode.window.showInformationMessage('Anka: there are no uncommitted changes.')
  await work(root, reviewRequest(diff))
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

async function work(root, request, followUp = false) {
  if (running) return vscode.window.showInformationMessage('Anka is still working.')
  const waiting = change // It comes back if nothing better takes its place.
  await discard()
  await vscode.workspace.saveAll(false) // Anka reads what is on the disk.
  const settings = vscode.workspace.getConfiguration('anka')
  output.appendLine(`\n> ${request.split('\n')[0]}`)
  const options = {
    location: vscode.ProgressLocation.Notification,
    title: 'Anka',
    cancellable: true,
  }
  let outcome
  try {
    outcome = await vscode.window.withProgress(options, async (progress, token) => {
      running = startTask({
        command: settings.get('command'),
        model: settings.get('model'),
        budget: settings.get('budget'),
        root,
        request,
        followUp,
        onOutput(text) {
          output.append(text)
          const step = text.match(/^● (.+)$/m)
          if (step) progress.report({ message: step[1].trim().slice(0, 80) })
        },
      })
      token.onCancellationRequested(() => running?.stop())
      status.text = '$(sync~spin) Anka'
      return running.promise
    })
  } catch (error) {
    await showAgain(waiting)
    return failed(error.message)
  } finally {
    running = null
    idle()
  }
  if (outcome.status === 'stopped') return showAgain(waiting)
  if (outcome.status === 'failed') {
    await showAgain(waiting)
    return failed(outcome.error || 'The task failed')
  }
  last = root
  if (!outcome.files.length) {
    // Anka continues what came last, and that is the answer now, not the waiting change.
    if (waiting && !followUp) await showAgain({ ...waiting, passed: true })
    return showAnswer(outcome.text)
  }
  // Anka continues what came last, and that is no longer the waiting change.
  const old = waiting && { ...waiting, passed: true }
  if (!outcome.diff) {
    await showAgain(old)
    return failed('The change is too large to show; use the console')
  }
  try {
    change = { root, outcome, items: await contentsOf(root, outcome.files, outcome.diff) }
  } catch (error) {
    await showAgain(old)
    return failed(`The change does not fit the files any more: ${error.message}`)
  }
  await showChange()
}

async function showAgain(waiting) {
  if (!waiting) return
  change = waiting
  await showChange()
}

async function failed(message) {
  const choice = await vscode.window.showErrorMessage(`Anka: ${message}`, 'Details')
  if (choice) output.show()
}

async function showAnswer(text) {
  const document = await vscode.workspace.openTextDocument({ language: 'markdown', content: text })
  await vscode.window.showTextDocument(document, vscode.ViewColumn.Beside, true)
}

const uriOf = (file, side) =>
  vscode.Uri.from({ scheme: SCHEME, path: `/${file}`, query: `${side}-${Date.now()}` })

function textFor(uri) {
  const item = change?.items.find((one) => `/${one.file}` === uri.path)
  const data = uri.query.startsWith('before') ? item?.before : item?.after
  return data?.toString('utf8') ?? ''
}

async function showChange() {
  idle()
  await vscode.commands.executeCommand('setContext', 'anka.hasChange', true)
  const sides = change.items.map(({ file }) => [
    vscode.Uri.file(path.join(change.root, file)),
    uriOf(file, 'before'),
    uriOf(file, 'after'),
  ])
  const summary = verdict(change.outcome)
  await vscode.commands.executeCommand('vscode.changes', `Anka: ${summary}`, sides)
  output.appendLine(change.outcome.text || '')
  // Not awaited: the diff can be read as long as one likes.
  const show =
    change.outcome.validation === 'passed'
      ? vscode.window.showInformationMessage
      : vscode.window.showWarningMessage
  show(`Anka: ${summary}`, 'Apply', 'Go on…', 'Discard').then((choice) => {
    if (choice === 'Apply') return apply()
    if (choice === 'Go on…') return followUp()
    if (choice === 'Discard') return discard()
  })
}

async function apply() {
  if (!change) return
  const { root, items } = change
  const edit = new vscode.WorkspaceEdit()
  for (const { file, before, after } of items) {
    const uri = vscode.Uri.file(path.join(root, file))
    const now = await vscode.workspace.fs.readFile(uri).then((data) => Buffer.from(data), () => null)
    const open = vscode.workspace.textDocuments.find((one) => one.uri.fsPath === uri.fsPath)
    const same = now === null ? before === null : before !== null && now.equals(before)
    if (!same || open?.isDirty) {
      return void vscode.window.showErrorMessage(`Anka: ${file} was changed meanwhile. Ask again.`)
    }
    if (after === null) edit.deleteFile(uri)
    else if (before === null) edit.createFile(uri, { contents: after })
    else {
      const document = await vscode.workspace.openTextDocument(uri)
      const all = new vscode.Range(0, 0, document.lineCount, 0)
      edit.replace(uri, document.validateRange(all), after.toString('utf8').replace(/^\uFEFF/, ''))
    }
  }
  // One edit, so that one "Undo" in the editor takes it back.
  if (!(await vscode.workspace.applyEdit(edit))) {
    return void vscode.window.showErrorMessage('Anka: the editor refused the change.')
  }
  for (const { file } of items) {
    const name = path.join(root, file)
    await vscode.workspace.textDocuments.find((one) => one.uri.fsPath === name)?.save()
  }
  await discard()
}

async function discard() {
  if (!change) return
  change = null
  idle()
  await vscode.commands.executeCommand('setContext', 'anka.hasChange', false)
  const ours = (tab) => tab.label.startsWith('Anka: ')
  const tabs = vscode.window.tabGroups.all.flatMap((group) => group.tabs).filter(ours)
  await vscode.window.tabGroups.close(tabs)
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
