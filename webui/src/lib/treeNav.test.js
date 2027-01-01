import { describe, it, expect } from 'vitest'
import { visibleOrder, rangeIds, navStep, moveTarget, applyMove, locate, moveManyDrop, selectionAfterClosing, shownAncestor } from './treeNav'

// root
//  ├ A (folder)
//  │  ├ A1
//  │  └ A2
//  ├ B (folder)
//  │  └ B1
//  └ C
const tree = {
  id: 'root', is_folder: true, children: [
    { id: 'A', is_folder: true, children: [
      { id: 'A1', is_folder: false, children: [] },
      { id: 'A2', is_folder: false, children: [] },
    ] },
    { id: 'B', is_folder: true, children: [
      { id: 'B1', is_folder: false, children: [] },
    ] },
    { id: 'C', is_folder: false, children: [] },
  ],
}

const ids = (t, parentId = 'root') => {
  const p = find(t, parentId)
  return (p.children ?? []).map((c) => c.id)
}
function find(n, id) {
  if (n.id === id) return n
  for (const c of n.children ?? []) { const r = find(c, id); if (r) return r }
  return null
}

describe('a selection inside a closed folder (audit round 68)', () => {
  it('is judged in one pass, however many entries are chosen (audit round 75)', () => {
    let read = 0
    const leaves = Array.from({ length: 2000 }, (_, i) => ({ id: `n${i}`, get children() { read += 1; return [] } }))
    const root = { id: 'root', children: [{ id: 'F', collapsed: true, children: leaves }] }
    expect(selectionAfterClosing(root, leaves.map((n) => n.id), 'n5')).toEqual({ ids: ['F'], primaryId: 'F' })
    expect(read).toBeLessThan(10000)
  })

  const leaf = (id) => ({ id, name: id, is_folder: false, children: [] })
  const dir = (id, children, collapsed = false) => ({ id, name: id, is_folder: true, collapsed, children })
  const root = dir('root', [leaf('A'), dir('F', [dir('G', [leaf('X')]), leaf('Y')]), leaf('B')])

  it('lifts to the folder that is shown, or drops the hidden ones of several', () => {
    expect(selectionAfterClosing(root, ['X'], 'X', 'F')).toEqual({ ids: ['F'], primaryId: 'F' })
    expect(selectionAfterClosing(root, ['X'], 'X', 'G')).toEqual({ ids: ['G'], primaryId: 'G' })
    expect(selectionAfterClosing(root, ['X'], 'X', null)).toEqual({ ids: ['F'], primaryId: 'F' })
    expect(selectionAfterClosing(root, ['A', 'X'], 'X', 'F')).toEqual({ ids: ['A'], primaryId: 'A' })
    expect(selectionAfterClosing(root, ['A', 'F'], 'F', 'F')).toBeNull()
    expect(selectionAfterClosing(root, [], null, null)).toBeNull()
    expect(selectionAfterClosing(root, ['X'], 'A', 'F')).toEqual({ ids: ['F'], primaryId: 'F' })
  })

  it('shownAncestor names the row that hides an entry', () => {
    const closed = dir('root', [leaf('A'), dir('F', [dir('G', [leaf('X')], true)], true)])
    expect(shownAncestor(closed, 'X')).toBe('F')
    expect(shownAncestor(closed, 'A')).toBeNull()
    expect(shownAncestor(root, 'X')).toBeNull()
  })
})

describe('visibleOrder', () => {
  it('pre-order, excludes root', () => {
    expect(visibleOrder(tree).map((e) => e.id)).toEqual(['A', 'A1', 'A2', 'B', 'B1', 'C'])
  })
  it('skips children of collapsed folders (node.collapsed)', () => {
    const t = { ...tree, children: tree.children.map((c) => (c.id === 'A' ? { ...c, collapsed: true } : c)) }
    expect(visibleOrder(t).map((e) => e.id)).toEqual(['A', 'B', 'B1', 'C'])
  })
  it('reports depth and folder flag', () => {
    const a1 = visibleOrder(tree).find((e) => e.id === 'A1')
    expect(a1).toMatchObject({ parentId: 'A', index: 0, depth: 1, isFolder: false })
  })
})

