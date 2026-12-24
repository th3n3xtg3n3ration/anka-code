// Runs inside VS Code.
const assert = require('node:assert')
const fs = require('node:fs')
const path = require('node:path')
const vscode = require('vscode')

const PATCH = `diff --git a/a.txt b/a.txt
--- a/a.txt
+++ b/a.txt
@@ -1,2 +1,2 @@
 one
-two
+zwei
diff --git a/gone.txt b/gone.txt
deleted file mode 100644
--- a/gone.txt
+++ /dev/null
@@ -1 +0,0 @@
-bye
diff --git a/new.txt b/new.txt
new file mode 100644
--- /dev/null
+++ b/new.txt
@@ -0,0 +1 @@
+hello
`
const files = ['a.txt', 'gone.txt', 'new.txt']
const outcome = { status: 'planned', files, diff: PATCH, validation: 'passed', text: 'Done' }

exports.run = async () => {
  const root = vscode.workspace.workspaceFolders[0].uri.fsPath
  const read = (name) => {
    const file = path.join(root, name)
    return fs.existsSync(file) ? fs.readFileSync(file, 'utf8') : null
  }
  const run = (...command) => vscode.commands.executeCommand(...command)
  const tabs = () => vscode.window.tabGroups.all.flatMap((group) => group.tabs)
  const ours = () => tabs().filter((tab) => tab.label.startsWith('Anka: '))
  const extension = vscode.extensions.all.find((item) => item.id.endsWith('.anka-code'))
  const { current } = await extension.activate()

  // A change is shown, and nothing is written before it is applied.
  process.env.FAKE_ANKA = JSON.stringify({ outcome })
  await run('anka.ask', 'Say it in German')
  assert.equal(current().items.length, 3)
  assert.equal(ours().length, 1)
  assert.equal(read('a.txt'), 'one\ntwo\n')
  await run('anka.apply')
  assert.deepEqual(files.map(read), ['one\nzwei\n', null, 'hello\n'])
  assert.equal(current(), null)
  assert.equal(ours().length, 0)

  // Discarding leaves everything alone, and so does a file changed meanwhile.
  fs.writeFileSync(path.join(root, 'a.txt'), 'one\ntwo\n')
  fs.writeFileSync(path.join(root, 'gone.txt'), 'bye\n')
  fs.rmSync(path.join(root, 'new.txt'))
  await run('anka.ask', 'Again')
  await run('anka.discard')
  assert.equal(current(), null)
  assert.equal(read('a.txt'), 'one\ntwo\n')
  await run('anka.ask', 'Again')
  fs.writeFileSync(path.join(root, 'a.txt'), 'mine\n')
  await Promise.race([run('anka.apply'), new Promise((done) => setTimeout(done, 3000))])
  assert.deepEqual(files.map(read), ['mine\n', 'bye\n', null])
  await run('anka.discard')

  // Going on replaces the waiting change; if that fails, it stays.
  fs.writeFileSync(path.join(root, 'a.txt'), 'one\ntwo\n')
  await run('anka.ask', 'Again')
  const log = path.join(root, '..', `anka-log-${process.pid}`)
  process.env.FAKE_ANKA = JSON.stringify({ crash: true, log })
  await Promise.race([run('anka.continue', 'And more'), new Promise((done) => setTimeout(done, 5000))])
  assert.ok(JSON.parse(fs.readFileSync(log, 'utf8')).includes('--continue'))
  assert.equal(current().items.length, 3)
  const better = { ...outcome, files: ['new.txt'], diff: PATCH.slice(PATCH.indexOf('diff --git a/new')) }
  process.env.FAKE_ANKA = JSON.stringify({ outcome: better })
  await run('anka.continue', 'Only the new file')
  assert.equal(current().items.length, 1)

  // A question in between answers, keeps the change, and is not mixed up with it.
  const reply = { status: 'answered', files: [], text: 'Because.' }
  process.env.FAKE_ANKA = JSON.stringify({ outcome: reply, log })
  await run('anka.ask', 'Why?')
  assert.ok(!JSON.parse(fs.readFileSync(log, 'utf8')).includes('--continue'))
  assert.equal(current().items.length, 1)
  // Beside the code, without taking the focus.
  assert.ok(vscode.window.visibleTextEditors.some((one) => one.document.getText() === 'Because.'))

  // Neither does a new change that cannot be shown take its place.
  const soon = () => new Promise((done) => setTimeout(done, 3000))
  const misfit = PATCH.replace('-two', '-other').replace(' one', ' else')
  for (const diff of ['', misfit]) {
    process.env.FAKE_ANKA = JSON.stringify({ outcome: { ...outcome, diff } })
    await Promise.race([run('anka.ask', 'Something else'), soon()])
    assert.equal(current()?.items.length, 1)
  }
  await run('anka.discard')

  // An answer opens beside the code.
  process.env.FAKE_ANKA = JSON.stringify({ outcome: { status: 'answered', files: [], text: '# Yes' } })
  await run('anka.ask', 'Is it?')
  assert.ok(vscode.workspace.textDocuments.some((one) => one.getText() === '# Yes'))

  // Problems in the code offer a fix.
  const uri = vscode.Uri.file(path.join(root, 'a.txt'))
  const problems = vscode.languages.createDiagnosticCollection('test')
  const range = new vscode.Range(0, 0, 0, 3)
  problems.set(uri, [new vscode.Diagnostic(range, 'mine is not defined')])
  await vscode.workspace.openTextDocument(uri)
  const actions = await run('vscode.executeCodeActionProvider', uri, range)
  assert.ok(actions.some((item) => item.title === 'Fix with Anka: mine is not defined'))
  console.log('all checks in the editor passed')
}
