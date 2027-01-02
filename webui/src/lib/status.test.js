import { describe, it, expect } from 'vitest'
import { statusColor, statusDots, hasUndecided, DOT_LABEL, sweepCandidates, SWEEP_MAX_PAGES } from './status'

const leaf = (status = '', extra = {}) => ({ is_folder: false, status, ...extra })
const folder = (children) => ({ is_folder: true, status: '', children })

describe('statusColor', () => {
  it('maps the three statuses, nothing else', () => {
    expect(statusColor('vorjahreswert')).toBe('red')
    expect(statusColor('zu erfassen')).toBe('yellow')
    expect(statusColor('erfasst')).toBe('green')
    expect(statusColor('')).toBe(null)
    expect(statusColor('bogus')).toBe(null)
  })
})

describe('statusDots — leaf', () => {
  it('one dot for a status, none for no status', () => {
    expect(statusDots(leaf('erfasst'))).toEqual(['green'])
    expect(statusDots(leaf(''))).toEqual([])
  })
})

describe('statusDots — folder aggregation', () => {
  it('distinct statuses in red->yellow->green order', () => {
    const f = folder([leaf('erfasst'), leaf('vorjahreswert'), leaf('erfasst')])
    expect(statusDots(f)).toEqual(['red', 'green']) // no yellow, all have status -> no black
  })

  it('adds black when some have status and some do not', () => {
    const f = folder([leaf('erfasst'), leaf('')])
    expect(statusDots(f)).toEqual(['green', 'black'])
  })

  it('all-no-status -> no dots (no black)', () => {
    expect(statusDots(folder([leaf(''), leaf('')]))).toEqual([])
  })

  it('empty folder -> no dots', () => {
    expect(statusDots(folder([]))).toEqual([])
  })

  it('aggregates deeply (grandchildren)', () => {
    const f = folder([folder([leaf('vorjahreswert'), leaf('')]), leaf('zu erfassen')])
    expect(statusDots(f)).toEqual(['red', 'yellow', 'black'])
  })
})

describe('hasUndecided', () => {
  it('leaf reflects its own flag', () => {
    expect(hasUndecided(leaf('', { compression_undecided: true }))).toBe(true)
    expect(hasUndecided(leaf('', { compression_undecided: false }))).toBe(false)
  })

  it('folder is true if any descendant leaf is undecided', () => {
    const f = folder([leaf('', { compression_undecided: false }),
      folder([leaf('', { compression_undecided: true })])])
    expect(hasUndecided(f)).toBe(true)
  })

  it('folder is false when no descendant is undecided', () => {
    expect(hasUndecided(folder([leaf('erfasst'), leaf('erfasst')]))).toBe(false)
  })
})

describe('DOT_LABEL', () => {
  it('names every dot colour', () => {
    expect(DOT_LABEL).toEqual({ red: 'Vorjahr', yellow: 'Zu erfassen', green: 'Erfasst', black: 'Teils ohne Status' })
  })
})

describe('sweepCandidates', () => {
  const cand = (over = {}) => ({
    id: over.id || 'c', is_folder: false, status: '', has_source: true,
    is_compressed: false, no_compression: false, compression_undecided: true,
    pdf_length: 3, ...over,
  })

  it('picks cheap, undecided, compressible leaves', () => {
    const tree = folder([cand({ id: 'a' }), cand({ id: 'b', pdf_length: 1 })])
    expect(sweepCandidates(tree)).toEqual(['a', 'b'])
  })

  it('skips large leaves (> max pages), folders, and the already-decided', () => {
    const tree = folder([
      cand({ id: 'big', pdf_length: 9 }),               // too many pages
      cand({ id: 'done', compression_undecided: false }), // already decided
      cand({ id: 'applied', is_compressed: true }),       // compression applied
      cand({ id: 'blocked', no_compression: true }),      // can't compress
      cand({ id: 'nosrc', has_source: false }),           // no source bytes
      folder([cand({ id: 'deep' })]),                     // grandchild is eligible
    ])
    expect(sweepCandidates(tree)).toEqual(['deep'])
  })

  it('honours a custom page cap', () => {
    const tree = folder([cand({ id: 'p2', pdf_length: 2 }), cand({ id: 'p4', pdf_length: 4 })])
    expect(sweepCandidates(tree, 3)).toEqual(['p2'])
  })
})