describe('navStep', () => {
  const order = visibleOrder(tree)
  it('moves down/up', () => {
    expect(navStep(order, 'A', 'down')).toBe('A1')
    expect(navStep(order, 'A1', 'up')).toBe('A')
  })
  it('stops at the ends', () => {
    expect(navStep(order, 'A', 'up')).toBe(null)
    expect(navStep(order, 'C', 'down')).toBe(null)
  })
})

describe('moveTarget', () => {
  it('up/down reorder within siblings, null at ends', () => {
    expect(moveTarget(tree, 'A2', 'up')).toEqual({ new_parent_id: 'A', index: 0 })
    expect(moveTarget(tree, 'A1', 'up')).toBe(null)
    expect(moveTarget(tree, 'A1', 'down')).toEqual({ new_parent_id: 'A', index: 1 })
    expect(moveTarget(tree, 'A2', 'down')).toBe(null)
  })
  it('right nests into the previous sibling folder', () => {
    expect(moveTarget(tree, 'B', 'right')).toEqual({ new_parent_id: 'A', index: null })
    expect(moveTarget(tree, 'C', 'right')).toEqual({ new_parent_id: 'B', index: null })
  })
  it('right is null when the previous sibling is not a folder', () => {
    expect(moveTarget(tree, 'A2', 'right')).toBe(null) // prev = A1 (leaf)
  })
  it('left moves out one level, just after the parent', () => {
    expect(moveTarget(tree, 'A1', 'left')).toEqual({ new_parent_id: 'root', index: 1 })
    expect(moveTarget(tree, 'A', 'left')).toBe(null) // parent is root
  })
})

describe('applyMove (matches move_node remove-then-insert)', () => {
  it('reorders within a parent', () => {
    const t = applyMove(tree, 'A2', 'A', 0)
    expect(ids(t, 'A')).toEqual(['A2', 'A1'])
  })
  it('nests into another folder', () => {
    const t = applyMove(tree, 'C', 'B', null)
    expect(ids(t)).toEqual(['A', 'B'])
    expect(ids(t, 'B')).toEqual(['B1', 'C'])
  })
  it('moves out a level', () => {
    const t = applyMove(tree, 'A1', 'root', 1)
    expect(ids(t)).toEqual(['A', 'A1', 'B', 'C'])
    expect(ids(t, 'A')).toEqual(['A2'])
  })
  it('locate reads the resulting position', () => {
    const t = applyMove(tree, 'C', 'B', null)
    expect(locate(t, 'C')).toEqual({ parentId: 'B', index: 1 })
  })
})

describe('moveManyDrop (multi-node carry → MoveMany args, pre-removal frame)', () => {
  // flat tree: root → [a, b, c, d]
  const flat = {
    id: 'root', is_folder: true, children: ['a', 'b', 'c', 'd'].map((id) => ({ id, is_folder: false, children: [] })),
  }

  it('lands the block before the first non-carried node after the primary', () => {
    // carry {a, c}, primary c moved up to index 1 → preview [a, c, b, d]
    const preview = applyMove(flat, 'c', 'root', 1)
    // successor after c is b (index 1 in the original) → drop at index 1
    expect(moveManyDrop(flat, preview, ['a', 'c'], 'c')).toEqual({ parentId: 'root', index: 1 })
  })

  it('appends (index null) when the primary moved to the end (no successor)', () => {
    const preview = applyMove(flat, 'c', 'root', 3) // [a, b, d, c]
    expect(moveManyDrop(flat, preview, ['a', 'c'], 'c')).toEqual({ parentId: 'root', index: null })
  })

  it('skips carried nodes when picking the successor', () => {
    // carry {a, b}, primary b moved up to index 0 → preview [b, a, c, d]
    const preview = applyMove(flat, 'b', 'root', 0)
    // after b: a is carried → skip; c is the successor → original index of c is 2
    expect(moveManyDrop(flat, preview, ['a', 'b'], 'b')).toEqual({ parentId: 'root', index: 2 })
  })

  it('returns null when the primary did not actually move (no-op drop)', () => {
    expect(moveManyDrop(flat, flat, ['a', 'c'], 'c')).toBeNull()
  })
})

