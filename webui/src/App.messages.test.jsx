// What the two message lines say must fit together and must not lose a refusal (audit round 27).
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'
import { LanguageProvider } from './i18n/LanguageProvider'

const leaf = (id, name, extra = {}) => ({ id, name, is_folder: false, pdf_length: 1, has_source: true, children: [], ...extra })
const doc = (children, extra = {}, root = {}) => ({ ok: true, session: 's', can_undo: false, can_redo: false,
  tree: { id: 'root', name: 'Dok', is_folder: true, children, ...root }, ...extra })

function installApi(overrides) {
  const calls = []
  const base = { config: () => ({ ok: true, default_dpi: 150 }), open: () => doc([leaf('A', 'eins')]),
    page_dims: () => ({ ok: true, dims: [] }), render_window: () => ({ ok: true, pages: [] }),
    compress_options: () => ({ ok: true, options: [] }), save_info: () => ({ ok: true }), ...overrides }
  window.pywebview = { api: new Proxy({}, { get(_t, prop) {
    if (typeof prop !== 'string' || prop === 'then') return undefined
    return async (...args) => { calls.push(prop); return (base[prop] || (() => ({ ok: true })))(...args) }
  } }) }
  return calls
}
const error = () => document.querySelector('p.error').textContent
const notice = () => document.querySelector('p.notice').textContent
const drop = (...names) => fireEvent.drop(window, { dataTransfer: { files: names.map((n) => new File(['a'], n)), types: ['Files'] } })
const locked = (name) => ({ ok: false, error: `${name}: Datei ist passwortgeschützt` })
const nth = (calls, method) => calls.filter((c) => c === method).length

beforeEach(() => { localStorage.setItem('beleg.lang', 'de'); vi.spyOn(window, 'confirm').mockReturnValue(true) })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks(); localStorage.clear() })

describe('success and failure do not stand side by side', () => {
  it('DATEV write-back refused, then done', async () => {
    let n = 0
    installApi({ open: () => doc([leaf('A', 'eins')], {}, { datev: { doc_guid: 'g', file_id: 1 } }),
      datev_status: () => ({ ok: true, datev_mode: true, connected: true }), save_file: () => ({ ok: true, dirty: false }),
      save_to_datev: () => (n++ ? { ok: true, verdict: 'ok' } : { ok: false, verdict: 'locked' }) })
    render(<App />)
    const button = await screen.findByText('Nach DATEV zurückschreiben')
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    await waitFor(() => expect(notice()).toContain('Gespeichert'))
    expect(error()).toMatch(/DATEV/) // the refusal stays readable next to the local save
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    await waitFor(() => expect(notice()).toContain('Nach DATEV zurückgeschrieben'))
    expect(error()).toBe('')
  })

  it('saved, then a save fails', async () => {
    let n = 0
    const calls = installApi({ save_file: () => (n++ ? { ok: false, error: 'Zugriff verweigert' } : { ok: true, dirty: false }) })
    render(<App />)
    await screen.findByText(/eins/)
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(notice()).toContain('Gespeichert'))
    await waitFor(() => {
      if (nth(calls, 'save_file') < 2) fireEvent.keyDown(window, { key: 's', ctrlKey: true })
      expect(error()).toContain('Zugriff verweigert')
    })
    expect(notice()).toBe('')
  })
})

describe('dropped files: a refusal survives', () => {
  it('the success of a drop that runs at the same time', async () => {
    let release
    const gate = new Promise((resolve) => { release = resolve })
    const calls = installApi({ import_bytes: async (_s, name) => {
      if (name !== 'gut.pdf') return locked(name)
      await gate
      return doc([leaf('A', 'eins'), leaf('B', 'neu')])
    } })
    render(<App />)
    await screen.findByText(/eins/)
    drop('gut.pdf')
    await waitFor(() => expect(nth(calls, 'import_bytes')).toBe(1))
    drop('geheim.pdf')
    await waitFor(() => expect(error()).toContain('geheim.pdf'))
    release()
    await screen.findByText(/neu/)
    await waitFor(() => expect(error()).toContain('Teilweise importiert — geheim.pdf: Datei ist passwortgeschützt'))
  })

  it('the repaired copy of another file that opens in this empty window', async () => {
    installApi({ open: () => doc([]),
      import_bytes: (_s, name) => (name === 'a.pdf'
        ? { ok: false, error: 'a.pdf: Datei ist unvollständig (PDF-Ende fehlt)', repair: [{ token: 't', name }] } : locked(name)),
      repair_file: () => doc([leaf('R', 'repariert')], { dirty: true, warning: 'x: ungültige Tags verworfen' }) })
    render(<App />)
    await waitFor(() => expect(screen.getByRole('heading').textContent).toContain('Dok'))
    drop('a.pdf', 'geheim.pdf')
    await screen.findByText(/repariert/)
    await waitFor(() => expect(error()).toContain('geheim.pdf: Datei ist passwortgeschützt'))
    expect(error()).toContain('Datei beschädigt geladen') // and the repaired copy's own warning
    expect(error()).not.toContain('a.pdf: Datei ist unvollständig')
  })

  it('every part is translated on its own', async () => {
    localStorage.setItem('beleg.lang', 'en-US')
    const calls = installApi({ import_bytes: (_s, name) => (name === 'c.belegtool'
      ? { ok: false, error: 'c.belegtool: Datei beschädigt – nicht importiert: x: ungültige Tags verworfen' } : locked(name)) })
    render(<LanguageProvider><App /></LanguageProvider>)
    await screen.findByText(/eins/)
    drop('a.pdf', 'c.belegtool')
    await waitFor(() => expect(nth(calls, 'import_bytes')).toBe(2))
    await waitFor(() => expect(error()).toContain('c.belegtool'))
    expect(error()).not.toMatch(/passwortgeschützt|beschädigt/)
  })
})

