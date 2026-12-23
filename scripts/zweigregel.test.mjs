// Run: node --test scripts/zweigregel.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { zweigregel } from './zweigregel.mjs'

const REPO = 'o/r'
const base = { repo: REPO, quellRepo: REPO }

test('test -> master is allowed', () => {
  assert.equal(zweigregel({ ...base, ziel: 'master', quelle: 'test' }).ok, true)
})

test('a feature branch into master is refused', () => {
  const r = zweigregel({ ...base, ziel: 'master', quelle: 'fix/x' })
  assert.equal(r.ok, false)
  assert.match(r.meldung, /„test“/)
})

test('a branch named test from a fork into master is refused', () => {
  assert.equal(zweigregel({ repo: REPO, quellRepo: 'evil/r', ziel: 'master', quelle: 'test' }).ok, false)
})

test('master into master is refused', () => {
  assert.equal(zweigregel({ ...base, ziel: 'master', quelle: 'master' }).ok, false)
})

test('any branch into test is not restricted', () => {
  assert.equal(zweigregel({ ...base, ziel: 'test', quelle: 'fix/x' }).ok, true)
})

test('a target named like an Object.prototype member is not restricted (no crash)', () => {
  for (const ziel of ['constructor', 'toString', '__proto__']) {
    assert.equal(zweigregel({ ...base, ziel, quelle: 'fix/x' }).ok, true)
  }
})

test('CLI exit code follows the verdict (the CI job relies on it)', () => {
  const script = fileURLToPath(new URL('./zweigregel.mjs', import.meta.url))
  const run = (quelle) => spawnSync(process.execPath, [script], {
    env: { ...process.env, PR_ZIEL: 'master', PR_QUELLE: quelle, REPO, PR_QUELL_REPO: REPO },
  }).status
  assert.equal(run('test'), 0)
  assert.equal(run('fix/x'), 1)
})
