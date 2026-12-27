// Copyright 2026 The Anka Code Authors
// SPDX-License-Identifier: MIT
// Packs the extension, and publishes it where the owner's token is set: VSCE_PAT for the
// Visual Studio Marketplace, OVSX_PAT for Open VSX. Without a token nothing is published, and
// this says so. The tokens go to the programs in their environment only, never on a command line.
const { spawn } = require('node:child_process')
const path = require('node:path')

const VSIX = path.join(__dirname, '..', 'anka-code.vsix')
const VSCE = ['--yes', '@vscode/vsce']
const OVSX = ['--yes', 'ovsx']

/** Runs a program and resolves to its exit code; its output goes to this terminal. */
function run(program, args, env) {
  return new Promise((resolve, reject) => {
    const child = spawn(program, args, { stdio: 'inherit', env, shell: process.platform === 'win32' })
    child.on('error', reject)
    child.on('close', (code) => resolve(code))
  })
}

/**
 * Pack, then publish where a token is set. Resolves to what was done.
 * @param {object} options
 * @param {object} [options.env] The environment; the tokens are read from here.
 * @param {Function} [options.run] Runs a program; replaced by the tests.
 * @param {Function} [options.log] Writes a line for the person.
 */
async function publish({ env = process.env, run: start = run, log = console.log } = {}) {
  const packed = await start('npx', [...VSCE, 'package', '--no-dependencies', '--skip-license', '--out', VSIX], env)
  if (packed !== 0) throw new Error('The package could not be made; nothing was published.')
  const done = []
  if (env.VSCE_PAT) {
    if ((await start('npx', [...VSCE, 'publish', '--packagePath', VSIX], env)) !== 0) {
      throw new Error('The Visual Studio Marketplace refused the package.')
    }
    done.push('marketplace')
  }
  if (env.OVSX_PAT) {
    if ((await start('npx', [...OVSX, 'publish', VSIX], env)) !== 0) {
      throw new Error('Open VSX refused the package.')
    }
    done.push('open-vsx')
  }
  if (!done.length) {
    log('No VSCE_PAT or OVSX_PAT is set, so nothing was published. The package is in anka-code.vsix.')
  }
  return { packed: true, published: done }
}

module.exports = { publish, VSIX }

if (require.main === module) {
  publish().catch((error) => {
    console.error(error.message)
    process.exit(1)
  })
}