describe('renaming in the group-by-tag view', () => {
  it('F2 opens exactly one field for an entry that is listed twice, on the row in use', async () => {
    installApi({ open: () => doc([leaf('A', 'eins', { tags: ['x', 'y'] })]) })
    render(<App />)
    await screen.findByText(/eins/)
    fireEvent.click(await screen.findByLabelText('Nach Tag gruppieren'))
    const rows = await waitFor(() => { const r = screen.getAllByRole('treeitem').filter((el) => /eins/.test(el.textContent)); expect(r).toHaveLength(2); return r })
    for (const row of rows) {
      row.focus()
      fireEvent.click(row)
      fireEvent.keyDown(row, { key: 'F2' })
      expect(document.querySelectorAll('.rename-input')).toHaveLength(1)
      expect(row.querySelector('.rename-input')).not.toBeNull()
      fireEvent.keyDown(row.querySelector('.rename-input'), { key: 'Escape' })
    }
  })
})

describe('input right after the document appears', () => {
  // The handlers used to be bound a moment AFTER the paint (passive effect): a key or a drop in
  // between was lost (seen as two red tests on a slow Windows runner).
  const onFirstRow = (action) => {
    const observer = new MutationObserver(() => {
      if (!document.querySelector('[role="treeitem"]')) return
      observer.disconnect()
      action()
    })
    observer.observe(document.body, { childList: true, subtree: true })
  }

  it('Ctrl+S is handled', async () => {
    const calls = installApi({ save_file: () => ({ ok: true, dirty: false }) })
    onFirstRow(() => window.dispatchEvent(new KeyboardEvent('keydown', { key: 's', ctrlKey: true })))
    render(<App />)
    await screen.findByText(/eins/)
    await waitFor(() => expect(nth(calls, 'save_file')).toBe(1), { timeout: 1500 })
  })

  it('a dropped file is imported', async () => {
    const calls = installApi({ import_bytes: (_s, name) => locked(name) })
    onFirstRow(() => {
      const event = new Event('drop')
      event.dataTransfer = { files: [new File(['a'], 'a.pdf')], types: ['Files'] }
      window.dispatchEvent(event)
    })
    render(<App />)
    await screen.findByText(/eins/)
    await waitFor(() => expect(nth(calls, 'import_bytes')).toBe(1), { timeout: 1500 })
  })
})

describe('a sync with the core in the background keeps the message (audit round 28)', () => {
  it('returning to the window after a silent change does not wipe the warning', async () => {
    let tree = [leaf('A', 'eins')]
    const calls = installApi({ open: () => doc(tree, { dirty: false, warning: 'x: ungültige Tags verworfen' }),
      get_state: () => doc(tree, { dirty: false }) })
    render(<App />)
    await screen.findByText(/eins/)
    await waitFor(() => expect(error()).toContain('Datei beschädigt geladen'))
    tree = [leaf('A', 'umbenannt', { compression_no_gain: true })]
    await waitFor(() => {
      if (!nth(calls, 'get_state')) window.dispatchEvent(new Event('focus'))
      expect(screen.getByText(/umbenannt/)).toBeInTheDocument()
    })
    expect(error()).toContain('Datei beschädigt geladen')
  })

  it('the notice of a new, unsaved document stays as well', async () => {
    let tree = [leaf('A', 'eins')]
    const calls = installApi({ open: () => doc(tree, { dirty: true, notice: 'Hinweis zum Dokument' }), get_state: () => doc(tree, { dirty: true }) })
    render(<App />)
    await screen.findByText(/eins/)
    await waitFor(() => expect(notice()).toContain('Hinweis zum Dokument'))
    tree = [leaf('A', 'umbenannt')]
    await waitFor(() => {
      if (!nth(calls, 'get_state')) window.dispatchEvent(new Event('focus'))
      expect(screen.getByText(/umbenannt/)).toBeInTheDocument()
    })
    expect(notice()).toContain('Hinweis zum Dokument')
  })

  it('but „Gespeichert“ goes when the document has unsaved changes again', async () => {
    let answer = null
    const calls = installApi({ save_file: () => ({ ok: true, dirty: false }), get_state: () => answer })
    render(<App />)
    await screen.findByText(/eins/)
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(notice()).toContain('Gespeichert'))
    answer = doc([leaf('A', 'geändert')], { dirty: true })
    await waitFor(() => {
      if (!nth(calls, 'get_state')) window.dispatchEvent(new Event('focus'))
      expect(screen.getByText(/geändert/)).toBeInTheDocument()
    })
    expect(notice()).toBe('')
  })
})

