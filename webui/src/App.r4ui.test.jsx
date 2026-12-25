// Regression tests for the round-4 follow-up (R3N-1 group-view navigation + R3N-T3 coverage gaps).
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'

const leaf = (id, name, tags = []) => ({ id, name, is_folder: false, pdf_length: 1, has_source: true, tags, children: [] })
const folder = (id, name, children, extra = {}) => ({ id, name, is_folder: true, collapsed: false, tags: [], children, ...extra })
const root = (children) => ({ id: 'root', name: 'Dok', is_folder: true, children })

function installApi(tree) {
  const calls = []
  const resp = () => ({ ok: true, session: 's', tree, can_undo: false, can_redo: false })
  const base = {
    config: () => ({ ok: true, dev: false, default_dpi: 150 }),
    open: resp, dispatch: resp, import_bytes: () => ({ ...resp(), imported: 1 }),
    set_dirty: () => ({ ok: true }), page_count: () => ({ ok: true, count: 0 }),
    page_dims: () => ({ ok: true, dims: [] }), render_window: () => ({ ok: true, pages: [] }),
  }
  const api = new Proxy({}, { get(t, p) {
    if (typeof p !== 'string' || p === 'then') return undefined
    return (...a) => { calls.push({ method: p, args: a }); return (base[p] || (() => ({ ok: true })))(...a) }
  } })
  window.pywebview = { api }
  return calls
}
const dispatches = (calls) => calls.filter((c) => c.method === 'dispatch').map((c) => c.args[1])
const settle = () => new Promise((r) => setTimeout(r, 120))
const DT = () => ({ types: [], setData() {}, effectAllowed: '' })

beforeEach(() => { try { localStorage.clear() } catch { /* */ } })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks() })


const selText = (c) => [...c.querySelectorAll('.row.selected')].map((r) => r.textContent).join('|')
const press = (key, extra = {}) => fireEvent.keyDown(window, { key, ...extra })
const search = (c, v) => fireEvent.change(c.querySelector('.tvb-search input'), { target: { value: v } })

