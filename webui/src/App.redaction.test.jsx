// Redaction mode of the organizer against a mocked pywebview bridge: bars drawn on the preview,
// the confirmation dialog with the core's warnings, the token round trip, copy mode, keyboard use.
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import App from './App'
import { redactionFocusTarget } from './lib/redactionFocus'

const PX = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
const TREE = {
  id: 'root', name: 'Akte', is_folder: true, datev: null,
  children: [
    { id: 'A', name: 'alpha', is_folder: false, pdf_length: 3, has_source: true, children: [] },
    { id: 'B', name: 'beta', is_folder: false, pdf_length: 1, has_source: true, children: [] },
  ],
}
// after „Als Kopie schwärzen“ the core answers a tree that holds the copy below the original
const TREE_COPY = { ...TREE, children: [TREE.children[0], { id: 'A2', name: 'alpha (geschwärzt)', is_folder: false, pdf_length: 3, has_source: true, children: [] }, TREE.children[1]] }
const WARN = [
  { code: 'saved_file', text: 'Die gespeicherte Datei enthält noch die ungeschwärzte Fassung, bis Sie speichern.', details: [] },
  { code: 'compressed_source', text: 'Geschwärzt wird die angezeigte Fassung (die komprimierte, falls Sie komprimiert haben): Sie wird die neue Quelle, die unkomprimierte Qualität der übrigen Seiten ist danach nicht mehr verfügbar.', details: [] },
  { code: 'other_window', text: 'Dieselbe Quelle ist noch in einem weiteren Fenster geöffnet: Dort bleibt die ungeschwärzte Fassung sichtbar, bis es geschlossen wird. Auch geöffnete Teilansichten (Tag-Ansicht, Reparatur) halten eine ungeschwärzte Kopie in einem temporären Ordner, bis das Fenster geschlossen wird.', details: ['1'] },
  { code: 'backup_on_save', text: 'Beim nächsten Speichern dieser Datei legt BelegTool eine Sicherungskopie der Originaldatei an – darin bleibt die ungeschwärzte Fassung erhalten. Vor dem Speichern kann die Sicherung für diese Datei ausdrücklich weggelassen werden.', details: ['x.pdf.original.bak'] },
]

let dims
let ver
function installApi(overrides = {}) {
  const calls = []
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    open: () => ({ ok: true, session: 's', tree: TREE, can_undo: false, can_redo: false }),
    page_count: (s, id) => ({ ok: true, count: id === 'A' ? 3 : 1 }),
    page_dims: (s, id) => ({ ok: true, dims: dims(id), version: ver }),
    render_window: (s, id, first, count) => ({ ok: true, pages: Array.from({ length: count }, () => PX) }),
    compress_options: () => ({ ok: true, options: [], original_size: 1 }),
    datev_status: () => ({ ok: true, datev_mode: false }),
    redact: (s, id, regions, mode, all, tok) => (mode === 'copy' || tok
      ? { ok: true, session: 's', tree: mode === 'copy' ? TREE_COPY : TREE, mode, node_id: mode === 'copy' ? 'A2' : id, warnings: WARN, can_undo: true, can_redo: false }
      : { ok: false, code: 'needs_confirmation', confirmation: 'tok1', error: 'x', warnings: WARN }),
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

const BOX = { left: 0, top: 0, width: 400, height: 800, right: 400, bottom: 800, x: 0, y: 0 }
let restoreRect
beforeEach(() => {
  try { localStorage.clear() } catch { /* ignore */ }
  dims = () => [[595, 842], [595, 842], [595, 842]]
  ver = 1
  const orig = Element.prototype.getBoundingClientRect
  Element.prototype.getBoundingClientRect = function box() { return this.dataset?.testid === 'redact-overlay' ? BOX : orig.call(this) }
  restoreRect = () => { Element.prototype.getBoundingClientRect = orig }
})
afterEach(() => { delete window.pywebview; restoreRect() })

async function startMode(overrides) {
  const calls = installApi(overrides)
  render(<App />)
  fireEvent.click(await screen.findByText(/alpha/))
  const btn = screen.getByRole('button', { name: 'Schwärzen' })
  await waitFor(() => expect(btn).toBeEnabled())
  fireEvent.click(btn)
  await screen.findByTestId('redact-panel')
  await waitFor(() => expect(screen.getAllByTestId('redact-overlay')).toHaveLength(3))
  // bars can only be drawn on a page whose image has arrived
  if (!overrides?.render_window) await waitFor(() => expect(screen.getAllByAltText(/^Seite \d$/)).toHaveLength(3))
  return calls
}
// App ignores a focus while another bridge call is still running (it refreshes on the next focus); a
// single focus event was therefore lost now and then on a slow CI runner: repeat it until the check holds
async function refocusUntil(check) {
  await waitFor(() => { window.dispatchEvent(new Event('focus')); check() }, { timeout: 3000 })
}
const overlay = (page = 0) => screen.getAllByTestId('redact-overlay')[page]
function draw(el, a, b) {
  fireEvent.pointerDown(el, { clientX: a[0], clientY: a[1], button: 0, pointerId: 1 })
  fireEvent.pointerMove(el, { clientX: b[0], clientY: b[1], pointerId: 1 })
  fireEvent.pointerUp(el, { clientX: b[0], clientY: b[1], pointerId: 1 })
}
const summary = () => screen.getByTestId('redact-summary').textContent

describe('entering and leaving the mode', () => {
  it('the toolbar button needs a selected document', async () => {
    installApi()
    render(<App />)
    await screen.findByText(/alpha/)
    expect(screen.getByRole('button', { name: 'Schwärzen' })).toBeDisabled()
  })

  it('shows the panel and a drawing layer on every page; the compression controls step aside', async () => {
    await startMode()
    expect(screen.getByRole('button', { name: 'Schwärzen' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: 'Auf Original anwenden…' })).toBeDisabled()
    expect(summary()).toContain('Noch kein Balken gezogen.')
  })

  it('a button of the panel can be pressed when it has something to do (audit round 95)', async () => {
    await startMode()
    const button = (name) => within(screen.getByTestId('redact-panel')).getByRole('button', { name })
    const needBar = ['Als Kopie schwärzen', 'Alle Balken löschen', 'Ausgewählten Balken löschen', 'Übertragen', 'Balken rückgängig']
    for (const name of [...needBar, 'Balken wiederholen']) expect(button(name), name).toBeDisabled()
    fireEvent.click(button('Balken hinzufügen'))
    for (const name of needBar) expect(button(name), name).toBeEnabled()
    expect(button('Balken wiederholen')).toBeDisabled()
    fireEvent.click(button('Balken rückgängig'))
    expect(button('Balken wiederholen')).toBeEnabled()
  })

  it('closing the folder of the entry keeps the mode and the bars (audit round 75)', async () => {
    const tree = (collapsed) => ({ ...TREE, children: [{ id: 'F', name: 'Ordner', is_folder: true, collapsed, children: TREE.children }] })
    const answer = (collapsed) => ({ ok: true, session: 's', tree: tree(collapsed), can_undo: true, can_redo: false })
    const calls = await startMode({ open: () => answer(false), dispatch: () => answer(true) })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(document.querySelector('.tw-chevron'))
    await waitFor(() => expect(screen.queryByText(/beta/)).toBeNull())
    expect(summary()).toContain('1 Balken')
    fireEvent.keyDown(window, { key: 'Delete' })
    expect(callsOf(calls, 'dispatch')).toHaveLength(1) // only the folder was closed
  })

  it('selecting another entry ends the mode and drops the bars (after the user agreed)', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    expect(summary()).toContain('1 Balken')
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.click(screen.getByText(/beta/))
    confirm.mockRestore()
    await waitFor(() => expect(screen.queryByTestId('redact-panel')).toBeNull())
    fireEvent.click(screen.getByText(/alpha/))
    fireEvent.click(await screen.findByRole('button', { name: 'Schwärzen' }))
    await screen.findByTestId('redact-panel')
    expect(summary()).toContain('Noch kein Balken gezogen.')
  })

  it('the context menu of a document offers „Schwärzen…“ and enters the mode', async () => {
    installApi()
    render(<App />)
    fireEvent.contextMenu(await screen.findByText(/beta/))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Schwärzen…' }))
    await screen.findByTestId('redact-panel')
    expect(screen.getByRole('heading', { name: /beta/ })).toBeInTheDocument()
  })

  it('„Schwärzen beenden“ leaves the mode', async () => {
    await startMode()
    fireEvent.click(screen.getByRole('button', { name: 'Schwärzen beenden' }))
    expect(screen.queryByTestId('redact-panel')).toBeNull()
  })
})