describe('tag view: entries it hides are never touched unasked (audit round 28)', () => {
  const folder = { id: 'F', name: 'Belege', is_folder: true, tags: [],
    children: [leaf('A', 'eins', { tags: ['Steuer'] }), leaf('B', 'zwei'), leaf('C', 'drei')] }
  const openFiltered = async (answer) => {
    window.confirm.mockReturnValue(answer)
    const calls = installApi({ config: () => ({ ok: true, default_dpi: 150, statuses: ['', 'erfasst'] }), open: () => doc([folder]), dispatch: () => doc([folder]) })
    render(<App />)
    await screen.findByText(/eins/)
    fireEvent.change(await screen.findByLabelText('Tags suchen…'), { target: { value: 'steuer' } })
    await waitFor(() => expect(screen.queryByText(/zwei/)).toBeNull())
    return calls
  }
  const menuOn = (text) => fireEvent.contextMenu(screen.getByText(text).closest('.row'), { clientX: 5, clientY: 5 })

  it('status of a folder: asks with the number, „Abbrechen“ changes nothing', async () => {
    const calls = await openFiltered(false)
    menuOn(/Belege/)
    fireEvent.click(screen.getByText('Erfasst'))
    expect(window.confirm).toHaveBeenCalledTimes(1)
    expect(window.confirm.mock.calls[0][0]).toContain('nicht sichtbare Belege: 2')
    expect(nth(calls, 'dispatch')).toBe(0)
  })

  it('status of a folder: done after the confirmation', async () => {
    const calls = await openFiltered(true)
    menuOn(/Belege/)
    fireEvent.click(screen.getByText('Erfasst'))
    await waitFor(() => expect(nth(calls, 'dispatch')).toBe(1))
  })

  it('export of a folder and of the whole document asks too', async () => {
    await openFiltered(false)
    menuOn(/Belege/)
    fireEvent.click(screen.getByText('Als PDF exportieren'))
    fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }))
    expect(window.confirm).toHaveBeenCalledTimes(2)
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('a visible entry is changed without a question', async () => {
    const calls = await openFiltered(false)
    menuOn(/eins/)
    fireEvent.click(screen.getByText('Erfasst'))
    await waitFor(() => expect(nth(calls, 'dispatch')).toBe(1))
    expect(window.confirm).not.toHaveBeenCalled()
  })
})

describe('opening another file (audit round 29)', () => {
  it('ends the tag search of the previous one', async () => {
    installApi({ open: () => doc([leaf('A', 'eins', { tags: ['Steuer'] })]), open_file: () => doc([leaf('N', 'neu', { tags: ['Miete'] })]) })
    render(<App />)
    await screen.findByText(/eins/)
    fireEvent.change(await screen.findByLabelText('Tags suchen…'), { target: { value: 'steuer' } })
    fireEvent.click(screen.getByLabelText('Nach Tag gruppieren'))
    fireEvent.click(screen.getByRole('button', { name: /^Öffnen/ }))
    await screen.findByText(/neu/)
    expect(screen.getByLabelText('Tags suchen…').value).toBe('')
    expect(screen.getByLabelText('Nach Tag gruppieren')).not.toBeChecked()
  })
})

describe('a window that cannot be opened (audit aa4 HA-5)', () => {
  it('shows the error when new_window returns ok:false', async () => {
    const calls = installApi({ new_window: () => ({ ok: false, error: 'Fenster-Fehler XYZ' }) })
    render(<App />)
    await screen.findByText(/eins/)
    // the key listener is (re)attached in an effect after the tree shows: on a loaded runner a single
    // keydown can fall before it, so press until the bridge call was made
    await waitFor(() => {
      if (!nth(calls, 'new_window')) fireEvent.keyDown(window, { key: 'n', ctrlKey: true })
      expect(nth(calls, 'new_window')).toBeGreaterThan(0)
    })
    expect(await screen.findByText(/Fenster-Fehler XYZ/)).toBeInTheDocument()
  })
})
