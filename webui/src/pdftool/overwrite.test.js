import { describe, it, expect, afterEach, beforeEach } from 'vitest'
import { savePdf } from './overwrite.js'
import { openOverwriteDialog } from './overwriteDialog.js'

const ASK = { ok: false, code: 'confirm_overwrite', path: 'C:\\x\\scan.pdf', name: 'scan.pdf', backup: 'scan.pdf.original.bak' }
const SAVED = { ok: true, local_saved: 'p', local_error: null }

function fakeBridge(answers = {}) {
  const calls = []
  const make = (name, fallback) => async (...args) => { calls.push([name, ...args]); return answers[name] ?? fallback }
  return {
    calls,
    save_pdf_bytes: make('save_pdf_bytes', ASK),
    overwrite_original_pdf: make('overwrite_original_pdf', SAVED),
    save_pdf_as: make('save_pdf_as', SAVED),
  }
}
const run = (bridge, choice) => savePdf({ bridge, session: 's', b64: 'QQ==', ask: async () => choice })

beforeEach(() => { localStorage.setItem('beleg.lang', 'de') })
afterEach(() => { document.body.innerHTML = ''; localStorage.clear() })

describe('savePdf', () => {
  it('passes a normal answer through without asking', async () => {
    const bridge = fakeBridge({ save_pdf_bytes: SAVED })
    const res = await savePdf({ bridge, session: 's', b64: 'QQ==', ask: () => { throw new Error('asked') } })
    expect(res).toBe(SAVED)
  })
  it('overwrite → sends the confirmed path', async () => {
    const bridge = fakeBridge()
    expect(await run(bridge, 'overwrite')).toBe(SAVED)
    expect(bridge.calls[1]).toEqual(['overwrite_original_pdf', 's', ASK.path, 'QQ=='])
  })
  it('save as → native dialog of the host', async () => {
    const bridge = fakeBridge()
    await run(bridge, 'saveas')
    expect(bridge.calls[1]).toEqual(['save_pdf_as', 's', 'QQ=='])
  })
  it('save as onto the original asks again', async () => {
    const bridge = fakeBridge({ save_pdf_as: ASK })
    const choices = ['saveas', null]
    const res = await savePdf({ bridge, session: 's', b64: 'QQ==', ask: async () => choices.shift() })
    expect(res).toEqual({ ok: false, error: 'cancelled' })
    expect(choices).toEqual([])
  })
  it('cancel → nothing further is called', async () => {
    const bridge = fakeBridge()
    expect(await run(bridge, null)).toEqual({ ok: false, error: 'cancelled' })
    expect(bridge.calls.length).toBe(1)
  })
})

describe('openOverwriteDialog', () => {
  const button = (name) => [...document.querySelectorAll('button')].find((b) => b.textContent === name)
  it.each([['Überschreiben', 'overwrite'], ['Speichern unter…', 'saveas'], ['Abbrechen', null]])(
    '%s resolves to %s and removes the dialog', async (label, value) => {
      const p = openOverwriteDialog(ASK)
      expect(document.querySelector('[role="dialog"]').textContent).toContain(ASK.backup)
      button(label).click()
      expect(await p).toBe(value)
      expect(document.querySelector('[role="dialog"]')).toBeNull()
    })
  it('promises no backup when none will be made (audit round 22)', async () => {
    const p = openOverwriteDialog({ ...ASK, backup: null })
    expect(document.querySelector('[role="dialog"]').textContent).toContain('Es wird keine Sicherungskopie angelegt.')
    button('Abbrechen').click()
    await p
  })
  it('Escape cancels', async () => {
    const p = openOverwriteDialog(ASK)
    document.querySelector('#ow-overlay').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    expect(await p).toBeNull()
  })
})