describe('drawing bars', () => {
  it('a drag creates a bar in fractions of the page box', async () => {
    const calls = await startMode()
    draw(overlay(1), [40, 80], [200, 160])
    expect(summary()).toContain('1 Balken, Seiten: 2')
    expect(screen.getAllByTestId('redact-bar')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(callsOf(calls, 'redact')).toHaveLength(1))
    const [, id, regions] = callsOf(calls, 'redact')[0].args
    expect(id).toBe('A')
    expect(regions).toEqual([[1, 0.1, 0.1, 0.5, 0.2]])
  })

  it('works in any drag direction', async () => {
    await startMode()
    draw(overlay(0), [200, 160], [40, 80])
    expect(summary()).toContain('1 Balken, Seiten: 1')
  })

  it('a bar that is too small is not created and the user is told', async () => {
    await startMode()
    draw(overlay(0), [100, 100], [101, 101])
    expect(summary()).toContain('Noch kein Balken gezogen.')
    expect(summary()).toContain('zu klein')
  })

  it('dragging an existing bar moves it instead of drawing a new one', async () => {
    const calls = await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const bar = screen.getByTestId('redact-bar')
    fireEvent.pointerDown(bar, { clientX: 100, clientY: 100, button: 0, pointerId: 1 })
    fireEvent.pointerMove(bar, { clientX: 140, clientY: 180, pointerId: 1 })
    fireEvent.pointerUp(bar, { clientX: 140, clientY: 180, pointerId: 1 })
    expect(screen.getAllByTestId('redact-bar')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(callsOf(calls, 'redact')).toHaveLength(1))
    const r = callsOf(calls, 'redact')[0].args[2][0]
    expect(r[1]).toBeCloseTo(0.2); expect(r[2]).toBeCloseTo(0.2); expect(r[3]).toBeCloseTo(0.6); expect(r[4]).toBeCloseTo(0.3)
  })

  // audit round 78: no test noticed when one of these drew or moved a bar
  it('the right mouse button, a broken-off drag and a plain click draw and move nothing', async () => {
    await startMode()
    const mouse = (el, type, x, y, button = 0) => fireEvent[type](el, { clientX: x, clientY: y, button, pointerId: 1, pointerType: 'mouse' })
    const drag = (el, end, button) => { mouse(el, 'pointerDown', 100, 100, button); mouse(el, 'pointerMove', 200, 200); mouse(el, end, 200, 200) }
    drag(overlay(0), 'pointerUp', 2)
    drag(overlay(0), 'pointerCancel')
    mouse(overlay(0), 'pointerDown', 100, 100); mouse(overlay(0), 'pointerUp', 100, 100)
    expect(screen.queryByTestId('redact-bar')).toBeNull()
    expect(summary()).not.toContain('zu klein')
    drag(overlay(0), 'pointerUp')
    const place = () => screen.getByTestId('redact-bar').getAttribute('style')
    const before = place()
    drag(screen.getByTestId('redact-bar'), 'pointerUp', 2)
    drag(screen.getByTestId('redact-bar'), 'pointerCancel')
    expect(place()).toBe(before)
    drag(screen.getByTestId('redact-bar'), 'pointerUp')
    expect(place()).not.toBe(before)
  })

  it('bars are numbered over all pages', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    draw(overlay(1), [40, 80], [200, 160])
    expect(screen.getAllByTestId('redact-bar').map((b) => b.getAttribute('aria-label'))).toEqual(
      ['Schwärzbalken 1 auf Seite 1', 'Schwärzbalken 2 auf Seite 2'])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    expect((await screen.findByRole('alertdialog')).textContent).toMatch(/2 Balken auf den Seiten 1[–, -]+2 von/)
  })

  it('rasterize-all is passed on', async () => {
    const calls = await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('checkbox', { name: /Ganze Datei rastern/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(callsOf(calls, 'redact')).toHaveLength(1))
    expect(callsOf(calls, 'redact')[0].args[4]).toBe(true)
  })

  it.each([[false, /^Nur die Seiten mit Balken werden zu Bildern/], [true, /^Die ganze Datei wird in Bilder umgewandelt/]])(
    'the question says which pages become pictures (rasterize all: %s)', async (all, says) => { // audit round 87
      await startMode()
      draw(overlay(0), [40, 80], [200, 160])
      if (all) fireEvent.click(screen.getByRole('checkbox', { name: /Ganze Datei rastern/ }))
      fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
      const dialog = await screen.findByRole('alertdialog')
      expect(within(dialog).getAllByText(/Bildern?( |$)/).filter((el) => says.test(el.textContent))).toHaveLength(1)
      expect(within(dialog).queryAllByText(/^(Nur die Seiten mit Balken|Die ganze Datei wird)/)).toHaveLength(1)
    })
})

describe('what the mode works on (audit round 84)', () => {
  it('one entry only: several chosen ones offer no „Schwärzen“', async () => {
    installApi()
    render(<App />)
    fireEvent.click(await screen.findByText(/alpha/))
    const button = screen.getByRole('button', { name: 'Schwärzen' })
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(screen.getByText(/beta/), { ctrlKey: true })
    expect(button).toBeDisabled()
  })

  it('the applied version, not the smaller one just looked at', async () => {
    const calls = installApi({ compress_options: () => ({ ok: true, options: [{ method: 'jpg', size: 1 }], original_size: 9 }),
      render_compressed_window: (s, id, method, dpi, first, count) => ({ ok: true, pages: Array.from({ length: count || 1 }, () => PX) }) })
    render(<App />)
    fireEvent.click(await screen.findByText(/alpha/))
    await waitFor(() => expect(callsOf(calls, 'render_compressed_window').length).toBeGreaterThan(0))
    calls.length = 0
    fireEvent.click(screen.getByRole('button', { name: 'Schwärzen' }))
    await screen.findByTestId('redact-panel')
    await waitFor(() => expect(callsOf(calls, 'render_window').length).toBeGreaterThan(0))
  })
})

