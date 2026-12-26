// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Start a real VS Code with the extension and run suite.js in it.
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { runTests } = require('@vscode/test-electron')

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'anka-editor-'))
fs.writeFileSync(path.join(root, 'a.txt'), 'one\ntwo\n')
fs.writeFileSync(path.join(root, 'gone.txt'), 'bye\n')
const user = fs.mkdtempSync(path.join(os.tmpdir(), 'vsc-'))
fs.mkdirSync(path.join(user, 'User'))
const settings = { 'anka.command': path.join(__dirname, 'fake-anka.js') }
fs.writeFileSync(path.join(user, 'User', 'settings.json'), JSON.stringify(settings))

runTests({
  extensionDevelopmentPath: path.join(__dirname, '..'),
  extensionTestsPath: path.join(__dirname, 'suite.js'),
  launchArgs: [root, '--disable-extensions', '--disable-workspace-trust', `--user-data-dir=${user}`],
}).catch((error) => {
  console.error(error)
  process.exit(1)
})
