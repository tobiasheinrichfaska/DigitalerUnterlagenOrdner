import { describe, it, expect } from 'vitest'
import {
  emptyState, hitsFromMatches, hitState, interpretSearch, rectsOfHit, redactionReducer,
} from './redactionSearch'
import { MAX_REGIONS } from './redaction'

const region = (page, y0 = 0.1) => ({ page, x0: 0.1, y0, x1: 0.5, y1: y0 + 0.05 })
const match = (n, page, extra = {}) => ({ match: n, pattern: 'iban', label: 'IBAN', text: `T${n}`, confidence: 'validated', partial: false, page, region: region(page, 0.1 * (n + 1)), ...extra })
const run = (actions, state = emptyState()) => actions.reduce(redactionReducer, state)
const answer = (matches, id = 1) => interpretSearch({ ok: true, matches, warnings: [], outside_visible: [] }, id)
const searched = (matches, state) => run([{ type: 'searchStart', run: 1 }, { type: 'searchDone', run: 1, found: answer(matches) }], state)

describe('hits', () => {
  it('groups the rectangles of one wrapped hit and makes the key unique per search', () => {
    const hits = hitsFromMatches([match(0, 0), match(0, 0, { region: region(0, 0.7) }), match(1, 2)], 3)
    expect(hits.map((h) => [h.key, h.page, h.rects.length])).toEqual([['s3-0', 0, 2], ['s3-1', 2, 1]])
    expect(rectsOfHit(hits[0]).every((r) => r.match === 's3-0' && r.label === 'IBAN')).toBe(true)
  })
  it('an answer with ok:false or without a match list is a failure with its reason', () => {
    expect(interpretSearch({ ok: false, error: 'Zeitlimit' }, 1)).toEqual({ ok: false, message: 'Zeitlimit' })
    expect(interpretSearch({ ok: true }, 1).ok).toBe(false)
    expect(interpretSearch(null, 1).ok).toBe(false)
  })
})

describe('reducer', () => {
  it('a result becomes proposal bars next to the manual ones', () => {
    const s = searched([match(0, 0)], run([{ type: 'add', rect: region(1) }]))
    expect(s.draft.regions.map((r) => r.source)).toEqual(['manual', 'pattern'])
    expect(s.search.status).toBe('done')
    expect(hitState(s.draft.regions, s.search.hits[0])).toBe('all')
  })
  it('a hit in tiny print is kept although a drag that small would be a click', () => {
    const tiny = match(0, 0, { region: { page: 0, x0: 0.1, y0: 0.1, x1: 0.2, y1: 0.102 } })
    expect(searched([tiny]).draft.regions).toHaveLength(1)
    expect(run([{ type: 'add', rect: tiny.region }]).draft.regions).toHaveLength(0)
  })
  it('unticking and ticking one hit leaves the others alone; a half removed hit is "some"', () => {
    let s = searched([match(0, 0), match(0, 0, { region: region(0, 0.7) }), match(1, 1)])
    const [wrapped, other] = s.search.hits
    s = run([{ type: 'remove', id: s.draft.regions[0].id }], s)
    expect(hitState(s.draft.regions, wrapped)).toBe('some')
    s = run([{ type: 'tickHits', hits: [wrapped] }], s)
    expect(hitState(s.draft.regions, wrapped)).toBe('all')
    s = run([{ type: 'setMatches', items: [{ match: wrapped.key, rects: [] }] }], s)
    expect(hitState(s.draft.regions, wrapped)).toBe('none')
    expect(hitState(s.draft.regions, other)).toBe('all')
  })
  it('a late answer is ignored after leaving, after a geometry change and after a newer search', () => {
    const late = { type: 'searchDone', run: 1, found: answer([match(0, 0)]) }
    for (const between of [{ type: 'reset' }, { type: 'geometry' }, { type: 'searchStart', run: 2 }]) {
      const s = run([{ type: 'searchStart', run: 1 }, between, late])
      expect(s.draft.regions).toHaveLength(0)
      expect(s.search.hits).toHaveLength(0)
      const failed = { type: 'searchFailed', run: 1, message: 'Zeitlimit' } // audit round 76
      expect(run([{ type: 'searchStart', run: 1 }, between, failed]).search.status).not.toBe('error')
    }
    expect(run([{ type: 'searchStart', run: 1 }, { type: 'geometry' }]).search.status).toBe('stale')
    expect(run([{ type: 'geometry' }]).search.status).toBe('idle')
  })
  it('a geometry change drops the hit texts of an earlier result', () => {
    const s = run([{ type: 'geometry' }], searched([match(0, 0)]))
    expect(s.search).toMatchObject({ status: 'stale', hits: [], outside: [], warnings: [] })
    expect(s.draft.regions).toHaveLength(0)
  })
  it('a failed search keeps the previous hits and their bars', () => {
    const s = run([{ type: 'searchStart', run: 2 }, { type: 'searchFailed', run: 2, message: 'nein' }], searched([match(0, 0)]))
    expect(s.search).toMatchObject({ status: 'error', error: 'nein' })
    expect(s.search.hits).toHaveLength(1)
    expect(s.draft.regions).toHaveLength(1)
  })
})