describe('keyboard operation', () => {
  it('adds a bar by button, moves it with the arrows, resizes, undoes and deletes — never touching the tree', async () => {
    const calls = await startMode()
    fireEvent.click(screen.getByRole('button', { name: 'Balken hinzufügen' }))
    const bar = await screen.findByTestId('redact-bar')
    await waitFor(() => expect(bar).toHaveFocus())
    expect(bar).toHaveAccessibleName('Schwärzbalken 1 auf Seite 1')
    const x0 = () => parseFloat(screen.getByTestId('redact-bar').style.left)
    const before = x0()
    fireEvent.keyDown(bar, { key: 'ArrowRight' })
    expect(x0()).toBeCloseTo(before + 1)
    fireEvent.keyDown(screen.getByTestId('redact-bar'), { key: 'ArrowRight', altKey: true })
    expect(x0()).toBeCloseTo(before + 1.1)
    const w0 = parseFloat(screen.getByTestId('redact-bar').style.width)
    fireEvent.keyDown(screen.getByTestId('redact-bar'), { key: 'ArrowRight', shiftKey: true })
    expect(parseFloat(screen.getByTestId('redact-bar').style.width)).toBeCloseTo(w0 + 1)
    fireEvent.keyDown(screen.getByTestId('redact-bar'), { key: 'z', ctrlKey: true })
    expect(parseFloat(screen.getByTestId('redact-bar').style.width)).toBeCloseTo(w0)
    fireEvent.keyDown(screen.getByTestId('redact-bar'), { key: 'Z', ctrlKey: true, shiftKey: true })
    expect(parseFloat(screen.getByTestId('redact-bar').style.width)).toBeCloseTo(w0 + 1)
    fireEvent.keyDown(screen.getByTestId('redact-bar'), { key: 'Delete' })
    expect(screen.queryByTestId('redact-bar')).toBeNull()
    expect(callsOf(calls, 'dispatch')).toHaveLength(0) // Delete removed the bar, not the entry
  })

  it('Escape deselects; the panel buttons undo / redo / clear', async () => {
    await startMode()
    fireEvent.click(screen.getByRole('button', { name: 'Balken hinzufügen' }))
    fireEvent.click(screen.getByRole('button', { name: 'Balken hinzufügen' }))
    expect(summary()).toContain('2 Balken')
    const [first, second] = screen.getAllByTestId('redact-bar')
    expect(parseFloat(second.style.top)).toBeGreaterThanOrEqual(parseFloat(first.style.top) + parseFloat(first.style.height))
    const chosen = screen.getByRole('button', { name: 'Ausgewählten Balken löschen' })
    expect(chosen).toBeEnabled()
    fireEvent.keyDown(second, { key: 'Escape' })
    expect(chosen).toBeDisabled()
    fireEvent.keyDown(second, { key: 'Backspace' })
    expect(summary()).toContain('1 Balken')
    fireEvent.click(screen.getByRole('button', { name: 'Balken rückgängig' }))
    expect(summary()).toContain('2 Balken')
    fireEvent.click(screen.getByRole('button', { name: 'Balken rückgängig' }))
    expect(summary()).toContain('1 Balken')
    fireEvent.click(screen.getByRole('button', { name: 'Balken wiederholen' }))
    expect(summary()).toContain('2 Balken')
    fireEvent.click(screen.getByRole('button', { name: 'Alle Balken löschen' }))
    expect(summary()).toContain('Noch kein Balken')
    fireEvent.click(screen.getByRole('button', { name: 'Balken rückgängig' }))
    expect(summary()).toContain('2 Balken')
  })

  it('copies the selected bar onto a page range and explains a bad range', async () => {
    await startMode()
    fireEvent.click(screen.getByRole('button', { name: 'Balken hinzufügen' }))
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '2-3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Übertragen' }))
    expect(summary()).toContain('3 Balken, Seiten: 1–3')
    expect(summary()).toContain('2 Balken auf weiteren Seiten angelegt.')
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '9' } })
    fireEvent.click(screen.getByRole('button', { name: 'Übertragen' }))
    expect(summary()).toContain('Seite außerhalb des Belegs.')
    expect(summary()).toContain('3 Balken')
  })

  it('Enter in the page field copies as well (audit round 87)', async () => {
    await startMode()
    fireEvent.click(screen.getByRole('button', { name: 'Balken hinzufügen' }))
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '2' } })
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' })
    expect(summary()).toContain('2 Balken, Seiten: 1–2')
  })
})

describe('applying to the original', () => {
  it('asks the core first, then shows ALL its warnings in the dialog before anything is burned', async () => {
    const calls = await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    const dlg = await screen.findByRole('alertdialog', { name: 'Im Original schwärzen?' })
    expect(callsOf(calls, 'redact')).toHaveLength(1)
    expect(callsOf(calls, 'redact')[0].args.slice(3)).toEqual(['replace', false, null])
    expect(within(dlg).getAllByRole('listitem').length).toBeGreaterThanOrEqual(WARN.length + 3)
    for (const w of WARN) expect(dlg.textContent).toContain(w.text)
    expect(dlg.textContent).toContain('Ersetzen schwärzt die angezeigte komprimierte Fassung.')
    expect(dlg.textContent).toContain('x.pdf.original.bak')
    expect(dlg.textContent).toContain('1 Balken auf Seite 1 von')
    expect(dlg.textContent).not.toContain('auf den Seiten')
    expect(dlg.textContent).toContain('keine Texterkennung')
    expect(dlg.textContent).toContain('nicht rückgängig')
    await waitFor(() => expect(screen.getByRole('button', { name: 'Abbrechen' })).toHaveFocus()) // Enter never destroys
    fireEvent.keyDown(document.body, { key: 'n', ctrlKey: true }) // shortcuts are off behind the dialog (audit round 69)
    await new Promise((r) => { setTimeout(r, 30) })
    expect(callsOf(calls, 'new_window')).toHaveLength(0)
    fireEvent.click(screen.getByRole('button', { name: 'Abbrechen' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    fireEvent.keyDown(document.body, { key: 'n', ctrlKey: true })
    await waitFor(() => expect(callsOf(calls, 'new_window')).toHaveLength(1))
  })

  it('Abbrechen sends nothing more and keeps the bars', async () => {
    const calls = await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Abbrechen' }))
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(callsOf(calls, 'redact')).toHaveLength(1)
    expect(summary()).toContain('1 Balken')
  })

  it('confirming repeats the call with the token, then reports the result and clears the draft', async () => {
    const calls = await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    const res = await screen.findByRole('dialog', { name: 'Geschwärzt' })
    expect(callsOf(calls, 'redact')).toHaveLength(2)
    expect(callsOf(calls, 'redact')[1].args[5]).toBe('tok1')
    expect(res.textContent).toContain('Hier können noch ungeschwärzte Kopien liegen')
    expect(res.textContent).toContain(WARN[0].text)
    fireEvent.keyDown(document.body, { key: 'F2' }) // audit round 88: never renames behind the dialog
    expect(screen.queryByLabelText('Umbenennen')).toBeNull()
    fireEvent.click(within(res).getByRole('button', { name: 'Schließen' }))
    expect(summary()).toContain('Noch kein Balken gezogen.')
  })

  it('a failed redaction (self-check) shows its reason and keeps the bars', async () => {
    await startMode({
      redact: (s, id, regions, mode, all, tok) => (tok
        ? { ok: false, error: 'Die geschwärzte Fassung hat eine andere Seitenzahl und wird verworfen.' }
        : { ok: false, code: 'needs_confirmation', confirmation: 't', warnings: [], error: 'x' }),
    })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    const res = await screen.findByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })
    expect(res.textContent).toContain('andere Seitenzahl')
    fireEvent.click(within(res).getByRole('button', { name: 'Schließen' }))
    expect(summary()).toContain('1 Balken')
  })

  it('an expired token is explained, never looped', async () => {
    const calls = await startMode({
      redact: () => ({ ok: false, code: 'needs_confirmation', confirmation: 'again', warnings: [], error: 'x' }),
    })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    const res = await screen.findByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })
    expect(res.textContent).toContain('abgelaufen')
    expect(res.textContent).toContain('„Auf Original anwenden…“') // same label as the button, with the ellipsis
    expect(callsOf(calls, 'redact')).toHaveLength(2)
  })

  it('a refusal while the PDF tool holds the entry says why', async () => {
    await startMode({ redact: () => ({ ok: false, code: 'node_locked', error: 'Dieser Eintrag wird gerade im PDF-Tool bearbeitet und kann nicht gleichzeitig geändert werden.' }) })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    const res = await screen.findByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })
    expect(res.textContent).toContain('PDF-Tool')
  })

  it('a rejected bridge call also ends up in the dialog', async () => {
    await startMode({ redact: () => Promise.reject(new Error('Brücke weg')) })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    const res = await screen.findByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })
    expect(res.textContent).toContain('Brücke weg')
  })

  it('offers to forgo the backup copy only with its own confirmation', async () => {
    const calls = await startMode()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    await screen.findByRole('dialog', { name: 'Geschwärzt' })
    fireEvent.click(screen.getByRole('button', { name: /Sicherungskopie beim Speichern weglassen/ }))
    await waitFor(() => expect(callsOf(calls, 'forgo_original_backup')).toHaveLength(1))
    expect(callsOf(calls, 'forgo_original_backup')[0].args).toEqual(['s', true])
    expect(confirm).toHaveBeenCalled()
    confirm.mockRestore()
  })

  it('offers nothing about a backup copy where none would be made (audit round 87)', async () => {
    await startMode({ redact: (s, id, regions, mode, all, tok) => (tok
      ? { ok: true, session: 's', tree: TREE, mode, node_id: id, warnings: WARN.slice(0, 1), can_undo: false, can_redo: false }
      : { ok: false, code: 'needs_confirmation', confirmation: 'tok1', error: 'x', warnings: WARN.slice(0, 1) }) })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    await screen.findByRole('dialog', { name: 'Geschwärzt' })
    expect(screen.queryByRole('button', { name: /Sicherungskopie/ })).toBeNull()
  })

  it('declining the backup question calls nothing', async () => {
    const calls = await startMode()
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    await screen.findByRole('dialog', { name: 'Geschwärzt' })
    fireEvent.click(screen.getByRole('button', { name: /Sicherungskopie beim Speichern weglassen/ }))
    expect(callsOf(calls, 'forgo_original_backup')).toHaveLength(0)
    confirm.mockRestore()
  })
})

