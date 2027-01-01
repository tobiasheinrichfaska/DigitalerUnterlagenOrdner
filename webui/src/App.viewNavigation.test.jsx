// Arrow keys, ranges and focus while a tag search or the group-by-tag view shows other rows than the tree has.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'
import { callsOf, dispatched, folder, installBridge, leaf, root, settle } from './test-bridge'

beforeEach(() => { localStorage.clear() })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks(); localStorage.clear() })

const selText = (c) => [...c.querySelectorAll('.row.selected')].map((r) => r.textContent).join('|')
const press = (key, extra = {}) => fireEvent.keyDown(window, { key, ...extra })
const search = (c, v) => fireEvent.change(c.querySelector('.tvb-search input'), { target: { value: v } })

describe('in a filtered view (audit R3-UI-3)', () => {
  it('ArrowDown stays on visible rows', async () => {
    installBridge(root(leaf('A', 'Telekom', { tags: ['Steuer'] }), leaf('C', 'Sonstiges'), leaf('D', 'Drittes', { tags: ['Steuer'] })))
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    fireEvent.change(container.querySelector('.tvb-search input'), { target: { value: 'Steuer' } })
    expect(screen.queryByText(/Sonstiges/)).toBeNull()
    fireEvent.click(screen.getByText(/Telekom/))
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    await waitFor(() => {})
    const sel = [...container.querySelectorAll('.row.selected')].map((r) => r.textContent)
    expect(sel.join('')).toMatch(/Drittes/)
  })
  it('ArrowDown enters a folder that is persisted-collapsed but shown expanded in the view', async () => {
    installBridge(root(
      leaf('A', 'Telekom', { tags: ['Steuer'] }),
      folder('F', 'Mappe', [leaf('K', 'Kindblatt', { tags: ['Steuer'] })], { collapsed: true, tags: ['Steuer'] }),
    ))
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    fireEvent.change(container.querySelector('.tvb-search input'), { target: { value: 'Steuer' } })
    fireEvent.click(screen.getByText(/Telekom/))
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    await waitFor(() => {})
    const sel = [...container.querySelectorAll('.row.selected')].map((r) => r.textContent)
    expect(sel.join('')).toMatch(/Kindblatt/)
  })
  it('an entry an undo takes away hands over to none: its neighbour may be hidden (audit round 80)', async () => {
    const [a, c] = [leaf('A', 'Telekom', { tags: ['Steuer'] }), leaf('C', 'Sonstiges')]
    const d = leaf('D', 'Drittes', { tags: ['Steuer'] })
    const doc = (...kids) => ({ ok: true, session: 's', tree: root(...kids), can_undo: true, can_redo: false })
    installBridge(root(a, c, d), { open: () => doc(a, c, d), undo: () => doc(c, d) })
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    search(container, 'Steuer')
    fireEvent.click(screen.getByText(/Telekom/))
    press('z', { ctrlKey: true })
    await waitFor(() => expect(screen.queryByText(/Telekom/)).toBeNull())
    await settle()
    search(container, '')
    expect(screen.getByText(/Sonstiges/)).toBeInTheDocument()
    expect(selText(container)).toBe('')
  })
  it('Insert picks nothing up: the places shown are not the places in the tree (audit round 77)', async () => {
    const calls = installBridge(root(leaf('A', 'Telekom', { tags: ['Steuer'] }), leaf('C', 'Sonstiges'), leaf('D', 'Drittes', { tags: ['Steuer'] })))
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    const pickUp = () => { fireEvent.click(screen.getByText(/Drittes/)); press('Insert') }
    search(container, 'Steuer')
    pickUp()
    await settle()
    expect(container.querySelectorAll('.row.grabbed')).toHaveLength(0)
    search(container, '') // the same keys in the whole tree do move it
    pickUp()
    expect(container.querySelectorAll('.row.grabbed')).toHaveLength(1)
    press('ArrowUp'); press('Insert')
    await waitFor(() => expect(dispatched(calls).filter((c) => /^Move/.test(c.type))).toHaveLength(1))
  })
})

describe('hidden rows are never reached (audit v4, W-8)', () => {
  const TAGGED = {
    id: 'root', name: 'Dok', is_folder: true, children: [
      leaf('A', 'Telekom', { tags: ['Steuer'] }),
      { id: 'F', name: 'Ordner', is_folder: true, collapsed: false, tags: [], children: [leaf('B', 'Quittung', { tags: [] })] },
      leaf('C', 'Sonstiges', { tags: [] }),
    ],
  }
  it('ArrowDown on the last visible row stays put; Left/Right never dispatch SetCollapsed on hidden folders', async () => {
    const calls = installBridge(TAGGED)
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    fireEvent.change(container.querySelector('.tvb-search input'), { target: { value: 'Steuer' } })
    expect(screen.queryByText(/Sonstiges/)).toBeNull()
    fireEvent.click(screen.getByText(/Telekom/))
    fireEvent.keyDown(window, { key: 'ArrowDown' })
    expect(document.querySelector('[aria-selected="true"]').textContent).toMatch(/Telekom/)   // not the hidden "Ordner"/"Sonstiges"
    fireEvent.keyDown(window, { key: 'ArrowLeft' })
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(callsOf(calls, 'dispatch').filter((c) => c.args[1].type === 'SetCollapsed')).toHaveLength(0)
  })
})

