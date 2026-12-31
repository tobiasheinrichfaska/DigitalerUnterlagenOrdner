import { describe, it, expect } from 'vitest'
import { resolveSelection, isAncestor, mergeableIds } from './selection'

// root
//   f (folder) → c1, c2
//   a, b (leaves)
const tree = {
  id: 'root', is_folder: true, name: 'root', children: [
    { id: 'f', is_folder: true, name: 'F', children: [
      { id: 'c1', is_folder: false, name: 'c1' },
      { id: 'c2', is_folder: false, name: 'c2' },
    ] },
    { id: 'a', is_folder: false, name: 'a' },
    { id: 'b', is_folder: false, name: 'b' },
  ],
}

const never = () => { throw new Error('ask should not be called') }

describe('resolveSelection', () => {
  it('independent leaves need no resolution', () => {
    expect(resolveSelection(tree, ['a', 'b'], never).sort()).toEqual(['a', 'b'])
  })

  it('folder alone: silent by default, warns only with warnNone', () => {
    expect(resolveSelection(tree, ['f'], never)).toEqual(['f']) // move/group/export: no prompt
    expect(resolveSelection(tree, ['f'], (k) => { expect(k).toBe('none'); return 'proceed' }, { warnNone: true })).toEqual(['f'])
    expect(resolveSelection(tree, ['f'], () => 'abort', { warnNone: true })).toBeNull()
  })

  it('folder with ALL children selected → fine, folder covers them (no ask)', () => {
    expect(resolveSelection(tree, ['f', 'c1', 'c2'], never)).toEqual(['f'])
  })

  it('folder with PARTIAL children → include all keeps the folder', () => {
    expect(resolveSelection(tree, ['f', 'c1'], (k) => { expect(k).toBe('partial'); return 'all' })).toEqual(['f'])
  })

  it('folder with PARTIAL children → exclude keeps only the selected child', () => {
    expect(resolveSelection(tree, ['f', 'c1'], () => 'exclude')).toEqual(['c1'])
  })

  it('partial → abort returns null', () => {
    expect(resolveSelection(tree, ['f', 'c1'], () => 'abort')).toBeNull()
  })

  // nested: root > A(folder) > [ B(folder) > [c1,c2], d ]
  const nested = {
    id: 'root', is_folder: true, name: 'root', children: [
      { id: 'A', is_folder: true, name: 'A', children: [
        { id: 'B', is_folder: true, name: 'B', children: [
          { id: 'c1', is_folder: false, name: 'c1' },
          { id: 'c2', is_folder: false, name: 'c2' },
        ] },
        { id: 'd', is_folder: false, name: 'd' },
      ] },
    ],
  }

  it('nested: deep descendant selected with ancestor folder → exclude keeps the leaf', () => {
    // A selected + c1 (two levels down) → exclude A → only c1 remains
    expect(resolveSelection(nested, ['A', 'c1'], () => 'exclude')).toEqual(['c1'])
    // include all → keep A (covers everything)
    expect(resolveSelection(nested, ['A', 'c1'], () => 'all')).toEqual(['A'])
  })

  it('nested: inner folder fully selected collapses to that folder, outer left alone', () => {
    // B + all of B's children → B covers them; d not selected, A not selected → [B, d]? no:
    // only B and its children are selected → result is just B
    expect(resolveSelection(nested, ['B', 'c1', 'c2'], never)).toEqual(['B'])
  })

  it('nested: two leaves under the same unselected folder need no resolution', () => {
    expect(resolveSelection(nested, ['c1', 'd'], never).sort()).toEqual(['c1', 'd'])
  })

  it('R5N-2: an unrecognised partial answer keeps both → the top-most filter still drops the descendant', () => {
    // folder + one of its two children selected, ask answers neither 'all' nor 'exclude'
    expect(resolveSelection(tree, ['f', 'c1'], () => 'keep-both')).toEqual(['f'])
  })

  it('isAncestor works', () => {
    expect(isAncestor(tree, 'f', 'c1')).toBe(true)
    expect(isAncestor(tree, 'c1', 'f')).toBe(false)
    expect(isAncestor(tree, 'a', 'b')).toBe(false)
  })
})

// Regression lock for the merge-order fix (92e7bef): merging must follow DOCUMENT
// order (the order under the shared parent), never the click order.
describe('mergeableIds', () => {
  it('click order ≠ document order → result is document order', () => {
    expect(mergeableIds(tree, ['c2', 'c1'])).toEqual(['c1', 'c2'])
    expect(mergeableIds(tree, ['b', 'a'])).toEqual(['a', 'b'])
  })

  it('document order stays document order', () => {
    expect(mergeableIds(tree, ['c1', 'c2'])).toEqual(['c1', 'c2'])
  })

  it('returns null for fewer than two selected nodes', () => {
    expect(mergeableIds(tree, [])).toBeNull()
    expect(mergeableIds(tree, ['a'])).toBeNull()
    expect(mergeableIds(null, ['a', 'b'])).toBeNull()
    expect(mergeableIds(tree, null)).toBeNull()
  })

  it('returns null for a mixed-parent selection', () => {
    expect(mergeableIds(tree, ['c1', 'a'])).toBeNull()
  })

  it('returns null when a folder or unknown node is selected', () => {
    expect(mergeableIds(tree, ['f', 'a'])).toBeNull()
    expect(mergeableIds(tree, ['a', 'missing'])).toBeNull()
  })
})