describe('redacting as a copy', () => {
  it('needs no token, reports the copy and selects it', async () => {
    const calls = await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    const res = await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
    expect(within(res).queryByRole('button', { name: /weglassen/ })).toBeNull() // the original still needs its backup
    expect(callsOf(calls, 'redact')).toHaveLength(1)
    expect(callsOf(calls, 'redact')[0].args.slice(3)).toEqual(['copy', false, null])
    expect(res.textContent).toContain('Das Original ist unverändert')
    // audit round 4: the copy is selected in the same batch; the text names the ORIGINAL it sits under
    expect(res.textContent).toContain('Unter „alpha“ steht jetzt die geschwärzte Kopie')
    expect(screen.queryByTestId('redact-panel')).toBeNull() // the mode ended
  })
})

describe('geometry changes', () => {
  it('bars are dropped (and the user told) when the page shape changes under them', async () => {
    const fresh = { current: null }
    await startMode({ get_state: () => fresh.current })
    draw(overlay(0), [40, 80], [200, 160])
    expect(summary()).toContain('1 Balken')
    dims = () => [[842, 595], [842, 595], [842, 595]] // e.g. a rotation undone elsewhere
    // the preview refetches geometry when the node object changes (any edit): simulate via the focus refresh
    const next = { ...TREE, children: [{ ...TREE.children[0], status: 'erfasst' }, TREE.children[1]] }
    fresh.current = { ok: true, session: 's', tree: next, can_undo: false, can_redo: false }
    await refocusUntil(() => expect(summary()).toContain('Seitenform hat sich geändert'))
    expect(summary()).toContain('Noch kein Balken gezogen.')
  })

  it('a 180° turn keeps every page size but still drops the bars (the content version changed)', async () => {
    const fresh = { current: null }
    await startMode({ get_state: () => fresh.current })
    draw(overlay(0), [40, 80], [200, 160])
    expect(summary()).toContain('1 Balken')
    ver = 2 // same dims, other bytes
    const next = { ...TREE, children: [{ ...TREE.children[0], status: 'erfasst' }, TREE.children[1]] }
    fresh.current = { ok: true, session: 's', tree: next, can_undo: false, can_redo: false }
    await refocusUntil(() => expect(summary()).toContain('Seitenform hat sich geändert'))
    expect(summary()).toContain('Noch kein Balken gezogen.')
  })
})

describe('missing warnings', () => {
  it('when the core cannot determine the warnings there is no consent prompt, only the reason', async () => {
    const reason = 'Die Hinweise zu verbleibenden Kopien konnten nicht ermittelt werden – es wurde nichts geschwärzt.'
    const calls = await startMode({ redact: () => ({ ok: false, code: 'warnings_unavailable', error: reason }) })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    const dlg = await screen.findByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })
    expect(dlg.textContent).toContain('nichts geschwärzt')
    expect(screen.queryByRole('button', { name: 'Unwiderruflich schwärzen' })).toBeNull()
    expect(callsOf(calls, 'redact')).toHaveLength(1)
  })
})

describe('pages that are still loading', () => {
  it('a drag on a page whose image has not arrived creates no bar', async () => {
    await startMode({ render_window: () => new Promise(() => {}) })
    draw(overlay(0), [40, 80], [200, 160])
    expect(summary()).toContain('Noch kein Balken gezogen.')
  })
})