describe('in the group-by-tag view (audit R3N-1)', () => {
  // x carries two tags → it is listed under group A AND group B (same id, two rows)
  const T = root(leaf('x', 'Xray', { tags: ['A', 'B'] }), leaf('y', 'Yankee', { tags: ['A'] }), leaf('z', 'Zulu', { tags: ['B'] }))
  it('walks x,y,x,z and reaches z (no ping-pong between the first x and y)', async () => {
    installBridge(T)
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
    installBridge(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    const second = screen.getAllByText(/Xray/)[1]
    fireEvent.mouseDown(second); fireEvent.click(second)
    press('ArrowDown'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Zulu/)
  })
  it('the focus goes to the row that is meant, not to the first row of the entry (audit round 47)', async () => {
    installBridge(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    fireEvent.click(screen.getByText(/Yankee/))
    press('ArrowDown'); await waitFor(() => {})
    expect(document.activeElement).toBe(screen.getAllByText(/Xray/)[1].closest('[data-row]'))
  })
  it('a right click elsewhere does not move the starting point of the arrows (audit round 47)', async () => {
    installBridge(T)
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
    installBridge(T)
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
  it('exporting a folder from one group counts what THIS row does not show', async () => {
    installBridge(root(folder('F', 'Mappe', [leaf('x', 'Xray', { tags: ['A'] }), leaf('y', 'Yankee', { tags: ['B'] })])))
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    fireEvent.contextMenu(screen.getAllByText(/Mappe/)[0])
    fireEvent.click(await screen.findByText('Als PDF exportieren'))
    expect(confirm.mock.calls[0]?.[0]).toMatch(/nicht sichtbare Belege: 1/)
  })
  it('a range over groups holds every entry once and no group', async () => {
    const calls = installBridge(T, { config: () => ({ ok: true, default_dpi: 150, statuses: ['', 'erfasst'] }) })
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    const first = screen.getAllByText(/Xray/)[0]
    fireEvent.mouseDown(first); fireEvent.click(first)
    fireEvent.click(screen.getByText(/Zulu/), { shiftKey: true }) // x, y, group B, x again, z
    fireEvent.contextMenu(screen.getByText(/Zulu/))
    fireEvent.click(await screen.findByText('Erfasst'))
    await waitFor(() => expect(dispatched(calls).filter((c) => /^SetStatus/.test(c.type))).toHaveLength(1))
    expect(dispatched(calls).find((c) => /^SetStatus/.test(c.type)).node_ids).toEqual(['x', 'y', 'z'])
  })
  it('a click on the other row of the chosen entry moves the start of a range there (audit round 50)', async () => {
    installBridge(T)
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    fireEvent.click(screen.getAllByText(/Xray/)[0])
    fireEvent.click(screen.getAllByText(/Xray/)[1])
    fireEvent.click(screen.getByText(/Zulu/), { shiftKey: true })
    expect(selText(container)).not.toMatch(/Yankee/)
  })
  it('after renaming the focus stays on the row that was edited (audit round 50)', async () => {
    installBridge(T)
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
    const all = [leaf('x', 'Xray', { tags: [] }), leaf('y', 'Yankee', { tags: [] }), leaf('z', 'Zulu', { tags: [] })]
    installBridge(root(...all))
    const { container } = render(<App />)
    await screen.findByText(/Xray/)
    const { api } = window.pywebview
    window.pywebview.api = new Proxy(api, { get: (t, p) => (p === 'dispatch'
      ? () => ({ ok: true, session: 's', tree: root(...all.slice(1)), can_undo: true, can_redo: false })
      : p === 'open_file' ? () => ({ ok: true, session: 's', tree: root(...all), can_undo: false, can_redo: false }) : t[p]) })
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
    const folder = { id: 'f', name: 'Folder', is_folder: true, tags: ['A', 'B'], children: [leaf('x', 'Xray', { tags: [] })] }
    installBridge(root(folder))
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
    installBridge(T)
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

describe('folders the view shows open (audit R3N-T3)', () => {
  const viewTree = () => root(
    leaf('A', 'Telekom', { tags: ['Steuer'] }),
    folder('F', 'Mappe', [leaf('K', 'Kindblatt', { tags: ['Steuer'] })], { collapsed: true, tags: ['Steuer'] }),
  )
  it('skipId: ArrowDown never stops on a synthetic group header', async () => {
    installBridge(root(leaf('a', 'Alpha', { tags: ['G1'] }), leaf('b', 'Beta', { tags: ['G2'] })))
    const { container } = render(<App />)
    await screen.findByText(/Alpha/)
    fireEvent.click(container.querySelector('.tvb-group input'))
    fireEvent.click(screen.getByText(/Alpha/))
    press('ArrowDown'); await waitFor(() => {})
    expect(selText(container)).toMatch(/Beta/)
  })
  it('ArrowRight on a view folder selects its child and does not persist an expand', async () => {
    const calls = installBridge(viewTree())
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    search(container, 'Steuer')
    fireEvent.click(screen.getByText(/Mappe/))
    press('ArrowRight'); await waitFor(() => {})
    await settle()
    expect(dispatched(calls).filter((d) => d.type === 'SetCollapsed')).toEqual([])
    expect(selText(container)).toMatch(/Kindblatt/)
  })
  it('ArrowLeft on an expanded view folder does not persist a collapse', async () => {
    const calls = installBridge(root(
      folder('F', 'Mappe', [leaf('K', 'Kindblatt', { tags: ['Steuer'] })], { collapsed: false, tags: ['Steuer'] }),
    ))
    const { container } = render(<App />)
    await screen.findByText(/Mappe/)
    search(container, 'Steuer')
    fireEvent.click(screen.getByText(/Mappe/))
    press('ArrowLeft')
    await settle()
    expect(dispatched(calls).filter((d) => d.type === 'SetCollapsed')).toEqual([])
  })
  it('Shift-range spans a persisted-collapsed folder that the view shows expanded', async () => {
    installBridge(viewTree())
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