// --- R5-S1: performance + equivalence with the original (quadratic) implementation ---
function refFind(node, id) {
  if (node.id === id) return node
  for (const c of node.children || []) { const r = refFind(c, id); if (r) return r }
  return null
}
function refDesc(node) {
  const out = []
  for (const c of node.children || []) { out.push(c.id); out.push(...refDesc(c)) }
  return out
}
function refResolve(root, ids, ask, { warnNone = false } = {}) {
  const set = new Set(ids)
  const orig = new Set(ids) // FZ-1: counts from the original selection, not the mutated set
  const folders = ids.filter((id) => { const n = refFind(root, id); return n && n.is_folder })
  for (const fid of folders) {
    if (!set.has(fid)) continue
    const node = refFind(root, fid)
    const desc = refDesc(node)
    if (desc.length === 0) continue
    const sel = desc.filter((d) => orig.has(d))
    if (sel.length === 0) {
      if (warnNone && ask('none', node.name) !== 'proceed') return null
    } else if (sel.length === desc.length) {
      sel.forEach((d) => set.delete(d))
    } else {
      const choice = ask('partial', node.name)
      if (choice === 'abort') return null
      if (choice === 'all') sel.forEach((d) => set.delete(d))
      else if (choice === 'exclude') set.delete(fid)
    }
  }
  const out = [...set]
  return out.filter((id) => !out.some((o) => o !== id && refFind(root, o) && refDesc(refFind(root, o)).includes(id)))
}

function rng(seed) { let s = seed; return () => { s = (s * 1664525 + 1013904223) % 4294967296; return s / 4294967296 } }
function randomTree(rand, n) {
  const root = { id: 'root', is_folder: true, name: 'root', children: [] }
  const folders = [root]
  for (let i = 0; i < n; i++) {
    const parent = folders[Math.floor(rand() * folders.length)]
    const isFolder = rand() < 0.3
    const node = { id: `n${i}`, is_folder: isFolder, name: `n${i}`, children: [] }
    parent.children.push(node)
    if (isFolder) folders.push(node)
  }
  return root
}
function allIds(root) { const o = []; const w = (x) => { for (const c of x.children) { o.push(c.id); w(c) } }; w(root); return o }

describe('resolveSelection — R5-S1 equivalence + scale', () => {
  it('matches the reference implementation on random trees / selections / answers', () => {
    const rand = rng(42)
    for (let t = 0; t < 150; t++) {
      const root = randomTree(rand, 5 + Math.floor(rand() * 40))
      const ids = allIds(root).filter(() => rand() < 0.4)
      if (rand() < 0.1) ids.push('does-not-exist')
      for (const choice of ['all', 'exclude', 'abort']) {
        for (const warnNone of [false, true]) {
          const mk = () => { const log = []; return [log, (k, name) => { log.push(`${k}:${name}`); return k === 'none' ? (choice === 'abort' ? 'abort' : 'proceed') : choice }] }
          const [l1, a1] = mk(); const [l2, a2] = mk()
          const exp = refResolve(root, ids, a1, { warnNone })
          const got = resolveSelection(root, ids, a2, { warnNone })
          expect(got === null ? null : [...got].sort()).toEqual(exp === null ? null : [...exp].sort())
          expect(l2).toEqual(l1)
        }
      }
    }
  })

  it('1000 flat leaves, 500 selected: < 300 ms', () => {
    const root = { id: 'root', is_folder: true, name: 'root', children: Array.from({ length: 1000 }, (_, i) => ({ id: `l${i}`, is_folder: false, name: `l${i}` })) }
    const ids = root.children.slice(0, 500).map((c) => c.id)
    const t0 = performance.now()
    const out = resolveSelection(root, ids, never)
    const dt = performance.now() - t0
    expect(out.length).toBe(500)
    expect(dt).toBeLessThan(300)
  })
})

describe('resolveSelection — order independence (FZ-1)', () => {
  const nested = {
    id: 'root', is_folder: true, name: 'root', children: [
      { id: 'F', is_folder: true, name: 'F', children: [
        { id: 'G', is_folder: true, name: 'G', children: [{ id: 'L', is_folder: false, name: 'L' }] },
      ] },
    ],
  }
  for (const order of [['G', 'F', 'L'], ['L', 'G', 'F'], ['F', 'G', 'L']]) {
    it(`fully selected nested folders never prompt (${order.join(',')})`, () => {
      expect(resolveSelection(nested, order, never)).toEqual(['F'])
    })
  }
})

describe('selection — unknown ancestor / top-most clean-up (audit x3, MU-24)', () => {
  const tree = {
    id: 'root', is_folder: true, children: [
      { id: 'f', is_folder: true, children: [
        { id: 'c1', is_folder: false }, { id: 'c2', is_folder: false },
      ] },
      { id: 'a', is_folder: false },
    ],
  }
  it('isAncestor is false for an id that does not exist, and for a non-ancestor', () => {
    expect(isAncestor(tree, 'nope', 'c1')).toBe(false)
    expect(isAncestor(tree, 'a', 'c1')).toBe(false)
    expect(isAncestor(tree, 'f', 'f')).toBe(false)
  })
  it('a still-selected folder swallows its selected descendants in the final result', () => {
    // partial selection answered with something that neither drops the items nor the folder:
    // the safety net must still never return both a folder and a node inside it
    const out = resolveSelection(tree, ['f', 'c1'], () => 'keep')
    expect(out).toEqual(['f'])
    // control: unrelated ids are untouched
    expect(resolveSelection(tree, ['c1', 'a'], () => 'keep').sort()).toEqual(['a', 'c1'])
  })
})