describe('audit 2026-12-21: the draft is never lost or misapplied by accident', () => {
  it('Delete outside a bar does not delete the entry being redacted', async () => {
    const calls = await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    // audit round 7: a user who answers the discard question with OK must still not delete it; without
    // the spy jsdom's confirm answers undefined and the test passed even without the key guard
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.keyDown(document.body, { key: 'Delete' })
    await new Promise((r) => { setTimeout(r, 50) }) // the delete would go out asynchronously
    expect(confirm).not.toHaveBeenCalled()
    expect(callsOf(calls, 'dispatch')).toHaveLength(0)
    expect(screen.getByTestId('redact-panel')).toBeInTheDocument()
    expect(summary()).toContain('1 Balken')
    confirm.mockRestore()
  })

  it('Insert outside a bar does not grab the entry being redacted', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.keyDown(document.body, { key: 'Insert' })
    expect(document.querySelector('.grabbed')).toBeNull()
    expect(confirm).not.toHaveBeenCalled()
    expect(summary()).toContain('1 Balken')
    confirm.mockRestore()
  })

  it('arrow keys outside a bar do not switch the entry (the draft stays)', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.keyDown(document.body, { key: 'ArrowDown' })
    fireEvent.keyDown(document.body, { key: 'ArrowUp' })
    expect(confirm).not.toHaveBeenCalled()
    confirm.mockRestore()
    expect(screen.getByRole('heading', { name: /alpha/ })).toBeInTheDocument()
    expect(summary()).toContain('1 Balken')
  })

  it('selecting another entry with an unapplied draft asks first; declining keeps mode and bars', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.click(screen.getByText(/beta/))
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(confirm.mock.calls[0][0]).toContain('noch nicht angewendet')
    confirm.mockRestore()
    expect(screen.getByTestId('redact-panel')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /alpha/ })).toBeInTheDocument()
    expect(summary()).toContain('1 Balken')
  })

  it('the context menu „Schwärzen…“ of another entry asks too and keeps the draft when declined', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.contextMenu(screen.getByText(/beta/))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Schwärzen…' }))
    expect(confirm).toHaveBeenCalled()
    confirm.mockRestore()
    expect(screen.getByRole('heading', { name: /alpha/ })).toBeInTheDocument()
    expect(summary()).toContain('1 Balken')
  })

  it('„Schwärzen beenden“ with bars asks; without bars it does not', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.click(screen.getByRole('button', { name: 'Schwärzen beenden' }))
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('redact-panel')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Alle Balken löschen' }))
    fireEvent.click(screen.getByRole('button', { name: 'Schwärzen beenden' }))
    expect(confirm).toHaveBeenCalledTimes(1)
    confirm.mockRestore()
    expect(screen.queryByTestId('redact-panel')).toBeNull()
  })

  it('„Als Kopie schwärzen“ warns that the unredacted original stays in the document — before and after', async () => {
    await startMode()
    expect(screen.getByTestId('redact-copy-warning').textContent).toMatch(/Original bleibt im Dokument.*Speichern.*Export.*DATEV/)
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    const res = await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
    expect(within(res).getByTestId('redact-copy-warning').textContent).toMatch(/Original bleibt im Dokument.*DATEV/)
  })

  it('the replace result does not claim a checked removal, only the structural check', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    const res = await screen.findByRole('dialog', { name: 'Geschwärzt' })
    expect(res.textContent).not.toContain('Die Selbstprüfung hat bestanden.')
    expect(res.textContent).toContain('Selbstprüfung des Aufbaus')
    expect(res.textContent).toContain('prüft sie nicht')
    expect(within(res).queryByTestId('redact-copy-warning')).toBeNull()
  })

  it('confirming after the bars were dropped under the open dialog says so instead of doing nothing', async () => {
    const fresh = { current: null }
    const calls = await startMode({ get_state: () => fresh.current })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog', { name: 'Im Original schwärzen?' })
    ver = 2 // e.g. the PDF tool saved the entry back meanwhile
    const next = { ...TREE, children: [{ ...TREE.children[0], status: 'erfasst' }, TREE.children[1]] }
    fresh.current = { ok: true, session: 's', tree: next, can_undo: false, can_redo: false }
    await refocusUntil(() => expect(summary()).toContain('Noch kein Balken gezogen.'))
    // audit round 12: the open question closes at once (it read „0 Balken auf den Seiten  …“) and says why
    const res = await screen.findByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })
    expect(screen.queryByRole('alertdialog', { name: 'Im Original schwärzen?' })).toBeNull()
    expect(res.textContent).toContain('nichts geschwärzt')
    expect(callsOf(calls, 'redact')).toHaveLength(1) // only the first round trip that asked
  })

  it('after „Als Kopie schwärzen“ the copy is selected without any discard question', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false) // „Abbrechen“ if it were asked
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
    await waitFor(() => expect(screen.getByText('alpha (geschwärzt)').closest('[aria-selected]')).toHaveAttribute('aria-selected', 'true'))
    expect(confirm).not.toHaveBeenCalled()
    confirm.mockRestore()
  })

  it('a token for older content is reported as such, not as „expired“', async () => {
    await startMode({
      redact: (s, id, regions, mode, all, tok) => (tok
        ? { ok: false, code: 'content_changed', error: 'Fremdtext des Kerns, der nicht angezeigt werden darf.' }
        : { ok: false, code: 'needs_confirmation', confirmation: 't', warnings: [], error: 'x' }),
    })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    const res = await screen.findByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })
    // the mock's own text differs, so only the FAIL_TITLES entry for the code can produce this
    expect(res.textContent).toContain('seit der Rückfrage geändert')
    expect(res.textContent).not.toContain('Fremdtext')
    expect(res.textContent).not.toContain('abgelaufen')
    expect(summary()).toContain('1 Balken')
  })

  it('Ctrl+O: discarding confirmed but the file dialog cancelled keeps mode and bars', async () => {
    const calls = await startMode({ open_file: () => ({ ok: false, error: 'cancelled' }) })
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.keyDown(document.body, { key: 'o', ctrlKey: true })
    await waitFor(() => expect(callsOf(calls, 'open_file')).toHaveLength(1))
    confirm.mockRestore()
    await new Promise((r) => { setTimeout(r, 50) })
    expect(screen.getByTestId('redact-panel')).toBeInTheDocument()
    expect(summary()).toContain('1 Balken')
  })

  it('no bar can be drawn while „Als Kopie schwärzen“ runs (it would vanish silently)', async () => {
    let release
    const gate = new Promise((resolve) => { release = resolve })
    await startMode({
      redact: (s, id, regions, mode) => gate.then(() => ({ ok: true, session: 's', tree: TREE_COPY, mode, node_id: 'A2', warnings: [], can_undo: true, can_redo: false })),
    })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Schwärzen beenden' })).toBeDisabled())
    draw(overlay(1), [40, 80], [200, 160])
    expect(summary()).toContain('1 Balken')
    release()
    await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
  })

  it('an existing bar cannot be moved, deleted or undone while „Als Kopie schwärzen“ runs (the change would vanish silently)', async () => {
    let release
    const gate = new Promise((resolve) => { release = resolve })
    await startMode({
      redact: (s, id, regions, mode) => gate.then(() => ({ ok: true, session: 's', tree: TREE_COPY, mode, node_id: 'A2', warnings: [], can_undo: true, can_redo: false })),
    })
    draw(overlay(0), [40, 80], [200, 160])
    draw(overlay(0), [40, 200], [200, 260])
    const place = () => screen.getAllByTestId('redact-bar').map((b) => `${b.style.left}/${b.style.top}/${b.style.width}`).join(' ')
    const before = place()
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Schwärzen beenden' })).toBeDisabled())
    const bar = screen.getAllByTestId('redact-bar')[0]
    fireEvent.pointerDown(bar, { clientX: 100, clientY: 100, button: 0, pointerId: 1 })
    fireEvent.pointerMove(bar, { clientX: 140, clientY: 180, pointerId: 1 })
    fireEvent.pointerUp(bar, { clientX: 140, clientY: 180, pointerId: 1 })
    expect(place()).toBe(before)
    fireEvent.keyDown(screen.getAllByTestId('redact-bar')[0], { key: 'ArrowRight' })
    expect(place()).toBe(before)
    fireEvent.keyDown(screen.getAllByTestId('redact-bar')[0], { key: 'z', ctrlKey: true })
    expect(screen.getAllByTestId('redact-bar')).toHaveLength(2)
    fireEvent.keyDown(screen.getAllByTestId('redact-bar')[0], { key: 'Delete' })
    expect(screen.getAllByTestId('redact-bar')).toHaveLength(2)
    expect(place()).toBe(before)
    release()
    await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
  })

  it('Enter in the page-range field does nothing while „Als Kopie schwärzen“ runs (no misleading „Zuerst einen Balken auswählen“)', async () => {
    let release
    const gate = new Promise((resolve) => { release = resolve })
    await startMode({
      redact: (s, id, regions, mode) => gate.then(() => ({ ok: true, session: 's', tree: TREE_COPY, mode, node_id: 'A2', warnings: [], can_undo: true, can_redo: false })),
    })
    fireEvent.click(screen.getByRole('button', { name: 'Balken hinzufügen' }))
    fireEvent.change(screen.getByRole('textbox'), { target: { value: '2-3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Schwärzen beenden' })).toBeDisabled())
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' })
    expect(summary()).toContain('1 Balken')
    expect(summary()).not.toContain('Zuerst einen Balken auswählen')
    release()
    await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
  })

  it('focus lands on the panel after the result of „Auf Original anwenden…“ is closed, not on <body>', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const opener = screen.getByRole('button', { name: 'Auf Original anwenden…' })
    opener.focus() // a real click focuses the button; fireEvent does not
    fireEvent.click(opener)
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    const res = await screen.findByRole('dialog', { name: 'Geschwärzt' })
    fireEvent.click(within(res).getByRole('button', { name: 'Schließen' }))
    await waitFor(() => expect(screen.getByTestId('redact-panel')).toHaveFocus())
  })

  // behaviour only: the new tree row takes focus itself before the dialog mounts, so this passes even
  // without restoreFocus; the fallback order is pinned by the redactionFocusTarget tests (round 15)
  it('focus lands on the selected copy after the „Als Kopie schwärzen“ result is closed', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const opener = screen.getByRole('button', { name: 'Als Kopie schwärzen' })
    opener.focus()
    fireEvent.click(opener)
    const res = await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
    fireEvent.click(within(res).getByRole('button', { name: 'Schließen' }))
    await waitFor(() => expect(screen.getByText('alpha (geschwärzt)').closest('[role="treeitem"]')).toHaveFocus())
  })

  it('Ctrl+O with an unapplied draft asks first; declining opens nothing', async () => {
    const calls = await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.keyDown(document.body, { key: 'o', ctrlKey: true })
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(confirm.mock.calls[0][0]).toContain('noch nicht angewendet')
    confirm.mockRestore()
    await new Promise((r) => { setTimeout(r, 50) })
    expect(callsOf(calls, 'open_file')).toHaveLength(0)
    expect(summary()).toContain('1 Balken')
  })
})