// --- I-5 (QS 2026-11-04): the one-pass aggregation must match the per-row helpers --
import { aggregateStatus } from './status'

describe('aggregateStatus', () => {
  const idLeaf = (id, status, undec = false) =>
    ({ id, is_folder: false, status, compression_undecided: undec, children: [] })
  const idFolder = (id, children) => ({ id, is_folder: true, status: '', children })

  const tree = idFolder('root', [
    idLeaf('a', 'erfasst'),
    idFolder('f1', [
      idLeaf('b', 'vorjahreswert', true),
      idLeaf('c', ''),
      idFolder('f2', [idLeaf('d', 'zu erfassen')]),
    ]),
    idFolder('empty', []),
  ])

  const walkAll = (n, out = []) => { out.push(n); n.children.forEach((c) => walkAll(c, out)); return out }

  it('matches statusDots/hasUndecided for every node of the tree', () => {
    const map = aggregateStatus(tree)
    for (const n of walkAll(tree)) {
      expect(map.get(n.id).dots, n.id).toEqual(statusDots(n))
      expect(map.get(n.id).undecided, n.id).toBe(hasUndecided(n))
    }
  })

  it('handles a null tree', () => {
    expect(aggregateStatus(null).size).toBe(0)
  })
})

const L = (id, status = '', extra = {}) =>
  ({ id, is_folder: false, status, compression_undecided: false, children: [], ...extra })
const F = (id, children) => ({ id, is_folder: true, status: '', children })

describe('aggregateStatus — folders without any status (audit x3, MU-21)', () => {
  it('a folder whose leaves all have no status shows NO dots (no black marker)', () => {
    const tree = F('root', [F('f', [L('a'), L('b')])])
    const map = aggregateStatus(tree)
    expect(map.get('f').dots).toEqual([])
    expect(map.get('root').dots).toEqual([])
    expect(map.get('a').dots).toEqual([])
    expect(statusDots(tree.children[0])).toEqual([])  // the per-row helper agrees
  })

  it('an empty folder next to an unstatused leaf stays dot-free; next to a statused leaf it does not turn black', () => {
    const t1 = F('root', [F('e', []), L('a')])
    expect(aggregateStatus(t1).get('root').dots).toEqual([])
    const t2 = F('root', [F('e', []), L('a', 'erfasst')])
    expect(aggregateStatus(t2).get('root').dots).toEqual(['green'])   // no black: empty folders count as neither
  })

  it('mixed statused + unstatused leaves still add the black dot, statused-only does not', () => {
    const mixed = F('root', [F('f', [L('a', 'erfasst'), L('b')])])
    expect(aggregateStatus(mixed).get('f').dots).toEqual(['green', 'black'])
    const only = F('root', [F('f', [L('a', 'erfasst'), L('b', 'zu erfassen')])])
    expect(aggregateStatus(only).get('f').dots).toEqual(['yellow', 'green'])
  })
})

describe('sweepCandidates default page cap (audit x3, MU-22)', () => {
  const cand = (id, pages) => ({
    id, is_folder: false, status: '', has_source: true, is_compressed: false,
    no_compression: false, compression_undecided: true, pdf_length: pages,
  })
  it('SWEEP_MAX_PAGES is 5: a 5-page leaf is swept, a 6-page leaf is not', () => {
    expect(SWEEP_MAX_PAGES).toBe(5)
    const tree = { id: 'r', is_folder: true, children: [cand('p5', 5), cand('p6', 6), cand('p0', 0)] }
    expect(sweepCandidates(tree)).toEqual(['p5'])
  })
})
