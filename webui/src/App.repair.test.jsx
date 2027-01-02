// A damaged file is refused with a reason and a repair OFFER; nothing is repaired
// without the user's confirmation, and the repaired document arrives unsaved.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'

const leaf = { id: 'L', name: 'beleg', is_folder: false, pdf_length: 1, has_source: true, children: [] }
const repairedLeaf = { ...leaf, id: 'R', name: 'repariertes Blatt' }
const doc = (children, extra = {}) => ({
  ok: true, session: 's', can_undo: false, can_redo: false,
  tree: { id: 'root', name: 'Dok', is_folder: true, children }, ...extra,
})
const refused = {
  ok: false, error: 'x.pdf: Datei ist zugleich PDF und ZIP-Archiv', repair: [{ token: 'tok', name: 'x.pdf' }],
}

function installApi(overrides = {}) {
  const calls = []
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    open: () => doc([leaf]),
    open_file: () => refused,
    repair_file: () => doc([repairedLeaf], { dirty: true, notice: 'Reparierte Kopie – noch nicht gespeichert. Die Originaldatei wurde nicht verändert.' }),
    page_count: () => ({ ok: true, count: 1 }),
    page_dims: () => ({ ok: true, dims: [] }),
    render_window: () => ({ ok: true, pages: [] }),
    compress_options: () => ({ ok: true, options: [], original_size: 100 }),
  }
  window.pywebview = {
    api: new Proxy({}, {
      get(_t, prop) {
        if (typeof prop !== 'string' || prop === 'then') return undefined
        return (...args) => {
          calls.push({ method: prop, args })
          return Promise.resolve((overrides[prop] || base[prop] || (() => ({ ok: true })))(...args))
        }
      },
    }),
  }
  return calls
}

const of = (calls, method) => calls.filter((c) => c.method === method)
const openButton = () => screen.getByRole('button', { name: /^Öffnen/ })

beforeEach(() => { localStorage.setItem('beleg.lang', 'de') })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks(); localStorage.clear() })

describe('repair offer for refused files', () => {
  it('repairs after the user confirms and marks the copy unsaved', async () => {
    const calls = installApi()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<App />)
    await screen.findByText(/beleg/)
    fireEvent.click(openButton())
    await screen.findByText(/repariertes Blatt/)
    expect(confirm.mock.calls[0][0]).toContain('x.pdf')
    expect(confirm.mock.calls[0][0]).toContain('PDF und ZIP-Archiv')
    expect(of(calls, 'repair_file')[0].args).toEqual(['tok', 's'])
    await waitFor(() => expect(of(calls, 'set_dirty').at(-1).args[0]).toBe(true))
  })

  it('does nothing when the offer is declined', async () => {
    const calls = installApi()
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    render(<App />)
    await screen.findByText(/beleg/)
    fireEvent.click(openButton())
    await screen.findByText(/PDF und ZIP-Archiv/)
    expect(of(calls, 'repair_file')).toHaveLength(0)
  })

  it('shows why a repair failed', async () => {
    installApi({ repair_file: () => ({ ok: false, error: 'x.pdf: Reparatur fehlgeschlagen (Datei ist zu stark beschädigt)' }) })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<App />)
    await screen.findByText(/beleg/)
    fireEvent.click(openButton())
    const message = await screen.findByText(/Reparatur fehlgeschlagen/)
    expect(message).not.toHaveTextContent('ZIP-Archiv') // that was just read in the question
  })

  it('offers the repair for a damaged startup file in an otherwise empty window', async () => {
    const calls = installApi({
      config: () => ({ ok: true, startup_path: 'C:\\x.pdf' }),
      open: (_s, path) => (path ? refused : doc([])),
    })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<App />)
    await screen.findByText(/repariertes Blatt/)
    expect(of(calls, 'repair_file')[0].args).toEqual(['tok', 's'])
  })

  it('says why a startup file was refused (audit round 92)', async () => {
    installApi({
      config: () => ({ ok: true, startup_path: 'C:\\x.pdf' }),
      open: (_s, path) => (path ? { ok: false, error: 'x.pdf: Datei ist leer' } : doc([])),
    })
    render(<App />)
    expect(await screen.findByText(/Datei ist leer/)).toBeInTheDocument()
  })
})