describe('audit 2026-12-23: no silent loss of the draft', () => {
  const gated = () => {
    let release
    const gate = new Promise((resolve) => { release = resolve })
    return { release, redact: (s, id, regions, mode) => gate.then(() => ({ ok: true, session: 's', tree: TREE_COPY, mode, node_id: 'A2', warnings: [], can_undo: true, can_redo: false })) }
  }

  it('Ctrl+click on the entry being redacted (deselecting it) asks; declining keeps mode and bars', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.click(screen.getByText('alpha'), { ctrlKey: true })
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(confirm.mock.calls[0][0]).toContain('noch nicht angewendet')
    confirm.mockRestore()
    expect(screen.getByTestId('redact-panel')).toBeInTheDocument()
    expect(summary()).toContain('1 Balken')
  })

  it('context menu „Löschen“ of ANOTHER entry keeps the entry being redacted selected and its bars', async () => {
    // a third entry after beta: the old code moved the selection to it (the next row after the deleted one)
    const gamma = { id: 'C', name: 'gamma', is_folder: false, pdf_length: 1, has_source: true, children: [] }
    const three = { ...TREE, children: [...TREE.children, gamma] }
    const calls = await startMode({
      open: () => ({ ok: true, session: 's', tree: three, can_undo: false, can_redo: false }),
      dispatch: () => ({ ok: true, session: 's', tree: { ...TREE, children: [TREE.children[0], gamma] }, can_undo: true, can_redo: false }),
    })
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.contextMenu(screen.getByText('beta'))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Löschen' }))
    await waitFor(() => expect(callsOf(calls, 'dispatch')).toHaveLength(1))
    await waitFor(() => expect(screen.queryByText('beta')).toBeNull())
    expect(confirm).not.toHaveBeenCalled()
    confirm.mockRestore()
    expect(screen.getByTestId('redact-panel')).toBeInTheDocument()
    expect(summary()).toContain('1 Balken')
  })

  it('context menu „Löschen“ of the entry being redacted asks; declining deletes nothing', async () => {
    const calls = await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.contextMenu(screen.getByText('alpha'))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Löschen' }))
    expect(confirm).toHaveBeenCalledTimes(1)
    confirm.mockRestore()
    await new Promise((r) => { setTimeout(r, 50) })
    expect(callsOf(calls, 'dispatch')).toHaveLength(0)
    expect(summary()).toContain('1 Balken')
  })

  it('Ctrl+Z / Ctrl+Y outside a bar undo and redo the bars, never a document step', async () => {
    const calls = await startMode({ open: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: true }) })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.keyDown(document.body, { key: 'z', ctrlKey: true })
    expect(summary()).toContain('Noch kein Balken gezogen.')
    fireEvent.keyDown(document.body, { key: 'y', ctrlKey: true })
    expect(summary()).toContain('1 Balken')
    fireEvent.keyDown(document.body, { key: 'z', ctrlKey: true })
    fireEvent.keyDown(document.body, { key: 'Z', ctrlKey: true, shiftKey: true })
    expect(summary()).toContain('1 Balken')
    await new Promise((r) => { setTimeout(r, 50) })
    expect(callsOf(calls, 'undo')).toHaveLength(0)
    expect(callsOf(calls, 'redo')).toHaveLength(0)
  })

  it('the failure after dropped bars does not claim the bars are still there', async () => {
    const fresh = { current: null }
    await startMode({ get_state: () => fresh.current })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog', { name: 'Im Original schwärzen?' })
    ver = 2
    fresh.current = { ok: true, session: 's', tree: { ...TREE, children: [{ ...TREE.children[0], status: 'erfasst' }, TREE.children[1]] }, can_undo: false, can_redo: false }
    await refocusUntil(() => expect(summary()).toContain('Noch kein Balken gezogen.'))
    const res = await screen.findByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })
    expect(res.textContent).toContain('Balken neu ziehen')
    expect(res.textContent).not.toContain('Die Balken bleiben stehen')
  })

  it('the context menu of the entry being redacted offers no command that would drop its bars', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.contextMenu(screen.getByText('alpha'))
    await screen.findByRole('menu')
    expect(screen.queryByRole('menuitem', { name: 'Schwärzen…' })).toBeNull()   // would start again, bars gone
    expect(screen.queryByRole('menuitem', { name: /Aufteilen/ })).toBeNull()     // replaces the entry
    expect(screen.getByRole('menuitem', { name: 'Löschen' })).toBeInTheDocument() // asks (test above)
    expect(summary()).toContain('1 Balken')
  })

  it('the toolbar undo / redo of the document wait while bars are drawn', async () => {
    await startMode({ open: () => ({ ok: true, session: 's', tree: TREE, can_undo: true, can_redo: true }) })
    expect(screen.getByRole('button', { name: 'Rückgängig' })).toBeEnabled()
    draw(overlay(0), [40, 80], [200, 160])
    expect(screen.getByRole('button', { name: 'Rückgängig' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Wiederholen' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Alle Balken löschen' }))
    expect(screen.getByRole('button', { name: 'Rückgängig' })).toBeEnabled()
  })

  it('while „Als Kopie schwärzen“ runs, the toolbar „Schwärzen“ switch and context menu „Löschen“ do nothing', async () => {
    const g = gated()
    const calls = await startMode({ redact: g.redact })
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Schwärzen beenden' })).toBeDisabled())
    // audit round 6: the switch is greyed out, and the refused „Löschen“ says why (never silently)
    expect(screen.getByRole('button', { name: 'Schwärzen' })).toBeDisabled()
    expect(screen.getByTestId('redact-panel')).toBeInTheDocument()
    fireEvent.contextMenu(screen.getByText('beta'))
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Löschen' }))
    expect(await screen.findByText(/Schwärzen läuft – bitte warten/)).toBeInTheDocument()
    expect(callsOf(calls, 'dispatch')).toHaveLength(0)
    expect(confirm).not.toHaveBeenCalled()
    g.release()
    await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
    confirm.mockRestore()
  })

  it('while „Als Kopie schwärzen“ runs, clicking another entry and Ctrl+O do nothing (no misleading question)', async () => {
    const g = gated()
    const calls = await startMode({ redact: g.redact })
    draw(overlay(0), [40, 80], [200, 160])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Schwärzen beenden' })).toBeDisabled())
    fireEvent.click(screen.getByText('beta'))
    expect(await screen.findByText(/Schwärzen läuft – bitte warten/)).toBeInTheDocument()   // never silently
    fireEvent.keyDown(document.body, { key: 'o', ctrlKey: true })
    expect(confirm).not.toHaveBeenCalled()
    expect(screen.getByRole('heading', { name: /alpha/ })).toBeInTheDocument()
    g.release()
    await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
    await waitFor(() => expect(screen.getByText('alpha (geschwärzt)').closest('[aria-selected]')).toHaveAttribute('aria-selected', 'true'))
    confirm.mockRestore()
    expect(callsOf(calls, 'open_file')).toHaveLength(0)
  })
})

