// Drops that must do nothing, and files dropped beside the rows. Real drag and drop: e2e/dragdrop.spec.js.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import App from './App'
import { dispatched, folder, installBridge, leaf, root, settle } from './test-bridge'

beforeEach(() => { localStorage.clear() })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks(); localStorage.clear() })

const DT = () => ({ types: [], setData() {}, effectAllowed: '' })

describe('a row dropped onto itself (audit R3-UI-1)', () => {
  const T = root(folder('F', 'Aussen', [leaf('L', 'Blatt')]), leaf('Z', 'Zuletzt'))
  it('single: dropping a row on itself dispatches nothing', async () => {
    const calls = installBridge(T)
    render(<App />)
    await screen.findByText(/Blatt/)
    const l = screen.getByText(/Blatt/).closest('.row')
    const dt = DT()
    fireEvent.dragStart(l, { dataTransfer: dt })
    fireEvent.dragOver(l, { dataTransfer: dt })
    fireEvent.drop(l, { dataTransfer: dt })
    await settle()
    expect(dispatched(calls)).toEqual([])
  })
  it('multi-select: dropping the primary on itself dispatches nothing', async () => {
    const calls = installBridge(T)
    render(<App />)
    await screen.findByText(/Blatt/)
    fireEvent.click(screen.getByText(/Blatt/))
    fireEvent.click(screen.getByText(/Zuletzt/), { ctrlKey: true })
    const z = screen.getByText(/Zuletzt/).closest('.row')
    const dt = DT()
    fireEvent.dragStart(z, { dataTransfer: dt })
    fireEvent.dragOver(z, { dataTransfer: dt })
    fireEvent.drop(z, { dataTransfer: dt })
    await settle()
    expect(dispatched(calls)).toEqual([])
  })
})

describe('what a drag takes along (audit round 81)', () => {
  const T = root(leaf('A', 'Alpha'), leaf('B', 'Beta'), leaf('C', 'Gamma'), folder('F', 'Ordner'))
  const row = (name) => screen.getByText(name).closest('.row')
  async function dragFrom(name, target) {
    const calls = installBridge(T)
    const { container } = render(<App />)
    await screen.findByText('Alpha')
    fireEvent.click(row('Alpha'))
    fireEvent.click(row('Beta'), { ctrlKey: true })
    row('Ordner').getBoundingClientRect = () => ({ top: 0, height: 100, left: 0 })
    const to = target ? row(target) : container.querySelector('ul.tree')
    const dt = DT()
    fireEvent.dragStart(row(name), { dataTransfer: dt })
    fireEvent.dragOver(to, { dataTransfer: dt, clientY: 50 })
    fireEvent.drop(to, { dataTransfer: dt, clientY: 50 })
    await settle()
    return dispatched(calls)
  }
  it('a row that is not chosen moves alone', async () => {
    expect(await dragFrom('Gamma', 'Ordner')).toEqual([expect.objectContaining({ type: 'Move', node_id: 'C', new_parent_id: 'F' })])
  })
  for (const [target, parent] of [['Ordner', 'F'], [null, 'root']]) {
    it(`a chosen row takes the others along (${target || 'empty area'})`, async () => {
      expect(await dragFrom('Alpha', target)).toEqual([expect.objectContaining({ type: 'MoveMany', node_ids: ['A', 'B'], new_parent_id: parent })])
    })
  }
})

describe('a row over itself (audit R3N-T3)', () => {
  it('a row dragged over itself is not accepted by the list-level handler', async () => {
    installBridge(root(leaf('L', 'Blatt'), leaf('Z', 'Zuletzt')))
    render(<App />)
    await screen.findByText(/Blatt/)
    const l = screen.getByText(/Blatt/).closest('.row')
    const dt = DT()
    fireEvent.dragStart(l, { dataTransfer: dt })
    // fireEvent returns false when someone called preventDefault (= "drop allowed")
    expect(fireEvent.dragOver(l, { dataTransfer: dt })).toBe(true)
  })
})

describe('a folder dropped onto its own descendant (audit R3-UI-5)', () => {
  it('dispatches nothing and shows no drop-into marker', async () => {
    const calls = installBridge(root(folder('F', 'Aussen', [folder('G', 'Innen', [])])))
    render(<App />)
    await screen.findByText(/Innen/)
    const dt = DT()
    const outer = screen.getByText(/Aussen/).closest('.row')
    const inner = screen.getByText(/Innen/).closest('.row')
    inner.getBoundingClientRect = () => ({ top: 0, height: 100, left: 0 })
    fireEvent.dragStart(outer, { dataTransfer: dt })
    fireEvent.dragOver(inner, { dataTransfer: dt, clientY: 50 })
    expect(inner.className).not.toMatch(/drop-into/)
    fireEvent.drop(inner, { dataTransfer: dt, clientY: 50 })
    await settle()
    expect(dispatched(calls)).toEqual([])
  })
})

describe('the frame for files dragged over the window', () => {
  it('goes away when the pointer leaves the window, not between two parts of it', async () => {
    installBridge(root(leaf('A', 'Telekom')))
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    const at = container.querySelector('header')
    const shown = () => !!container.querySelector('.drop-overlay')
    fireEvent.dragOver(at, { dataTransfer: { types: ['Files'] } })
    expect(shown()).toBe(true)
    fireEvent(at, new MouseEvent('dragleave', { bubbles: true, relatedTarget: document.body }))
    expect(shown()).toBe(true)
    fireEvent(at, new MouseEvent('dragleave', { bubbles: true }))
    expect(shown()).toBe(false)
  })
})

describe('a file dropped on the empty tree area (audit R3-UI-2)', () => {
  it('imports exactly once, into the root', async () => {
    const calls = installBridge(root(leaf('A', 'Telekom')))
    const { container } = render(<App />)
    await screen.findByText(/Telekom/)
    const file = new File(['%PDF-1.4'], 'x.pdf', { type: 'application/pdf' })
    fireEvent.drop(container.querySelector('ul.tree'), { dataTransfer: { types: ['Files'], files: [file] } })
    await settle()
    const imp = calls.filter((c) => c.method === 'import_bytes')
    expect(imp.length).toBe(1)
    expect(imp[0].args[3]).toBe('root')
  })
})
