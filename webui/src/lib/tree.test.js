import { describe, it, expect } from 'vitest'
import { indexTree, findNode, findParent, depthOf, isAncestorOf, afterLevels, newFolderTarget, buildIndex, successor } from './tree'

// root → [a, f → [b, g → [c]]]
const root = {
  id: 'root', is_folder: true, children: [
    { id: 'a' },
    { id: 'f', is_folder: true, children: [
      { id: 'b' },
      { id: 'g', is_folder: true, name: 'g', children: [{ id: 'c' }] },
    ] },
  ],
}

describe('lib/tree', () => {
  it('findNode', () => {
    expect(findNode(root, 'c').id).toBe('c')
    expect(findNode(root, 'nope')).toBeNull()
  })
  it('findParent', () => {
    expect(findParent(root, 'c').id).toBe('g')
    expect(findParent(root, 'a').id).toBe('root')
    expect(findParent(root, 'root')).toBeNull()
  })
  it('depthOf (root children = 0)', () => {
    expect(depthOf(root, 'a')).toBe(0)
    expect(depthOf(root, 'b')).toBe(1)
    expect(depthOf(root, 'c')).toBe(2)
  })
  it('isAncestorOf', () => {
    expect(isAncestorOf(root, 'f', 'c')).toBe(true)
    expect(isAncestorOf(root, 'a', 'c')).toBe(false)
  })
  it('afterLevels pops out from a last child', () => {
    // c is the last child of g (last child of f) → can drop after c at c/g/f levels
    const lvls = afterLevels(root, 'c').map((l) => l.parentId)
    expect(lvls).toEqual(['g', 'f', 'root'])
    // a is not a last child within a deep chain → just its own level
    expect(afterLevels(root, 'a').map((l) => l.parentId)).toEqual(['root'])
  })
})

describe('newFolderTarget (v3.10.0 #8)', () => {
  it('targets the ROOT with no/invalid selection', () => {
    expect(newFolderTarget(root, null)).toEqual({ parentId: 'root', index: null })
    expect(newFolderTarget(root, 'ghost')).toEqual({ parentId: 'root', index: null })
  })
  it('targets INSIDE a selected folder', () => {
    expect(newFolderTarget(root, 'f')).toEqual({ parentId: 'f', index: null })
    expect(newFolderTarget(root, 'g')).toEqual({ parentId: 'g', index: null })
  })
  it('targets a SIBLING right after a selected leaf', () => {
    expect(newFolderTarget(root, 'a')).toEqual({ parentId: 'root', index: 1 })
    expect(newFolderTarget(root, 'b')).toEqual({ parentId: 'f', index: 1 })
    expect(newFolderTarget(root, 'c')).toEqual({ parentId: 'g', index: 1 })
  })
  it('is null-safe without a tree', () => {
    expect(newFolderTarget(null, 'a')).toEqual({ parentId: null, index: null })
  })
})

describe('indexTree (R5-S4)', () => {
  it('agrees with findNode/findParent for every id and handles unknown ids / null', () => {
    const { nodes, parents } = indexTree(root)
    const ids = []
    const walk = (n) => { ids.push(n.id); (n.children ?? []).forEach(walk) }
    walk(root)
    for (const id of ids) {
      expect(nodes.get(id)).toBe(findNode(root, id))
      expect(parents.get(id) ?? null).toBe(findParent(root, id))
    }
    expect(nodes.get('nope')).toBeUndefined()
    expect(indexTree(null).nodes.size).toBe(0)
  })
  it('indexes 5000 nodes and resolves 2000 ids quickly (< 300 ms)', () => {
    const big = { id: 'r', is_folder: true, children: Array.from({ length: 5000 }, (_, i) => ({ id: `l${i}`, children: [] })) }
    const t0 = performance.now()
    const { nodes } = indexTree(big)
    let n = 0
    for (let i = 0; i < 2000; i++) if (nodes.get(`l${i}`)) n++
    expect(n).toBe(2000)
    expect(performance.now() - t0).toBeLessThan(300)
  })
})

describe('afterLevels — full level records (audit x3, MU-25)', () => {
  // root → [a, f → [b, g(name) → [c]]]
  const root = {
    id: 'root', is_folder: true, children: [
      { id: 'a' },
      { id: 'f', is_folder: true, name: 'F', children: [
        { id: 'b' },
        { id: 'g', is_folder: true, name: 'G', children: [{ id: 'c' }] },
      ] },
    ],
  }
  it('every level carries parentId, post-row index, depth and the parent name (null at root)', () => {
    expect(afterLevels(root, 'c')).toEqual([
      { parentId: 'g', index: 1, depth: 2, parentName: 'G' },
      { parentId: 'f', index: 2, depth: 1, parentName: 'F' },
      { parentId: 'root', index: 2, depth: 0, parentName: null },
    ])
    expect(afterLevels(root, 'a')).toEqual([{ parentId: 'root', index: 1, depth: 0, parentName: null }])
  })
  it('a row that is NOT the last child of a nested folder offers only its own level', () => {
    expect(afterLevels(root, 'b')).toEqual([{ parentId: 'f', index: 1, depth: 1, parentName: 'F' }])
  })
  it('an unknown id yields no levels', () => {
    expect(afterLevels(root, 'ghost')).toEqual([])
  })
})

// audit round 72
describe('successor: what is chosen when a change removed the chosen entry', () => {
  const n = (id, ...children) => ({ id, name: id, is_folder: children.length > 0, children })
  const old = n('root', n('a'), n('F', n('b'), n('c'), n('d')), n('e'))
  const next = (tree, id) => successor(old, id, buildIndex(tree))?.id ?? null
  it('takes what came in its place', () => {
    expect(next(n('root', n('a'), n('F', n('new'), n('d')), n('e')), 'c')).toBe('new')
    expect(next(n('root', n('p1'), n('p2'), n('F', n('b'), n('c'), n('d')), n('e')), 'a')).toBe('p1')
  })
  it('takes the neighbour below, else above, else the folder', () => {
    expect(next(n('root', n('a'), n('F', n('b'), n('d')), n('e')), 'c')).toBe('d')
    expect(next(n('root', n('a'), n('F', n('b')), n('e')), 'c')).toBe('b')
    expect(next(n('root', n('a'), { ...n('F'), is_folder: true }, n('e')), 'c')).toBe('F')
    expect(next(n('root', n('a'), n('e')), 'c')).toBe('e')
  })
  it('of several above it takes the nearest', () => {
    expect(next(n('root', n('a'), n('F', n('b'), n('c')), n('e')), 'd')).toBe('c')
  })
  it('leaves an entry that is still there alone and survives an empty document', () => {
    expect(next(old, 'c')).toBeNull()
    expect(next(n('root'), 'c')).toBeNull()
    expect(successor(null, 'c', buildIndex(old))).toBeNull()
  })
})