describe('rangeIds (shift-range over VISIBLE rows)', () => {
  it('spans depths over the visible pre-order, either direction', () => {
    expect(rangeIds(tree, 'A1', 'B1')).toEqual(['A1', 'A2', 'B', 'B1'])
    expect(rangeIds(tree, 'B1', 'A1')).toEqual(['A1', 'A2', 'B', 'B1'])
  })
  it('skips a collapsed folder’s hidden children (regression: silent hidden-row select)', () => {
    const collapsed = {
      ...tree,
      children: tree.children.map((c) => (c.id === 'A' ? { ...c, collapsed: true } : c)),
    }
    expect(rangeIds(collapsed, 'A', 'C')).toEqual(['A', 'B', 'B1', 'C']) // no A1/A2
  })
  it('returns null when an end is not visible (caller falls back to plain select)', () => {
    const collapsed = {
      ...tree,
      children: tree.children.map((c) => (c.id === 'A' ? { ...c, collapsed: true } : c)),
    }
    expect(rangeIds(collapsed, 'A1', 'C')).toBeNull() // anchor hidden by the collapse
    expect(rangeIds(tree, 'nope', 'C')).toBeNull()
  })
})

describe('visibleOrder ignoreCollapsed (R3-UI-3)', () => {
  const t = { id: 'r', is_folder: true, children: [
    { id: 'F', is_folder: true, collapsed: true, children: [{ id: 'K', is_folder: false, children: [] }] },
  ] }
  it('skips collapsed children by default, walks them with ignoreCollapsed', async () => {
    const { visibleOrder: vo } = await import('./treeNav')
    expect(vo(t).map((e) => e.id)).toEqual(['F'])
    expect(vo(t, { ignoreCollapsed: true }).map((e) => e.id)).toEqual(['F', 'K'])
  })
})

describe('navStep with duplicate rows (group-by-tag view)', () => {
  const T = { id: 'r', children: [
    { id: 'gA', is_folder: true, children: [{ id: 'x' }, { id: 'y' }] },
    { id: 'gB', is_folder: true, children: [{ id: 'x' }, { id: 'z' }] },
  ] }
  const order = visibleOrder(T)
  it('gives every row a unique key', () => {
    expect(new Set(order.map((e) => e.key)).size).toBe(order.length)
  })
  it('fromKey disambiguates the second x row', () => {
    const second = order.filter((e) => e.id === 'x')[1]
    expect(navStep(order, 'x', 'down', second.key)).toBe('z')
    expect(navStep(order, 'x', 'down')).toBe('y') // without a key: first occurrence
  })
})

describe('FZ-2/FZ-3 safety', () => {
  it('moveManyDrop refuses a drop into a carried folder', () => {
    const t = { id: 'root', is_folder: true, children: [
      { id: 'A', is_folder: true, children: [] },
      { id: 'B', is_folder: false, children: [] },
    ] }
    const preview = applyMove(t, 'B', 'A', null)
    expect(moveManyDrop(t, preview, ['A', 'B'], 'B')).toBeNull()
  })
  it('moveManyDrop refuses a drop into a carried folder\'s descendant', () => {
    const t = { id: 'root', is_folder: true, children: [
      { id: 'A', is_folder: true, children: [{ id: 'S', is_folder: true, children: [] }] },
      { id: 'B', is_folder: false, children: [] },
    ] }
    const preview = applyMove(t, 'B', 'S', null)
    expect(moveManyDrop(t, preview, ['A', 'B'], 'B')).toBeNull()
  })
  it('applyMove into its own subtree is a no-op', () => {
    const t = { id: 'root', is_folder: true, children: [
      { id: 'A', is_folder: true, children: [{ id: 'S', is_folder: true, children: [] }] },
    ] }
    expect(applyMove(t, 'A', 'S', null)).toBe(t)
    expect(applyMove(t, 'A', 'A', null)).toBe(t)
  })
})

describe('navStep — focus lost (audit x3, MU-27)', () => {
  const order = [{ id: 'A' }, { id: 'B' }, { id: 'C' }]
  it('an unknown / stale current id lands on the FIRST visible row; an empty tree yields null', () => {
    expect(navStep(order, 'ghost', 'down')).toBe('A')
    expect(navStep(order, 'ghost', 'up')).toBe('A')
    expect(navStep(order, null, 'down')).toBe('A')
    expect(navStep([], 'ghost', 'down')).toBe(null)
  })
  it('steps up and down by exactly one row', () => {
    expect(navStep(order, 'B', 'down')).toBe('C')
    expect(navStep(order, 'B', 'up')).toBe('A')
  })
})
