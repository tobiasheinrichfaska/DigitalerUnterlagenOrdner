// DOM-wiring tests for the vanilla PDF-Tool filing dialog (the React surface has its own
// DatevFileDialog.test.jsx; the shared pure logic is in datevFiling.test.js). jsdom env.
import { describe, it, expect, afterEach, beforeEach } from 'vitest'
import { openFileDialog } from './fileDialog'

// The dialog follows the organizer's stored UI language; these assertions use the German source text.
beforeEach(() => { localStorage.setItem('beleg.lang', 'de') })

// Close any still-open dialog (Escape) so its document-level keydown listener doesn't leak.
afterEach(() => { document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); document.body.innerHTML = '' })

const CLIENTS = [
  { guid: 'g1', number: '10001', name: 'Alpha AG' },
  { guid: 'g2', number: '10002', name: 'Beta GmbH' },
]
const PLACEMENTS = [{ id: 177, name: 'Stammakte', registers: [{ id: 461, name: 'Korrespondenz' }] }]

const open = (extra = {}) => openFileDialog({ clients: CLIENTS, placements: PLACEMENTS, currentYear: 2026, ...extra })
const q = (sel) => document.querySelector(sel)
const fileBtn = () => [...document.querySelectorAll('button')].find((b) => b.textContent === 'Ablegen')
const cancelBtn = () => [...document.querySelectorAll('button')].find((b) => b.textContent === 'Abbrechen')

