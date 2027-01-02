// Saving over an opened plain PDF: the core answers 'confirm_overwrite'; the organizer only
// shows the dialog and sends the choice back. Mocked pywebview bridge.
import { describe, it, expect, afterEach, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import App from './App'

const TREE = {
  id: 'root', name: 'scan', is_folder: true, datev: null,
  children: [{ id: 'A', name: 'alpha', is_folder: false, pdf_length: 1, has_source: true, children: [] }],
}
const ASK = {
  ok: false, code: 'confirm_overwrite', path: 'C:\\x\\scan.pdf', name: 'scan.pdf',
  backup: 'scan.pdf.original.bak', error: 'x',
}

function installApi(overrides = {}) {
  const calls = []
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    open: () => ({ ok: true, session: 's', tree: TREE, can_undo: false, can_redo: false }),
    page_count: () => ({ ok: true, count: 0 }),
    page_dims: () => ({ ok: true, dims: [] }),
    render_window: () => ({ ok: true, pages: [] }),
    save_info: () => ({ ok: true, has_alternatives: false }),
    save_file: () => ASK,
    datev_status: () => ({ ok: true, datev_mode: false }),
  }
  window.pywebview = {
    api: new Proxy({}, {
      get(_t, prop) {
        if (typeof prop !== 'string' || prop === 'then') return undefined
        return (...args) => { calls.push({ method: prop, args }); return (overrides[prop] || base[prop] || (() => ({ ok: true })))(...args) }
      },
    }),
  }
  return calls
}

const callsOf = (calls, m) => calls.filter((c) => c.method === m)

async function saveOnce(overrides) {
  const calls = installApi(overrides)
  render(<App />)
  await screen.findByText(/alpha/)
  fireEvent.click(screen.getByRole('button', { name: /^Speichern/ }))
  const dialog = await screen.findByRole('dialog', { name: /Originaldatei überschreiben/ })
  return { calls, dialog }
}

beforeEach(() => { try { localStorage.clear() } catch { /* ignore */ } })
afterEach(() => { delete window.pywebview })

describe('overwriting an opened plain PDF', () => {
  it('promises no backup when none will be made (audit round 22: skipped after a redaction)', async () => {
    const { dialog } = await saveOnce({ save_file: () => ({ ...ASK, backup: null }) })
    expect(dialog.textContent).toContain('Es wird keine Sicherungskopie angelegt.')
    expect(dialog.textContent).not.toContain('Vorher wird')
  })

  it('names the file and the backup and offers three choices', async () => {
    const { dialog } = await saveOnce()
    expect(dialog.textContent).toContain('scan.pdf')
    expect(dialog.textContent).toContain('scan.pdf.original.bak')
    for (const name of ['Überschreiben', 'Speichern unter…', 'Abbrechen']) {
      expect(screen.getByRole('button', { name })).toBeInTheDocument()
    }
    expect(screen.getByRole('button', { name: 'Speichern unter…' })).toHaveFocus() // Enter never overwrites (audit round 92)
  })

  it.each([
    ['Esc', (dialog) => fireEvent.keyDown(dialog, { key: 'Escape' })],
    ['a click beside it', (dialog) => { fireEvent.mouseDown(dialog.parentElement); fireEvent.click(dialog.parentElement) }],
    ['„Abbrechen“', () => fireEvent.click(screen.getByRole('button', { name: 'Abbrechen' }))],
  ])('%s closes the question and writes nothing', async (_how, leave) => {
    const { calls, dialog } = await saveOnce()
    const before = calls.length
    leave(dialog)
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(calls.slice(before).filter((c) => /save|overwrite/.test(c.method))).toEqual([])
  })

  it('„Überschreiben“ sends the confirmed path and reports the save', async () => {
    const { calls } = await saveOnce({ overwrite_original: () => ({ ok: true, session: 's', path: ASK.path }) })
    fireEvent.click(screen.getByRole('button', { name: 'Überschreiben' }))
    await screen.findByText(/Gespeichert/)
    expect(callsOf(calls, 'overwrite_original')[0].args).toEqual(['s', ASK.path, true])
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('a failed backup is shown', async () => {
    await saveOnce({
      overwrite_original: () => ({ ok: false, error: 'Die Sicherungskopie konnte nicht angelegt werden – die Originaldatei wurde nicht überschrieben: voll' }),
    })
    fireEvent.click(screen.getByRole('button', { name: 'Überschreiben' }))
    expect(await screen.findByText(/Sicherungskopie konnte nicht angelegt werden/)).toBeInTheDocument()
  })

  it('„Speichern unter…“ opens the save-as flow and never confirms', async () => {
    const { calls } = await saveOnce({ save_file_as: () => ({ ok: true, session: 's', path: 'C:\\x\\neu.belegtool' }) })
    fireEvent.click(screen.getByRole('button', { name: 'Speichern unter…' }))
    await waitFor(() => expect(callsOf(calls, 'save_file_as').length).toBe(1))
    expect(callsOf(calls, 'overwrite_original').length).toBe(0)
  })

  it('„Abbrechen“ writes nothing', async () => {
    const { calls } = await saveOnce()
    fireEvent.click(screen.getByRole('button', { name: 'Abbrechen' }))
    await act(async () => {})
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(callsOf(calls, 'overwrite_original').length).toBe(0)
    expect(callsOf(calls, 'save_file').length).toBe(1)
  })
})
