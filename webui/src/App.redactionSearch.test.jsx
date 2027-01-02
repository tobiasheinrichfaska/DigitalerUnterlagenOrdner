// Pattern search in the redaction mode against a mocked bridge: patterns from the core, proposals as
// bars and list, every note of the core visible, late answers discarded, nothing redacted by itself.
import { describe, it, expect, afterEach, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import App from './App'

const PX = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
const TREE = {
  id: 'root', name: 'Akte', is_folder: true, datev: null,
  children: [
    { id: 'A', name: 'alpha', is_folder: false, pdf_length: 2, has_source: true, children: [] },
    { id: 'B', name: 'beta', is_folder: false, pdf_length: 1, has_source: true, children: [] },
  ],
}
const PATTERNS = [{ id: 'iban', label: 'IBAN' }, { id: 'telefon', label: 'Telefonnummer' }]
const region = (page, y0) => ({ page, x0: 0.1, y0, x1: 0.5, y1: y0 + 0.04 })
const hit = (match, pattern, label, text, page, y0, extra = {}) => ({ match, page, pattern, label, text, confidence: 'format', partial: false, region: region(page, y0), ...extra })
const WARNINGS = [
  { code: 'pages_without_text', text: 'Auf Seiten ohne Textebene (Scan) wurde kein Text gefunden. Es gibt keine Texterkennung (OCR): Diese Seiten müssen von Hand geschwärzt werden.', details: ['2'] },
  { code: 'unreadable_text', text: 'Ein Teil der Schrift lässt sich nicht in Text übersetzen (Schrift ohne Zeichenzuordnung). Sichtbarer Text kann dort unbemerkt nicht gefunden werden. Bitte diese Seiten selbst prüfen.', details: ['1', '2'] },
]
const RESULT = {
  ok: true, session: 's', node: 'A', page_count: 2, warnings: WARNINGS,
  outside_visible: [{ page: 0, pattern: 'iban', label: 'IBAN', text: 'DE00 OUTSIDE', confidence: 'validated' }],
  matches: [
    hit(0, 'iban', 'IBAN', 'DE89 3704', 0, 0.1, { confidence: 'validated' }),
    hit(1, 'telefon', 'Telefonnummer', '0721 123456', 0, 0.3, { partial: true }),
    hit(1, 'telefon', 'Telefonnummer', '0721 123456', 0, 0.36, { partial: true }),
  ],
}

let version
function installApi(overrides = {}) {
  const calls = []
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    open: () => ({ ok: true, session: 's', tree: TREE, can_undo: false, can_redo: false }),
    page_count: () => ({ ok: true, count: 2 }),
    page_dims: () => ({ ok: true, dims: [[595, 842], [595, 842]], version }),
    render_window: (s, id, first, count) => ({ ok: true, pages: Array.from({ length: count }, () => PX) }),
    compress_options: () => ({ ok: true, options: [], original_size: 1 }),
    datev_status: () => ({ ok: true, datev_mode: false }),
    redaction_patterns: () => ({ ok: true, patterns: PATTERNS }),
    find_redaction_matches: () => RESULT,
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

beforeEach(() => { try { localStorage.clear() } catch { /* ignore */ } version = 1 })
afterEach(() => { delete window.pywebview })

async function startMode(overrides) {
  const calls = installApi(overrides)
  render(<App />)
  fireEvent.click(await screen.findByText(/alpha/))
  const btn = screen.getByRole('button', { name: 'Schwärzen' })
  await waitFor(() => expect(btn).toBeEnabled())
  fireEvent.click(btn)
  await screen.findByRole('button', { name: 'Treffer suchen' })
  await waitFor(() => expect(screen.getAllByTestId('redact-overlay')).toHaveLength(2))
  return calls
}
const find = () => fireEvent.click(screen.getByRole('button', { name: 'Treffer suchen' }))
const bars = () => screen.queryAllByTestId('redact-bar')
const hits = () => screen.queryAllByTestId('search-hit')
const boxOf = (li) => within(li).getByRole('checkbox')
const deferred = () => { let resolve; const promise = new Promise((r) => { resolve = r }); return { promise, resolve } }

describe('patterns', () => {
  it('come from the core and only the ticked ones are searched', async () => {
    const calls = await startMode()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Telefonnummer' }))
    find()
    await waitFor(() => expect(callsOf(calls, 'find_redaction_matches')).toHaveLength(1))
    expect(callsOf(calls, 'find_redaction_matches')[0].args).toEqual(['s', 'A', ['iban']])
  })
  it('an unticked pattern can be ticked again (audit round 90)', async () => {
    const calls = await startMode()
    const box = screen.getByRole('checkbox', { name: 'Telefonnummer' })
    fireEvent.click(box)
    expect(box).not.toBeChecked()
    fireEvent.click(box)
    expect(box).toBeChecked()
    find()
    await waitFor(() => expect(callsOf(calls, 'find_redaction_matches')).toHaveLength(1))
    expect(callsOf(calls, 'find_redaction_matches')[0].args[2]).toEqual(['iban', 'telefon'])
  })
  it('a load failure is shown with its reason and can be retried', async () => {
    let n = 0
    installApi({ redaction_patterns: () => (n++ ? { ok: true, patterns: PATTERNS } : { ok: false, error: 'Die Mustersuche ist nicht verfügbar.' }) })
    render(<App />)
    fireEvent.click(await screen.findByText(/alpha/))
    fireEvent.click(screen.getByRole('button', { name: 'Schwärzen' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Die Mustersuche ist nicht verfügbar.')
    fireEvent.click(screen.getByRole('button', { name: 'Erneut versuchen' }))
    expect(await screen.findByRole('button', { name: 'Treffer suchen' })).toBeEnabled()
  })
})

describe('result', () => {
  it('shows proposals as distinct bars and a list, with every note and the disclaimer', async () => {
    await startMode()
    find()
    await waitFor(() => expect(hits()).toHaveLength(2))
    expect(bars()).toHaveLength(3)
    expect(bars().every((b) => b.classList.contains('pattern'))).toBe(true)
    expect(bars()[0]).toHaveAccessibleName('Vorschlagsbalken 1 auf Seite 1')
    expect(hits()[0]).toHaveTextContent('Seite 1 · IBAN: DE89 3704')
    expect(hits()[0]).toHaveTextContent('Prüfziffer bzw. Datum geprüft')
    expect(hits()[1]).toHaveTextContent('nur an der Form erkannt, möglicherweise unvollständig')
    const notes = screen.getByTestId('search-warnings')
    expect(notes).toHaveTextContent('keine Texterkennung (OCR)')
    expect(notes).toHaveTextContent('Seiten: 2')
    expect(notes).toHaveTextContent('Zeichenzuordnung')
    expect(notes).toHaveTextContent('Seiten: 1–2')
    expect(screen.getByTestId('search-outside')).toHaveTextContent('Seite 1 · IBAN: DE00 OUTSIDE')
    expect(screen.getByTestId('redact-search')).toHaveTextContent('ohne Gewähr auf Vollständigkeit')
  })

  it('Ctrl+Z right after unticking a hit brings its bar back (audit round 30)', async () => {
    await startMode()
    find()
    await waitFor(() => expect(hits()).toHaveLength(2))
    const before = bars().length
    const box = boxOf(hits()[1])
    box.focus()
    fireEvent.click(box)
    expect(bars().length).toBeLessThan(before)
    fireEvent.keyDown(boxOf(hits()[1]), { key: 'z', ctrlKey: true })
    expect(bars()).toHaveLength(before)
  })

  it('every hit can be unticked and ticked; only ticked ones are sent, and only after the dialog', async () => {
    const calls = await startMode({
      redact: (s, id, regions, mode, all, tok) => (tok
        ? { ok: true, session: 's', tree: TREE, mode, node_id: id, warnings: [] }
        : { ok: false, code: 'needs_confirmation', confirmation: 'tok', error: 'x', warnings: [] }),
    })
    find()
    await waitFor(() => expect(hits()).toHaveLength(2))
    expect(callsOf(calls, 'redact')).toHaveLength(0) // the search redacts nothing
    fireEvent.click(boxOf(hits()[1]))
    expect(bars()).toHaveLength(1)
    expect(screen.getByText('Nicht angehakte Treffer werden nicht geschwärzt.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Alle Treffer abwählen' }))
    expect(bars()).toHaveLength(0)
    fireEvent.click(screen.getByRole('button', { name: 'Alle Treffer anhaken' }))
    expect(bars()).toHaveLength(3)
    fireEvent.click(boxOf(hits()[1]))
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('Balken aus der Mustersuche: 1.')
    const notes = within(dialog).getByTestId('confirm-search-warnings') // what the search could not see
    expect(notes).toHaveTextContent('keine Texterkennung (OCR)')
    expect(notes).toHaveTextContent('Seiten: 2')
    expect(callsOf(calls, 'redact')[0].args[2]).toEqual([[0, 0.1, 0.1, 0.5, 0.14]])
    fireEvent.click(within(dialog).getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    await screen.findByRole('dialog', { name: 'Geschwärzt' })
    expect(hits()).toHaveLength(0) // the hit texts are gone with the draft
  })

  it('a hit of which one line lost its bar is half ticked; ticking it covers all of it again (audit round 81)', async () => {
    await startMode()
    find()
    await waitFor(() => expect(hits()).toHaveLength(2))
    fireEvent.keyDown(bars()[2], { key: 'Delete' })
    expect(boxOf(hits()[1])).not.toBeChecked()
    expect(boxOf(hits()[1]).indeterminate).toBe(true)
    expect(screen.getByText('Nicht angehakte Treffer werden nicht geschwärzt.')).toBeInTheDocument()
    fireEvent.click(boxOf(hits()[1]))
    expect(bars()).toHaveLength(3)
    expect(boxOf(hits()[1]).indeterminate).toBe(false)
  })

  it('a search that fails later says that the list is the one from before (audit round 81)', async () => {
    const answers = [RESULT, { ok: false, error: 'Zeitlimit' }]
    await startMode({ find_redaction_matches: () => answers.shift() })
    find()
    await waitFor(() => expect(hits()).toHaveLength(2))
    find()
    expect(await screen.findByText(/Suche fehlgeschlagen:/)).toHaveTextContent('Die Liste unten stammt aus der vorherigen Suche.')
    expect(hits()).toHaveLength(2)
    expect(screen.getByTestId('search-warnings')).toHaveTextContent('keine Texterkennung (OCR)')
  })

  it('more hits than bars are possible is said, also when one more is drawn (audit round 81)', async () => {
    const many = Array.from({ length: 2001 }, (_, i) => hit(i, 'iban', 'IBAN', `T${i}`, 0, 0.1, { region: { page: 0, x0: 0.1, y0: i / 5000, x1: 0.5, y1: i / 5000 + 0.0001 } }))
    await startMode({ find_redaction_matches: () => ({ ...RESULT, matches: many }) })
    find()
    expect(await screen.findByText(/Mehr als 2000 Balken sind nicht möglich – nicht alle Treffer/, {}, { timeout: 15000 })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Balken hinzufügen' }))
    expect(screen.getByTestId('redact-summary')).toHaveTextContent('Mehr als 2000 Balken')
  }, 30000)

  it('"Anzeigen" focuses the bar of the hit', async () => {
    await startMode()
    find()
    await waitFor(() => expect(hits()).toHaveLength(2))
    fireEvent.click(screen.getByRole('button', { name: 'Treffer auf Seite 1 anzeigen: 0721 123456' }))
    await waitFor(() => expect(bars()[1]).toHaveFocus())
    fireEvent.click(boxOf(hits()[1])) // no bar any more: nothing to show
    expect(within(hits()[1]).getByRole('button')).toBeDisabled()
    expect(within(hits()[0]).getByRole('button')).toBeEnabled()
  })

  it('a refused search shows the reason, no partial list', async () => {
    await startMode({ find_redaction_matches: () => ({ ok: false, error: 'Zeitlimit der Mustersuche überschritten. Es wurde nichts übernommen.' }) })
    find()
    expect(await screen.findByText(/Suche fehlgeschlagen:/)).toHaveTextContent('Zeitlimit der Mustersuche')
    expect(hits()).toHaveLength(0)
    expect(bars()).toHaveLength(0)
  })

  it('a bridge exception is shown too', async () => {
    await startMode({ find_redaction_matches: () => Promise.reject(new Error('Brücke weg')) })
    find()
    expect(await screen.findByText(/Suche fehlgeschlagen:/)).toHaveTextContent('Brücke weg')
  })

  it('no hit says so without claiming the document is clean', async () => {
    await startMode({ find_redaction_matches: () => ({ ...RESULT, matches: [], outside_visible: [], warnings: [] }) })
    find()
    expect(await screen.findByText('Keine Treffer gefunden.')).toBeInTheDocument()
    expect(screen.getByTestId('redact-search')).toHaveTextContent('ohne Gewähr auf Vollständigkeit')
  })
})

describe('races', () => {
  it('while searching nothing can be applied', async () => {
    const d = deferred()
    await startMode({ find_redaction_matches: () => d.promise })
    fireEvent.click(screen.getByRole('button', { name: 'Balken hinzufügen' }))
    find()
    expect(screen.getByTestId('search-status')).toHaveTextContent('Suche läuft…')
    expect(screen.getByRole('button', { name: 'Als Kopie schwärzen' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Auf Original anwenden…' })).toBeDisabled()
    d.resolve(RESULT)
    await waitFor(() => expect(hits()).toHaveLength(2))
    expect(screen.getByTestId('search-status')).not.toHaveTextContent('Suche läuft…')
    expect(screen.getByRole('button', { name: 'Als Kopie schwärzen' })).toBeEnabled()
  })

  it('the answer for a document that is no longer shown is discarded', async () => {
    const d = deferred()
    await startMode({ find_redaction_matches: () => d.promise })
    find()
    fireEvent.click(screen.getByText(/beta/))
    await waitFor(() => expect(screen.queryByTestId('redact-panel')).toBeNull())
    d.resolve(RESULT)
    await Promise.resolve()
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.click(screen.getByRole('button', { name: 'Schwärzen' }))
    await screen.findByRole('button', { name: 'Treffer suchen' })
    expect(hits()).toHaveLength(0)
    expect(bars()).toHaveLength(0)
  })

  it('the answer is discarded, and says so, when the pages change during the search', async () => {
    const d = deferred()
    await startMode({
      find_redaction_matches: () => d.promise,
      open: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: false }),
      undo: () => ({ ok: true, session: 's', tree: { ...TREE, children: TREE.children.map((c) => ({ ...c })) }, can_undo: false, can_redo: true }),
    })
    await waitFor(() => expect(screen.getAllByAltText(/^Seite \d$/)).toHaveLength(2))
    find()
    version = 2 // e.g. rotated or undone: the core reports other bytes
    // the toolbar undo (no bar drawn yet, so it is enabled); Ctrl+Z in the mode belongs to the bars
    fireEvent.click(screen.getByRole('button', { name: 'Rückgängig' }))
    await screen.findByText(/das Suchergebnis wurde verworfen/)
    d.resolve(RESULT)
    await Promise.resolve()
    expect(hits()).toHaveLength(0)
    expect(bars()).toHaveLength(0)
  })
})