describe('R3N-1 arrow navigation in the group-by-tag view', () => {
  // x carries two tags → it is listed under group A AND group B (same id, two rows)
  const T = root([leaf('x', 'Xray', ['A', 'B']), leaf('y', 'Yankee', ['A']), leaf('z', 'Zulu', ['B'])])
  it('walks x,y,x,z and reaches z (no ping-pong between the first x and y)', async () => {
    installApi(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    fireEvent.click(screen.getAllByText(/Xray/)[0])
    press('ArrowDown'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Yankee/)
    press('ArrowDown'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Xray/) // second x row, header of group B skipped
    expect(selText(container)).not.toMatch(/Yankee/)
    press('ArrowDown'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Zulu/)
  })
  it('goes on from the row that was clicked, not from the first row of the entry (audit round 46)', async () => {
    installApi(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    const second = screen.getAllByText(/Xray/)[1]
    fireEvent.mouseDown(second); fireEvent.click(second)
    press('ArrowDown'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Zulu/)
  })
  it('the focus goes to the row that is meant, not to the first row of the entry (audit round 47)', async () => {
    installApi(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    fireEvent.click(screen.getByText(/Yankee/))
    press('ArrowDown'); await waitFor(() => {})
    expect(document.activeElement).toBe(screen.getAllByText(/Xray/)[1].closest('[data-row]'))
  })
  it('a right click elsewhere does not move the starting point of the arrows (audit round 47)', async () => {
    installApi(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    const second = screen.getAllByText(/Xray/)[1]
    fireEvent.mouseDown(second); fireEvent.click(second)
    fireEvent.mouseDown(screen.getByText(/Yankee/), { button: 2 })
    press('ArrowDown'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Zulu/)
  })
  it('Shift+click marks the rows between, starting at the row that was clicked (audit round 49)', async () => {
    installApi(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    const second = screen.getAllByText(/Xray/)[1]
    fireEvent.mouseDown(second); fireEvent.click(second)
    fireEvent.click(screen.getByText(/Zulu/), { shiftKey: true })
    expect(selText(container)).toMatch(/Zulu/)
    expect(selText(container)).not.toMatch(/Yankee/)
    // the same from the keyboard's position, upwards into the first group
    press('ArrowUp'); await waitFor(() => {})
    fireEvent.click(screen.getByText(/Yankee/), { shiftKey: true })
    expect(selText(container)).toMatch(/Yankee/)
    expect(selText(container)).not.toMatch(/Zulu/)
  })
  it('a click on the other row of the chosen entry moves the start of a range there (audit round 50)', async () => {
    installApi(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    fireEvent.click(screen.getAllByText(/Xray/)[0])
    fireEvent.click(screen.getAllByText(/Xray/)[1])
    fireEvent.click(screen.getByText(/Zulu/), { shiftKey: true })
    expect(selText(container)).not.toMatch(/Yankee/)
  })
  it('after renaming the focus stays on the row that was edited (audit round 50)', async () => {
    installApi(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    const row = () => screen.getAllByText(/Xray/)[1].closest('[data-row]')
    for (const key of ['Enter', 'Escape']) {
      row().focus()
      fireEvent.click(row())
      press('F2'); await waitFor(() => expect(container.querySelector('.rename-input')).not.toBeNull())
      fireEvent.keyDown(container.querySelector('.rename-input'), { key })
      await waitFor(() => expect(container.querySelector('.rename-input')).toBeNull())
      expect(document.activeElement).toBe(row())
    }
  })
  it('a range starts at the marked entry after deleting, and nowhere after opening (audit round 50)', async () => {
    const all = [leaf('x', 'Xray', []), leaf('y', 'Yankee', []), leaf('z', 'Zulu', [])]
    installApi(root(all))
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    const { api } = window.pywebview
    window.pywebview.api = new Proxy(api, { get: (t, p) => (p === 'dispatch'
      ? () => ({ ok: true, session: 's', tree: root(all.slice(1)), can_undo: true, can_redo: false })
      : p === 'open_file' ? () => ({ ok: true, session: 's', tree: root(all), can_undo: false, can_redo: false }) : t[p]) })
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    fireEvent.click(screen.getByText(/Xray/))
    press('Delete'); await waitFor(() => expect(selText(container)).toMatch(/Yankee/))
    fireEvent.click(screen.getByText(/Zulu/), { shiftKey: true })
    expect(selText(container)).toMatch(/Yankee.*Zulu/)
    fireEvent.click(screen.getByText(/Zulu/))
    fireEvent.click(screen.getByRole('button', { name: /Öffnen/ }))
    await screen.findByText(/Xray/)
    fireEvent.click(screen.getByText(/Yankee/), { shiftKey: true })
    expect(selText(container)).not.toMatch(/Zulu/)
  })
  it('← and → stay in the group they start in (audit round 48)', async () => {
    const folder = { id: 'f', name: 'Folder', is_folder: true, tags: ['A', 'B'], children: [leaf('x', 'Xray', [])] }
    installApi(root([folder]))
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    const at = (text, i) => screen.getAllByText(text)[i].closest('[data-row]')
    const second = screen.getAllByText(/Folder/)[1]
    fireEvent.mouseDown(second); fireEvent.click(second)
    press('ArrowRight'); await waitFor(() => {})
    expect(document.activeElement).toBe(at(/Xray/, 1))
    press('ArrowLeft'); await waitFor(() => {})
    expect(document.activeElement).toBe(at(/Folder/, 1))
    press('ArrowLeft'); await waitFor(() => {}) // the heading of a group is no entry
    expect(document.activeElement).toBe(at(/Folder/, 1))
  })
  it('ArrowUp retraces the same rows', async () => {
    installApi(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    fireEvent.click(screen.getByText(/Zulu/))
    press('ArrowUp'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Xray/)
    press('ArrowUp'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Yankee/)
  })
})

describe('R3N-T3 coverage gaps (view mode)', () => {
  const viewTree = () => root([
    leaf('A', 'Telekom', ['Steuer']),
    folder('F', 'Mappe', [leaf('K', 'Kindblatt', ['Steuer'])], { collapsed: true, tags: ['Steuer'] }),
  ])
  it('skipId: ArrowDown never stops on a synthetic group header', async () => {
    installApi(root([leaf('a', 'Alpha', ['G1']), leaf('b', 'Beta', ['G2'])]))
    const { container } = render(<App />)
    await screen.findByText(/Alpha/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    fireEvent.click(screen.getByText(/Alpha/))
    press('ArrowDown'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Beta/)
  })
  it('ArrowRight on a view folder selects its child and does not persist an expand', async () => {
    const calls = installApi(viewTree())
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    search(container, 'Steuer')
    fireEvent.click(screen.getByText(/Mappe/))
    press('ArrowRight'); await waitFor(() => {})
    await settle()
    expect(dispatches(calls).filter((d) => d.type === 'SetCollapsed')).toEqual([])
    expect(selText(container)).toMatch(/Kindblatt/)
  })
  it('ArrowLeft on an expanded view folder does not persist a collapse', async () => {
    const calls = installApi(root([
      folder('F', 'Mappe', [leaf('K', 'Kindblatt', ['Steuer'])], { collapsed: false, tags: ['Steuer'] }),
    ]))
    const { container } = render(<App />)
    await screen.findByText(/Mappe/)
    search(container, 'Steuer')
    fireEvent.click(screen.getByText(/Mappe/))
    press('ArrowLeft')
    await settle()
    expect(dispatches(calls).filter((d) => d.type === 'SetCollapsed')).toEqual([])
  })
  it('Shift-range spans a persisted-collapsed folder that the view shows expanded', async () => {
    installApi(viewTree())
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    search(container, 'Steuer')
    fireEvent.click(screen.getByText(/Telekom/))
    fireEvent.click(screen.getByText(/Kindblatt/), { shiftKey: true })
    await waitFor(() => {})
    const s = selText(container)
    expect(s).toMatch(/Telekom/); expect(s).toMatch(/Mappe/); expect(s).toMatch(/Kindblatt/)
  })
})

describe('R3N-T3 Tree dragover swallow', () => {
  it('a row dragged over itself is not accepted by the list-level handler', async () => {
    installApi(root([leaf('L', 'Blatt'), leaf('Z', 'Zuletzt')]))
    render(<App />)
    await screen.findByText(/Blatt/)
    const l = screen.getByText(/Blatt/).closest('.row')
    const dt = DT()
    fireEvent.dragStart(l, { dataTransfer: dt })
    // fireEvent returns false when someone called preventDefault (= "drop allowed")
    expect(fireEvent.dragOver(l, { dataTransfer: dt })).toBe(true)
  })
})