describe('audit 2026-12-24 round 7', () => {
  it('the „Schwärzen läuft“ refusal goes away when the call ends, also when it fails', async () => {
    let release
    const gate = new Promise((resolve) => { release = resolve })
    await startMode({ redact: () => gate.then(() => ({ ok: false, code: 'node_locked', message: 'gesperrt' })) })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Schwärzen beenden' })).toBeDisabled())
    fireEvent.click(screen.getByText('beta'))
    expect(await screen.findByText(/Schwärzen läuft – bitte warten/)).toBeInTheDocument()
    release()
    await screen.findByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })
    await waitFor(() => expect(screen.queryByText(/Schwärzen läuft – bitte warten/)).toBeNull())
  })
})

describe('audit 2026-12-24 round 12', () => {
  it('„Ganze Datei rastern“ does not carry over into the next mode after „Als Kopie schwärzen“', async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('checkbox', { name: /Ganze Datei rastern/ }))
    expect(screen.getByRole('checkbox', { name: /Ganze Datei rastern/ })).toBeChecked()
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
    fireEvent.click(screen.getByRole('button', { name: 'Schließen' }))
    await waitFor(() => expect(screen.getByText('alpha (geschwärzt)').closest('[aria-selected]')).toHaveAttribute('aria-selected', 'true'))
    const btn = screen.getByRole('button', { name: 'Schwärzen' })
    await waitFor(() => expect(btn).toBeEnabled())
    fireEvent.click(btn)
    await screen.findByTestId('redact-panel')
    expect(screen.getByRole('checkbox', { name: /Ganze Datei rastern/ })).not.toBeChecked()
  })
})

describe('audit 2026-12-24 round 10', () => {
  it('a refused „Sicherungskopie weglassen“ is no failed redaction: the page IS redacted', async () => {
    // the backend's own text (core/api.py forgo_original_backup), also a key in en.js
    const refusal = 'Die Sicherungskopie kann nur nach einer Schwärzung dieser geöffneten Datei weggelassen werden.'
    await startMode({ forgo_original_backup: () => Promise.resolve({ ok: false, error: refusal }) })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    await screen.findByRole('dialog', { name: 'Geschwärzt' })
    fireEvent.click(screen.getByRole('button', { name: /Sicherungskopie beim Speichern weglassen/ }))
    expect(await screen.findByText(new RegExp(refusal))).toBeInTheDocument()
    expect(screen.queryByRole('alertdialog', { name: 'Schwärzen fehlgeschlagen' })).toBeNull()
    expect(screen.queryByText(/Das Dokument wurde nicht verändert/)).toBeNull()
    expect(screen.queryByRole('dialog', { name: 'Geschwärzt' })).toBeNull() // closed: the reason is in the error line
    confirm.mockRestore()
  })
})

describe('audit 2026-12-24 round 14', () => {
  it('„Sicherungskopie weglassen“ is locked while its call runs, so a second click sends nothing', async () => {
    let settle
    const calls = await startMode({ forgo_original_backup: () => new Promise((r) => { settle = r }) })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    await screen.findByRole('dialog', { name: 'Geschwärzt' })
    const forgo = screen.getByRole('button', { name: /Sicherungskopie beim Speichern weglassen/ })
    fireEvent.click(forgo)
    await waitFor(() => expect(forgo).toBeDisabled())
    fireEvent.click(forgo)
    expect(callsOf(calls, 'forgo_original_backup')).toHaveLength(1)
    expect(confirm).toHaveBeenCalledTimes(1)
    settle({ ok: true })
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Geschwärzt' })).toBeNull())
    confirm.mockRestore()
  })
})

describe('audit 2026-12-24 round 8', () => {
  it('starting the mode ends a keyboard carry (Insert) instead of leaving it stuck', async () => {
    installApi()
    render(<App />)
    fireEvent.click(await screen.findByText(/alpha/))
    fireEvent.keyDown(document.body, { key: 'Insert' })
    await waitFor(() => expect(document.querySelector('.grabbed')).not.toBeNull())
    const btn = screen.getByRole('button', { name: 'Schwärzen' })
    await waitFor(() => expect(btn).toBeEnabled())
    fireEvent.click(btn)
    await screen.findByTestId('redact-panel')
    // the mode swallows Insert/arrows, so a carry left open could only be ended by Esc
    expect(document.querySelector('.grabbed')).toBeNull()
  })
})

describe('audit 2026-12-23 round 3', () => {
  it('„Ganze Datei rastern“ is frozen while a redaction call runs (the token is bound to it)', async () => {
    let release
    const gate = new Promise((resolve) => { release = resolve })
    await startMode({
      redact: (s, id, regions, mode) => gate.then(() => ({ ok: true, session: 's', tree: TREE_COPY, mode, node_id: 'A2', warnings: [], can_undo: true, can_redo: false })),
    })
    draw(overlay(0), [40, 80], [200, 160])
    const box = screen.getByRole('checkbox', { name: /Ganze Datei rastern/ })
    expect(box).toBeEnabled()
    fireEvent.click(screen.getByRole('button', { name: 'Als Kopie schwärzen' }))
    await waitFor(() => expect(box).toBeDisabled())
    release()
    await screen.findByRole('dialog', { name: 'Geschwärzte Kopie angelegt' })
  })

  it('Esc does not close the question while the redaction it started runs (audit round 76)', async () => {
    let release
    const gate = new Promise((resolve) => { release = resolve })
    await startMode({ redact: (s, id, regions, mode, all, tok) => (tok
      ? gate.then(() => ({ ok: true, session: 's', tree: TREE, mode, node_id: id, warnings: [], can_undo: false, can_redo: false }))
      : { ok: false, code: 'needs_confirmation', confirmation: 'tok1', error: 'x', warnings: [] }) })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    const ask = await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    await waitFor(() => expect(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' })).toBeDisabled())
    fireEvent.keyDown(ask, { key: 'Escape' })
    fireEvent.mouseDown(ask.parentElement)
    fireEvent.click(ask.parentElement)
    expect(ask).toBeInTheDocument()
    release()
    await screen.findByRole('dialog', { name: 'Geschwärzt' })
  })

  it('after „Unwiderruflich schwärzen“ the new bytes are no „page shape changed“ under bars', async () => {
    await startMode({
      redact: (s, id, regions, mode, all, tok) => {
        if (!tok) return { ok: false, code: 'needs_confirmation', confirmation: 'tok1', error: 'x', warnings: [] }
        ver = 2 // the redacted entry has a new content version
        return { ok: true, session: 's', tree: { ...TREE, children: [{ ...TREE.children[0] }, TREE.children[1]] }, mode, node_id: id, warnings: [], can_undo: false, can_redo: false }
      },
    })
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: 'Auf Original anwenden…' }))
    await screen.findByRole('alertdialog')
    fireEvent.click(screen.getByRole('button', { name: 'Unwiderruflich schwärzen' }))
    const res = await screen.findByRole('dialog', { name: 'Geschwärzt' })
    fireEvent.click(within(res).getByRole('button', { name: 'Schließen' }))
    await waitFor(() => expect(summary()).toContain('Noch kein Balken gezogen.'))
    await new Promise((r) => { setTimeout(r, 100) }) // the preview re-reads the page geometry meanwhile
    expect(summary()).not.toContain('Seitenform')
  })

  it('the context menu of the entry being redacted does not offer „Im PDF-Tool öffnen“', async () => {
    await startMode()
    fireEvent.contextMenu(screen.getByText('alpha'))
    expect(await screen.findByRole('menuitem', { name: 'Im PDF-Tool öffnen' })).toBeInTheDocument() // no bars yet
    fireEvent.keyDown(document.activeElement, { key: 'Escape' })
    fireEvent.click(document.querySelector('.cm-backdrop') || document.body)
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.contextMenu(screen.getByText('alpha'))
    await screen.findByRole('menu')
    expect(screen.queryByRole('menuitem', { name: 'Im PDF-Tool öffnen' })).toBeNull()
  })
})

