import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { Tree } from './Tree'

const baseTree = {
  id: 'root', is_folder: true, children: [
    { id: 'F', name: 'Ordner', is_folder: true, collapsed: false, children: [
      { id: 'L1', name: 'doc1', is_folder: false, pdf_length: 2, children: [] },
    ] },
    { id: 'L2', name: 'doc2', is_folder: false, pdf_length: 1, children: [] },
  ],
}

function renderTree(props = {}) {
  const spies = {
    onSelect: vi.fn(), onContext: vi.fn(), onToggleCollapse: vi.fn(),
    onMove: vi.fn(), onMoveMany: vi.fn(), onDropFiles: vi.fn(), onRename: vi.fn(),
  }
  const tree = (more) => (
    <Tree node={baseTree} selectedIds={[]} primaryId={null} grabbedId={null} forceExpand={false}
      levelsFor={() => []} pending={[]} {...spies} {...props} {...more} />
  )
  const result = render(tree())
  return { ...result, ...spies, update: (more) => result.rerender(tree(more)) }
}

const collapsedTree = {
  ...baseTree,
  children: baseTree.children.map((c) => (c.id === 'F' ? { ...c, collapsed: true } : c)),
}

describe('Tree', () => {
  it('renders folder and leaf names', () => {
    renderTree()
    expect(screen.getByText(/Ordner/)).toBeInTheDocument()
    expect(screen.getByText(/doc1/)).toBeInTheDocument()
    expect(screen.getByText(/doc2/)).toBeInTheDocument()
  })

  it('row names resolve their own text direction (dir=auto) so mixed-script names stay readable', () => {
    renderTree()
    expect(screen.getByText(/doc2/)).toHaveAttribute('dir', 'auto')
  })

  it('click selects with modifier flags', () => {
    const { onSelect } = renderTree()
    fireEvent.click(screen.getByText(/doc2/))
    expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: 'L2' }), expect.objectContaining({ ctrl: false, shift: false }))
    fireEvent.click(screen.getByText(/doc1/), { ctrlKey: true })
    expect(onSelect).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'L1' }), expect.objectContaining({ ctrl: true, shift: false }))
    fireEvent.click(screen.getByText(/doc2/), { shiftKey: true })
    expect(onSelect).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'L2' }), expect.objectContaining({ ctrl: false, shift: true }))
  })

  it('chevron toggles collapse without selecting', () => {
    const { onToggleCollapse, onSelect } = renderTree()
    fireEvent.click(screen.getByTitle('Zuklappen')) // folder is expanded → chevron says "Zuklappen"
    expect(onToggleCollapse).toHaveBeenCalledWith('F')
    expect(onSelect).not.toHaveBeenCalled()
  })

  it('hides children of a collapsed folder; chevron flips', () => {
    renderTree({ node: collapsedTree })
    expect(screen.queryByText(/doc1/)).toBeNull()
    expect(screen.getByText(/doc2/)).toBeInTheDocument()
    expect(screen.getByTitle('Aufklappen')).toBeInTheDocument()
  })

  it('forceExpand shows children even when the folder is collapsed', () => {
    renderTree({ node: collapsedTree, forceExpand: true })
    expect(screen.getByText(/doc1/)).toBeInTheDocument()
  })

  it('marks the grabbed node with a .grabbed row', () => {
    const { container } = renderTree({ grabbedId: 'L2' })
    const grabbed = container.querySelector('.row.grabbed')
    expect(grabbed).toBeTruthy()
    expect(grabbed.textContent).toMatch(/doc2/)
  })

  it('marks the primary/selected rows', () => {
    const { container } = renderTree({ selectedIds: ['L1', 'L2'], primaryId: 'L2' })
    expect(container.querySelectorAll('.row.selected').length).toBe(2)
    expect(container.querySelector('.row.primary').textContent).toMatch(/doc2/)
  })

  it('clicking an already-marked node again starts inline rename → Enter dispatches onRename', async () => {
    const { onRename } = renderTree({ primaryId: 'L2' }) // doc2 is already the primary
    fireEvent.click(screen.getByText(/doc2/))            // click marked again → schedules rename
    const input = await screen.findByDisplayValue('doc2', {}, { timeout: 1000 })
    fireEvent.change(input, { target: { value: 'neuerName' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(onRename).toHaveBeenCalledWith('L2', 'neuerName')
  })

  it.each([
    ['a key', (row) => fireEvent.keyDown(row, { key: 'Insert' })],
    ['a right click', (row) => fireEvent.contextMenu(row)],
    ['a click elsewhere', () => fireEvent.mouseDown(document.body)],
  ])('%s right after the second click cancels the scheduled rename', async (_what, act) => {
    renderTree({ primaryId: 'L2' })
    fireEvent.click(screen.getByText(/doc2/))
    act(screen.getByText(/doc2/))
    await new Promise((done) => setTimeout(done, 450))
    expect(document.querySelector('.rename-input')).toBeNull()
  })

  it('a double click and an entry left with the arrow keys do not start a rename (audit round 80)', async () => {
    const late = () => new Promise((done) => setTimeout(done, 450))
    const { update } = renderTree({ primaryId: 'L2' })
    fireEvent.click(screen.getByText(/doc2/))
    fireEvent.click(screen.getByText(/doc2/))
    fireEvent.doubleClick(screen.getByText(/doc2/))
    await late()
    expect(document.querySelector('.rename-input')).toBeNull()
    fireEvent.click(screen.getByText(/doc2/))
    update({ primaryId: 'L1' })
    await late()
    expect(document.querySelector('.rename-input')).toBeNull()
  })

  it('Escape in the rename input cancels (no onRename)', async () => {
    const { onRename } = renderTree({ primaryId: 'L2' })
    fireEvent.click(screen.getByText(/doc2/))
    const input = await screen.findByDisplayValue('doc2', {}, { timeout: 1000 })
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(onRename).not.toHaveBeenCalled()
  })

  it('a row cannot be dragged while its name is edited: the mouse marks text there (audit round 85)', () => {
    renderTree({ selectedIds: ['L2'], primaryId: 'L2' })
    const row = () => document.querySelector('[data-node="L2"]')
    expect(row().draggable).toBe(true)
    fireEvent.keyDown(row(), { key: 'F2' })
    expect(row().querySelector('.rename-input')).not.toBeNull()
    expect(row().draggable).toBe(false)
  })

  it('rows are draggable and right-click opens the context menu', () => {
    const { onContext, container } = renderTree()
    expect(container.querySelector('.row[draggable="true"]')).toBeTruthy()
    fireEvent.contextMenu(screen.getByText(/doc2/))
    expect(onContext).toHaveBeenCalledWith(expect.any(Number), expect.any(Number), expect.objectContaining({ id: 'L2' }))
  })

  it('exposes tree/treeitem roles and aria-selected for accessibility', () => {
    const { container } = renderTree({ selectedIds: ['L2'] })
    expect(container.querySelector('ul.tree')).toHaveAttribute('role', 'tree')
    const rows = container.querySelectorAll('.row[role="treeitem"]')
    expect(rows.length).toBe(3) // F, L1, L2
    const selected = [...rows].filter((r) => r.getAttribute('aria-selected') === 'true')
    expect(selected.length).toBe(1)
    expect(selected[0].textContent).toContain('doc2')
    // R6-A6: roving tab stop — without a primary the first row is the single tab stop
    expect([...rows].map((r) => r.getAttribute('tabindex'))).toEqual(['0', '-1', '-1'])
  })

  it('folder rows carry aria-expanded matching their collapse state; leaves omit it', () => {
    const { container } = renderTree()
    const folder = [...container.querySelectorAll('.row[role="treeitem"]')].find((r) => r.textContent.includes('Ordner'))
    expect(folder).toHaveAttribute('aria-expanded', 'true')
    const leaf = [...container.querySelectorAll('.row[role="treeitem"]')].find((r) => r.textContent.includes('doc2'))
    expect(leaf).not.toHaveAttribute('aria-expanded')
  })

  it('a collapsed folder reports aria-expanded=false, unless forceExpand shows it open', () => {
    const a = renderTree({ node: collapsedTree })
    const folderA = [...a.container.querySelectorAll('.row[role="treeitem"]')].find((r) => r.textContent.includes('Ordner'))
    expect(folderA).toHaveAttribute('aria-expanded', 'false')
    a.unmount()
    const b = renderTree({ node: collapsedTree, forceExpand: true })
    const folderB = [...b.container.querySelectorAll('.row[role="treeitem"]')].find((r) => r.textContent.includes('Ordner'))
    expect(folderB).toHaveAttribute('aria-expanded', 'true') // children are actually visible
  })

  // --- keyboard context-menu bug fix: the primary row must take DOM focus so the OS
  //     context-menu key (Menu / Shift+F10) targets it (mouse click did this implicitly).
  it('moves DOM focus to the primary row', () => {
    const { container } = renderTree({ selectedIds: ['L2'], primaryId: 'L2' })
    const primary = container.querySelector('.row.primary')
    expect(primary).toBeTruthy()
    expect(document.activeElement).toBe(primary)
  })

  it('does not steal focus from an active input (rename / search box)', () => {
    const input = document.createElement('input')
    document.body.appendChild(input)
    input.focus()
    renderTree({ selectedIds: ['L2'], primaryId: 'L2' })
    expect(document.activeElement).toBe(input)
    input.remove()
  })

  // regression: the confirmation dialog of the redaction is role="alertdialog"; the focus effect only
  // knew "dialog"/"menu", so it ran after the dialog took focus and pulled it back onto the row.
  it.each(['dialog', 'alertdialog', 'menu'])('does not steal focus from an open %s', (role) => {
    const box = document.createElement('div')
    box.setAttribute('role', role)
    const btn = document.createElement('button')
    box.appendChild(btn)
    document.body.appendChild(box)
    btn.focus()
    renderTree({ selectedIds: ['L2'], primaryId: 'L2' })
    expect(document.activeElement).toBe(btn)
    box.remove()
  })

  it('context-menu key with no pointer coords still opens the menu for the row', () => {
    const { onContext, container } = renderTree({ primaryId: 'L2' })
    const primary = container.querySelector('.row.primary')
    fireEvent.contextMenu(primary, { clientX: 0, clientY: 0 })
    expect(onContext).toHaveBeenCalledWith(
      expect.any(Number), expect.any(Number), expect.objectContaining({ id: 'L2' }),
    )
    primary.getBoundingClientRect = () => ({ left: 30, bottom: 90 })
    fireEvent.contextMenu(primary, { clientX: 0, clientY: 0 })
    expect(onContext.mock.lastCall.slice(0, 2)).toEqual([54, 90]) // at the row, not in the corner of the window
  })
  it('X-1: dropping a dragged row onto itself is a no-op (does not bubble to the root drop)', () => {
    const { onMove, onMoveMany } = renderTree()
    const row = screen.getByText(/doc1/).closest('.row')
    const dataTransfer = { effectAllowed: '', dropEffect: '', files: [], types: [] }
    fireEvent.dragStart(row, { dataTransfer })
    fireEvent.dragOver(row, { dataTransfer })
    fireEvent.drop(row, { dataTransfer })
    expect(onMove).not.toHaveBeenCalled()
    expect(onMoveMany).not.toHaveBeenCalled()
  })

  // audit round 79
  const DT = { effectAllowed: '', dropEffect: '', files: [], types: [] }
  const below = (row, x) => { // jsdom has no layout and no clientX in a DragEvent
    row.getBoundingClientRect = () => ({ top: 0, height: 100, left: 0 })
    fireEvent(row, Object.assign(new MouseEvent('dragover', { bubbles: true, cancelable: true, clientX: x, clientY: 90 }), { dataTransfer: DT }))
  }

  it('left of the list the line below the last entry of a folder stays at its level', () => {
    const { container, onMove } = renderTree({ levelsFor: () => [{ parentId: 'F', index: 1, depth: 1, where: 'Ordner' }] })
    fireEvent.dragStart(screen.getByText(/doc2/).closest('.row'), { dataTransfer: DT })
    const row = screen.getByText(/doc1/).closest('.row')
    const indent = (x) => { below(row, x); return container.querySelector('.drop-ghost').style.cssText }
    const inside = indent(500)
    expect(inside).not.toBe('')
    expect(indent(-500)).toBe(inside)
    fireEvent.drop(row, { dataTransfer: DT })
    expect(onMove).toHaveBeenCalledWith('L2', 'F', 1)
  })

  it('a folder that is carried along is no place to drop into (audit round 83)', () => {
    const { onMove, onMoveMany } = renderTree({ selectedIds: ['F', 'L2'], primaryId: 'L2' })
    fireEvent.dragStart(screen.getByText(/doc2/).closest('.row'), { dataTransfer: DT })
    const row = screen.getByText(/Ordner/).closest('.row')
    row.getBoundingClientRect = () => ({ top: 0, height: 100, left: 0 })
    const over = (y) => fireEvent(row, Object.assign(
      new MouseEvent('dragover', { bubbles: true, cancelable: true, clientX: 20, clientY: y }), { dataTransfer: DT }))
    over(55)
    expect(row.className).not.toContain('drop-into')
    over(45)
    expect(row.className).toContain('drop-before') // beside it is fine
    fireEvent.drop(row, { dataTransfer: DT })
    expect(onMove).not.toHaveBeenCalled()
    expect(onMoveMany.mock.calls).toEqual([[['F', 'L2'], 'root', 0]])
  })

  it('a drag that ended nowhere moves nothing later', () => {
    const { container, onMove } = renderTree({ levelsFor: () => [{ parentId: 'F', index: 1, depth: 1, where: 'Ordner' }] })
    const dragged = screen.getByText(/doc2/).closest('.row')
    fireEvent.dragStart(dragged, { dataTransfer: DT })
    const row = screen.getByText(/doc1/).closest('.row')
    below(row, 20)
    expect(container.querySelector('.drop-ghost')).not.toBeNull()
    fireEvent.dragLeave(row, { dataTransfer: DT })
    fireEvent.dragEnd(dragged, { dataTransfer: DT })
    expect(container.querySelector('.drop-ghost')).toBeNull()
    below(row, 20) // something else is dragged over the list
    expect(container.querySelector('.drop-ghost')).toBeNull()
    fireEvent.drop(row, { dataTransfer: DT })
    expect(onMove).not.toHaveBeenCalled()
  })

  it('X-1: dropping a folder onto itself is a no-op as well', () => {
    const { onMove } = renderTree()
    const row = screen.getByText(/Ordner/).closest('.row')
    const dataTransfer = { effectAllowed: '', dropEffect: '', files: [], types: [] }
    fireEvent.dragStart(row, { dataTransfer })
    fireEvent.dragOver(row, { dataTransfer })
    fireEvent.drop(row, { dataTransfer })
    expect(onMove).not.toHaveBeenCalled()
  })

  it('R10-2: exactly one Tab stop even when the primary node is hidden in a collapsed folder', () => {
    renderTree({ node: collapsedTree, selectedIds: ['L1'], primaryId: 'L1' })
    const stops = screen.getAllByRole('treeitem').filter((el) => el.tabIndex === 0)
    expect(stops).toHaveLength(1)
    expect(stops[0].textContent).toMatch(/Ordner/) // nearest visible ancestor
  })

  it('R10-2: a visible primary stays the single Tab stop', () => {
    renderTree({ selectedIds: ['L1'], primaryId: 'L1' })
    const stops = screen.getAllByRole('treeitem').filter((el) => el.tabIndex === 0)
    expect(stops).toHaveLength(1)
    expect(stops[0].textContent).toMatch(/doc1/)
  })
})