describe('openFileDialog (vanilla PDF-Tool dialog)', () => {
  it('renders a real aria-modal dialog and disables Ablegen until a client is chosen', () => {
    open({ defaultName: 'Beleg' })                          // name prefilled → only the client is missing
    const modal = q('[role="dialog"]')
    expect(modal.getAttribute('aria-modal')).toBe('true')   // real attribute, not an expando
    expect(fileBtn().disabled).toBe(true)
    q('select[aria-label="Mandant"]').value = 'g2'
    q('select[aria-label="Mandant"]').dispatchEvent(new Event('change'))
    expect(fileBtn().disabled).toBe(false)
  })

  // Regression — the "pdf lacks Name when saving to datev" bug: a client without a Bezeichnung
  // must keep Ablegen disabled; the name (prefilled from defaultName) carries through as description.
  it('requires a Bezeichnung; prefills it from defaultName and carries it as description', async () => {
    const p = open()                                        // no defaultName → name empty
    q('select[aria-label="Mandant"]').value = 'g2'
    q('select[aria-label="Mandant"]').dispatchEvent(new Event('change'))
    expect(fileBtn().disabled).toBe(true)                   // client chosen but no name → refused
    const desc = q('input[aria-label="Bezeichnung"]')
    desc.value = 'Stromrechnung'; desc.dispatchEvent(new Event('input'))
    expect(fileBtn().disabled).toBe(false)
    fileBtn().click()
    await expect(p).resolves.toEqual({ clientGuid: 'g2', description: 'Stromrechnung' })
  })

  it('gives the focus back to where it came from (audit round 84)', async () => {
    const button = document.body.appendChild(document.createElement('button'))
    button.focus()
    const asked = open()
    expect(document.activeElement).not.toBe(button)
    cancelBtn().click()
    await asked
    expect(document.activeElement).toBe(button)
  })

  it('auto-selects the only client so Ablegen enables without clicking it', () => {
    // Regression — "one client won't activate save": a sole match must auto-select (a 1-option
    // listbox doesn't fire change on click in WebView2).
    openFileDialog({ clients: [{ guid: 'only', number: '10001', name: 'Einzige GmbH' }],
      placements: PLACEMENTS, currentYear: 2026, defaultName: 'Beleg' })
    expect(q('select[aria-label="Mandant"]').value).toBe('only')
    expect(fileBtn().disabled).toBe(false)
  })

  it('search narrows the client options', () => {
    open()
    const search = q('input[aria-label="Mandant suchen"]')
    search.value = 'beta'
    search.dispatchEvent(new Event('input'))
    const opts = q('select[aria-label="Mandant"]').querySelectorAll('option')
    expect(opts).toHaveLength(1)
    expect(opts[0].textContent).toBe('10002 — Beta GmbH') // two clients may share a name
  })

  it('register stays disabled until a folder with registers is chosen, and resets on folder change', () => {
    open()
    const reg = q('select[aria-label="Register"]')
    expect(reg.disabled).toBe(true)
    const folder = q('select[aria-label="Ordner"]')
    folder.value = '177'; folder.dispatchEvent(new Event('change'))
    expect(reg.disabled).toBe(false)
    expect([...reg.options].some((o) => o.textContent === 'Korrespondenz')).toBe(true)
  })

  it('lists folders and registers by name (audit round 91)', () => {
    open()
    const names = (label) => [...q(`select[aria-label="${label}"]`).options].map((o) => o.textContent)
    expect(names('Ordner')).toEqual(['— ohne —', 'Stammakte'])
    q('select[aria-label="Ordner"]').value = '177'
    q('select[aria-label="Ordner"]').dispatchEvent(new Event('change'))
    expect(names('Register')).toEqual(['— ohne —', 'Korrespondenz'])
  })

  it('a register of the folder chosen before is not filed (audit round 83: untested)', async () => {
    const answer = open({ defaultName: 'Beleg', placements: [...PLACEMENTS, { id: 178, name: 'Steuern', registers: [{ id: 470, name: 'ESt' }] }] })
    const pick = (label, value) => {
      const field = q(`select[aria-label="${label}"]`)
      field.value = value
      field.dispatchEvent(new Event('change'))
    }
    pick('Mandant', 'g1')
    pick('Ordner', '177')
    pick('Register', '461')
    pick('Ordner', '178')
    expect(q('select[aria-label="Register"]').value).toBe('')
    fileBtn().click()
    await expect(answer).resolves.toEqual({ clientGuid: 'g1', description: 'Beleg', folderId: 178 })
  })

  it('resolves the built opts on confirm', async () => {
    const p = open({ defaultName: 'Beleg' })
    q('select[aria-label="Mandant"]').value = 'g1'
    q('select[aria-label="Mandant"]').dispatchEvent(new Event('change'))
    q('select[aria-label="Veranlagungsjahr"]').value = '2025'
    q('select[aria-label="Veranlagungsjahr"]').dispatchEvent(new Event('change'))
    q('select[aria-label="Veranlagungsmonat"]').value = '3'
    q('select[aria-label="Veranlagungsmonat"]').dispatchEvent(new Event('change'))
    fileBtn().click()
    await expect(p).resolves.toEqual({ clientGuid: 'g1', description: 'Beleg', fiscalYear: 2025, fiscalMonth: 3 })
    expect(q('[role="dialog"]')).toBeNull()   // dialog removed from the DOM
  })

  it('a month needs a year, whichever is chosen first (audit round 93)', () => {
    open({ defaultName: 'Beleg' })
    const choose = (label, value) => { const s = q(`select[aria-label="${label}"]`); s.value = value; s.dispatchEvent(new Event('change')) }
    choose('Mandant', 'g1')
    choose('Veranlagungsmonat', '3')
    expect(fileBtn().disabled).toBe(true)
    expect(q('[role="dialog"]').textContent).toContain('Monat ohne Jahr')
    choose('Veranlagungsjahr', '2025')
    expect(fileBtn().disabled).toBe(false)
    expect(q('[role="dialog"]').textContent).not.toContain('Monat ohne Jahr')
  })

  it('the second click of a double click does not close it, a click of its own does (audit round 57)', async () => {
    const answer = open()
    const backdrop = document.querySelector('.pdftool-modal-backdrop')
    backdrop.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 2 }))
    expect(document.querySelector('.pdftool-modal-backdrop')).toBe(backdrop)
    backdrop.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }))
    expect(await answer).toBeNull()
  })

  it('resolves null on cancel and on Escape', async () => {
    const p1 = open()
    cancelBtn().click()
    await expect(p1).resolves.toBeNull()
    const p2 = open()
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await expect(p2).resolves.toBeNull()
  })
})