describe('audit 2026-12-24 round 15: redactionFocusTarget', () => {
  const mount = (html) => { const box = document.createElement('div'); box.innerHTML = html; document.body.append(box); return box }
  it('prefers the open redaction panel', () => {
    const box = mount('<div data-testid="redact-panel" tabindex="-1"></div><div role="tree"><div role="treeitem" aria-selected="true"></div></div>')
    expect(redactionFocusTarget()).toBe(box.querySelector('[data-testid="redact-panel"]'))
    box.remove()
  })
  it('falls back to the selected tree row once the panel is gone (the copy is selected)', () => {
    const box = mount('<div role="tree"><div role="treeitem" aria-selected="false"></div><div role="treeitem" aria-selected="true" id="sel"></div></div>')
    expect(redactionFocusTarget()).toBe(box.querySelector('#sel'))
    box.remove()
  })
  it('answers null without panel or selected row', () => {
    const box = mount('<div role="tree"><div role="treeitem" aria-selected="false"></div></div>')
    expect(redactionFocusTarget()).toBeNull()
    box.remove()
  })
})

describe('audit round 24', () => {
  it.each([
    ['Als Kopie schwärzen', { ok: false, error: 'unknown session' }],
    ['Als Kopie schwärzen', { ok: true, session: 's', tree: TREE_COPY, mode: 'copy', node_id: 'A2', warnings: [], can_undo: true, can_redo: false }],
    ['Auf Original anwenden…', { ok: false, code: 'needs_confirmation', confirmation: 'tok1', error: 'x', warnings: WARN }],
  ])('„%s“ answered after another document was opened: says so, no question, no foreign tree', async (label, late) => {
    const OTHER = { id: 'r2', name: 'Andere', is_folder: true, datev: null, children: [{ id: 'X', name: 'gamma', is_folder: false, pdf_length: 1, has_source: true, children: [] }] }
    let answer, opened
    await startMode({
      open_file: () => new Promise((r) => { opened = r }),
      redact: () => new Promise((r) => { answer = r }),
    })
    fireEvent.keyDown(document.body, { key: 'o', ctrlKey: true }) // a large file: still loading
    await waitFor(() => expect(opened).toBeTypeOf('function'))
    draw(overlay(0), [40, 80], [200, 160])
    fireEvent.click(screen.getByRole('button', { name: label }))
    await waitFor(() => expect(answer).toBeTypeOf('function'))
    opened({ ok: true, session: 's', tree: OTHER, can_undo: false, can_redo: false })
    await screen.findByText(/gamma/)
    answer(late)
    const dialog = await waitFor(() => { const d = document.querySelector('[aria-modal="true"]'); expect(d).not.toBeNull(); return d })
    expect(dialog.textContent).toContain('Inzwischen wurde ein anderes Dokument geöffnet – die Schwärzung wurde nicht übernommen.')
    expect(dialog.textContent).not.toContain('Die Balken bleiben stehen')
    expect(screen.getByText(/gamma/)).toBeInTheDocument()
  })
})

describe('audit round 26: the message about copied bars', () => {
  const copied = /2 Balken auf weiteren Seiten angelegt/
  const text = () => screen.getByTestId('redact-summary').textContent
  const copyBar = async () => {
    await startMode()
    draw(overlay(0), [40, 80], [200, 120])
    fireEvent.focus(screen.getByTestId('redact-bar'))
    fireEvent.change(document.querySelector('.redact-range'), { target: { value: '2-3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Übertragen' }))
    expect(text()).toMatch(copied)
  }

  it('goes when the bars change', async () => {
    await copyBar()
    fireEvent.click(screen.getByRole('button', { name: 'Balken rückgängig' }))
    expect(text()).not.toMatch(copied)
  })

  it('does not follow to another entry', async () => {
    await copyBar()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.contextMenu(screen.getByText(/beta/))
    fireEvent.click(await screen.findByText('Schwärzen…'))
    await waitFor(() => expect(screen.getByTestId('redact-panel').querySelector('h3').textContent).toContain('beta'))
    expect(text()).not.toMatch(copied)
    expect(document.querySelector('.redact-range').value).toBe('')
  })
})

describe('audit round 29: a file is never written unredacted without a word while bars are only drawn', () => {
  const question = /noch nicht angewendet.*ungeschwärzt/
  const withBar = async (answer, overrides) => {
    const calls = await startMode(overrides)
    draw(overlay(0), [40, 80], [200, 120])
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(answer)
    return { calls, confirm }
  }
  const tick = () => new Promise((resolve) => { setTimeout(resolve, 20) })

  it.each([
    ['export', () => fireEvent.click(screen.getByRole('button', { name: 'Export PDF' }))],
    ['save', () => fireEvent.keyDown(window, { key: 's', ctrlKey: true })],
    ['save as', () => { fireEvent.click(screen.getByLabelText('Weitere Speicheroptionen')); fireEvent.click(screen.getByRole('menuitem', { name: /Speichern unter/ })) }],
  ])('%s asks; „Abbrechen“ writes nothing and keeps the bar', async (_name, act) => {
    const { calls, confirm } = await withBar(false)
    act()
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(confirm.mock.calls[0][0]).toMatch(question)
    await tick()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(callsOf(calls, 'save_info')).toHaveLength(0)
    expect(summary()).toContain('1 Balken')
    confirm.mockRestore()
  })

  it.each([
    ['write-back', { doc_guid: 'g', file_id: 1 }, 'Nach DATEV zurückschreiben', 'save_to_datev'],
    ['filing', null, 'Nach DATEV ablegen', 'datev_clients'],
  ])('DATEV %s asks too', async (_name, datev, label, method) => {
    const { calls, confirm } = await withBar(false, {
      open: () => ({ ok: true, session: 's', tree: { ...TREE, datev }, can_undo: false, can_redo: false }),
      datev_status: () => ({ ok: true, datev_mode: true, connected: true }) })
    const button = await screen.findByText(label)
    await waitFor(() => expect(button).toBeEnabled())
    fireEvent.click(button)
    expect(confirm).toHaveBeenCalledTimes(1)
    expect(confirm.mock.calls[0][0]).toMatch(question)
    await tick()
    expect(callsOf(calls, method)).toHaveLength(0)
    confirm.mockRestore()
  })

  it('exporting the folder that holds the entry asks as well', async () => {
    const tree = { ...TREE, children: [{ id: 'F', name: 'Mappe', is_folder: true, collapsed: false, children: TREE.children }] }
    const { confirm } = await withBar(false, { open: () => ({ ok: true, session: 's', tree, can_undo: false, can_redo: false }) })
    fireEvent.contextMenu(screen.getByText(/Mappe/))
    fireEvent.click(await screen.findByText('Als PDF exportieren'))
    expect(confirm.mock.calls.map((c) => c[0]).filter((text) => question.test(text))).toHaveLength(1)
    await tick()
    expect(screen.queryByRole('dialog')).toBeNull()
    confirm.mockRestore()
  })

  it('goes on after „OK“, and exporting only another entry needs no question', async () => {
    const { calls, confirm } = await withBar(true)
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await waitFor(() => expect(callsOf(calls, 'save_file')).toHaveLength(1))
    expect(confirm).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(screen.getByRole('button', { name: 'Export PDF' })).toBeEnabled())
    fireEvent.contextMenu(screen.getByText(/beta/))
    fireEvent.click(await screen.findByText('Als PDF exportieren'))
    await screen.findByRole('dialog')
    expect(confirm).toHaveBeenCalledTimes(1)
    confirm.mockRestore()
  })
})
