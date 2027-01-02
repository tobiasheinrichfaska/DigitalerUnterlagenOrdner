// A damaged file is refused with a reason and a repair OFFER; nothing is repaired
// without the user's confirmation, and the repaired document arrives unsaved.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'
import { LanguageProvider } from './i18n/LanguageProvider'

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

  describe('several files chosen in the import dialog, all refused (audit round 94)', () => {
    const CUT = 'halb.pdf: Datei ist unvollständig (PDF-Ende fehlt)'
    const answer = { ok: false, error: `leer.pdf: Datei ist leer; ${CUT}`, repair: [{ token: 'tok', name: 'halb.pdf', reason: CUT }] }
    const run = async (repair) => {
      const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
      const calls = installApi({ import_dialog: () => answer, repair_file: () => repair })
      render(<App />)
      await screen.findByText(/beleg/)
      fireEvent.click(screen.getByRole('button', { name: 'Importieren' }))
      await waitFor(() => expect(of(calls, 'repair_file')).toHaveLength(1))
      expect(confirm.mock.calls[0][0]).toContain(CUT)
      expect(confirm.mock.calls[0][0]).not.toContain('leer.pdf') // the question is about one file
    }
    const message = () => document.querySelector('p.error').textContent

    it('a repair that fails takes the place of its own reason, the other file stays named', async () => {
      await run({ ok: false, error: 'halb.pdf: Reparatur fehlgeschlagen (Datei ist zu stark beschädigt)' })
      await waitFor(() => expect(message()).toContain('leer.pdf: Datei ist leer; halb.pdf: Reparatur fehlgeschlagen'))
      expect(message()).not.toContain('unvollständig')
    })

    it('the repaired copy opens in this window: the other file is still named', async () => {
      await run(doc([repairedLeaf], { dirty: true, warning: '1 Seite fehlt' }))
      await screen.findByText(/repariertes Blatt/)
      await waitFor(() => expect(message()).toContain('leer.pdf: Datei ist leer'))
      expect(message()).toContain('Datei beschädigt geladen')
      expect(message()).not.toContain('unvollständig')
    })

    it('a repair that fails in another language: each file is named once (audit round 95)', async () => {
      localStorage.setItem('beleg.lang', 'en-US')
      const late = { ...answer, error: `${CUT}; kaputt.belegtool: Datei beschädigt – nicht importiert: Dokumentstruktur fehlt` }
      vi.spyOn(window, 'confirm').mockReturnValue(true)
      installApi({ import_dialog: () => late, repair_file: () => ({ ok: false, error: 'halb.pdf: Reparatur fehlgeschlagen (Datei ist zu stark beschädigt)' }) })
      render(<LanguageProvider><App /></LanguageProvider>)
      await screen.findByText(/beleg/)
      fireEvent.click(screen.getByRole('button', { name: 'Import' }))
      await waitFor(() => expect(message()).toMatch(/^⚠ halb\.pdf: repair failed .*; kaputt\.belegtool: file damaged/))
      expect(message().split('halb.pdf')).toHaveLength(2)
      localStorage.removeItem('beleg.lang')
    })

    it('a repair that breaks off repeats nothing', async () => {
      await run({ ok: false, error: 'cancelled' })
      await waitFor(() => expect(message()).toContain(CUT))
      expect(message().split('leer.pdf')).toHaveLength(2)
    })
  })

  it('a file name with „; “ in it: nothing of its refusal stays after the repair (audit round 95)', async () => {
    const reason = 'a; b.pdf: Datei ist unvollständig (PDF-Ende fehlt)'
    installApi({
      open_file: () => ({ ok: false, error: reason, repair: [{ token: 'tok', name: 'a; b.pdf', reason }] }),
      repair_file: () => doc([repairedLeaf], { dirty: true, warning: '1 Seite fehlt' }),
    })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Öffnen' }))
    await screen.findByText(/repariertes Blatt/)
    await waitFor(() => expect(document.querySelector('p.error').textContent).toMatch(/^⚠ Datei beschädigt geladen: 1 Seite fehlt — [^;]*$/))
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
