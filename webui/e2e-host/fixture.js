// Playwright side of the TEST-ONLY host shim (tests/e2e_host/server.py): one Python
// process per test, the real HostApi behind window.pywebview.api, fake native dialogs.
import { test as base, expect } from '@playwright/test'
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import path from 'node:path'
import readline from 'node:readline'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')

function python() {
  if (process.env.BELEG_PYTHON) return process.env.BELEG_PYTHON
  const venv = path.join(ROOT, '.build_venv', 'Scripts', 'python.exe')
  if (existsSync(venv)) return venv
  return process.platform === 'win32' ? 'python' : 'python3'
}

// Runs in the page before the app: the same plain object of functions pywebview builds.
function installBridge({ token, uid, methods }) {
  const call = async (method, args) => {
    const res = await fetch(`/api/${method}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Beleg-Token': token },
      body: JSON.stringify({ uid, args }),
    })
    const body = await res.json()
    if (!res.ok) throw new Error(body.error)
    return body.result
  }
  window.pywebview = { api: Object.fromEntries(methods.map((m) => [m, (...args) => call(m, args)])) }
}

class Host {
  constructor(context) {
    this.context = context
    this.child = null
    this.info = null
    this.stderr = ''
    this.errors = [] // uncaught page errors of every window
    this.opened = new Map() // uid -> page
    this.timers = []
  }

  async start() {
    this.child = spawn(python(), ['-X', 'utf8', path.join(ROOT, 'tests', 'e2e_host', 'server.py')], { cwd: ROOT })
    this.child.stderr.on('data', (d) => { this.stderr = (this.stderr + d).slice(-20000) })
    // a shim that goes away on its own only shows as "connection refused": say why
    this.child.once('close', (code, signal) => {
      if (!this.stopping) console.log(`host shim ended early (code ${code}, signal ${signal})\n${this.stderr}`)
    })
    const line = await new Promise((resolve, reject) => {
      const lines = readline.createInterface({ input: this.child.stdout })
      lines.once('line', resolve)
      this.child.once('error', reject)
      this.child.once('exit', (code) => reject(new Error(`host shim exited with ${code}\n${this.stderr}`)))
    })
    this.info = JSON.parse(line)
    this.baseURL = `http://${this.info.host}:${this.info.port}`
  }

  async stop() {
    this.timers.forEach(clearInterval)
    if (!this.child || this.child.exitCode !== null) return
    const gone = new Promise((resolve) => this.child.once('exit', resolve))
    this.stopping = true
    this.child.stdin.end() // the shim removes its temp directory and ends
    await gone
  }

  async control(op, body = {}) {
    const res = await fetch(`${this.baseURL}/control/${op}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Beleg-Token': this.info.token },
      body: JSON.stringify(body),
    })
    const out = await res.json()
    if (!res.ok) throw new Error(`control ${op}: ${out.error}`)
    return out.result
  }

  sample(name) { return this.control('sample', { name }) }
  // the next native file dialog returns these files (null = the user cancels)
  chooseFiles(names) { return this.control('answer', { kind: 'file', value: names }) }
  answerConfirm(value) { return this.control('answer', { kind: 'confirm', value }) }
  dialogs() { return this.control('log') }
  inspect(name) { return this.control('inspect', { name }) }
  windows() { return this.control('windows') }
  files() { return this.control('files') }
  compressions() { return this.control('compressions') }
  // a second app start (fresh caches); returns the new app's first page
  async restart() {
    await this.control('restart')
    return (await this.openNewWindow()).page
  }
  async window(uid) { return (await this.windows()).find((w) => w.uid === uid) }

  // show the page of a window Python created (first window, "Im PDF-Tool öffnen", ...)
  async open(uid) {
    const win = await this.window(uid)
    const page = await this.context.newPage()
    page.on('pageerror', (e) => this.errors.push(`${uid}: ${e}`))
    await page.addInitScript(installBridge, { token: this.info.token, uid, methods: win.methods })
    await page.goto(`${this.baseURL}/${win.page}`)
    // forward HostApi's evaluate_js calls (they go through CDP, so the CSP does not apply)
    let busy = false
    this.timers.push(setInterval(async () => {
      if (busy || page.isClosed()) return
      busy = true
      try {
        for (const script of await this.control('scripts', { uid })) await page.evaluate(script)
      } catch { /* window or page just closed */ }
      busy = false
    }, 100))
    this.opened.set(uid, page)
    return page
  }

  // wait for a window that was not there before and show it
  async openNewWindow() {
    let uid
    await expect.poll(async () => {
      uid = (await this.windows()).map((w) => w.uid).find((u) => !this.opened.has(u))
      return !!uid
    }).toBe(true)
    return { uid, page: await this.open(uid) }
  }

  // the window's X button; false = the close guard kept it open
  async close(uid) {
    const closed = await this.control('close', { uid })
    if (closed) await this.opened.get(uid)?.close()
    return closed
  }
}

export const test = base.extend({
  locale: 'de-DE',
  host: async ({ context }, provide, testInfo) => {
    const host = new Host(context)
    try {
      await host.start()
      await provide(host)
      // an unqueued dialog or a page error must never pass unnoticed
      expect((await host.dialogs()).filter((d) => d.unanswered), 'dialogs nobody answered').toEqual([])
      expect(host.errors, 'uncaught page errors').toEqual([])
    } finally {
      if (testInfo.status !== testInfo.expectedStatus && host.stderr) {
        await testInfo.attach('host-shim-stderr', { body: host.stderr, contentType: 'text/plain' })
      }
      await host.stop()
    }
  },
})

export { expect }