describe('searching again keeps the decisions', () => {
  const again = (s, matches, id = 2, extra = {}) => run([{ type: 'searchStart', run: id },
    { type: 'searchDone', run: id, found: { ...answer(matches, id), ...extra } }], s)
  const untick = (s, hit) => run([{ type: 'setMatches', items: [{ match: hit.key, rects: [] }] }], s)

  it('an unticked hit stays unticked, a new place is added ticked', () => {
    let s = searched([match(0, 0), match(1, 1)])
    s = untick(s, s.search.hits[0])
    s = again(s, [match(0, 0), match(1, 1), match(2, 2)])
    expect(s.search.hits.map((h) => hitState(s.draft.regions, h))).toEqual(['none', 'all', 'all'])
    expect(s.draft.regions).toHaveLength(2)
  })
  it('bars of a pattern that is not searched this time stay, also after a second search', () => {
    const phone = match(1, 1, { pattern: 'telefon', label: 'Telefonnummer' })
    let s = searched([match(0, 0), phone])
    s = untick(s, s.search.hits[0])
    s = again(again(s, [phone]), [match(0, 0)], 3)
    expect(s.search.hits.map((h) => [h.pattern, hitState(s.draft.regions, h)])).toEqual([['iban', 'none'], ['telefon', 'all']])
  })
  it('a moved or resized proposal is not put back, also not by "tick all"', () => {
    let s = searched([match(0, 0)])
    s = run([{ type: 'update', id: s.draft.regions[0].id, rect: { x0: 0.2, x1: 0.9 } }], s)
    s = again(s, [match(0, 0)])
    expect(s.draft.regions).toMatchObject([{ x0: 0.2, x1: 0.9 }])
    s = run([{ type: 'tickHits', hits: s.search.hits }], s)
    expect(s.draft.regions).toMatchObject([{ x0: 0.2, x1: 0.9 }])
  })
  it('the list stands in the order of the pages, hits that cannot be covered stay listed once (audit round 81)', () => {
    const out = (page) => ({ page, pattern: 'iban', label: 'IBAN', text: `T${page}`, confidence: 'format', rects: [] })
    const at = (n, page, y0) => match(n, page, { text: `H${n}`, region: { page, x0: 0.1, y0, x1: 0.5, y1: y0 + 0.02 } })
    let s = again(emptyState(), [at(0, 2, 0.1), at(1, 0, 0.5)], 1, { outside: [out(3)] })
    s = again(s, [at(2, 0, 0.2), at(3, 1, 0.1)], 2, { outside: [out(3), out(1)] })
    s = again(s, [], 3, { outside: [out(1)] })
    expect(s.search.hits.map((h) => h.text)).toEqual(['H2', 'H1', 'H3', 'H0'])
    expect(s.search.outside.map((o) => o.page)).toEqual([3, 1])
  })
  it('the notes of an earlier search do not disappear, their pages unite', () => {
    const note = (details) => ({ code: 'pages_without_text', text: 'x', details })
    let s = again(emptyState(), [], 1, { warnings: [note(['10'])] })
    s = again(s, [], 2, { warnings: [note(['2'])] })
    s = again(s, [], 3)
    expect(s.search.warnings).toEqual([note(['2', '10'])])
  })
  it('a full draft is reported instead of silently leaving hits unticked', () => {
    const many = Array.from({ length: MAX_REGIONS + 1 }, (_, i) => match(i, 0, { region: { page: 0, x0: 0.1, y0: i / 5000, x1: 0.5, y1: i / 5000 + 0.0001 } }))
    let s = searched(many)
    expect(s.search.limited).toBe(true)
    const left = s.search.hits.find((h) => hitState(s.draft.regions, h) === 'none')
    s = run([{ type: 'tickHits', hits: [left] }], s)
    expect(s.search.limited).toBe(true)
    s = run([{ type: 'remove', id: s.draft.regions[0].id }], s)
    expect(s.search.limited).toBe(false)
    s = run([{ type: 'tickHits', hits: [left] }], s)
    expect([hitState(s.draft.regions, left), s.search.limited]).toEqual(['all', false])
  })
})
