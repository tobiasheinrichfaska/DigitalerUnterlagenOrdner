import { describe, it, expect } from 'vitest'
import {
  emptyState, hitsFromMatches, hitState, interpretSearch, rectsOfHit, redactionReducer,
} from './redactionSearch'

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
    s = run([{ type: 'setMatch', match: wrapped.key, rects: rectsOfHit(wrapped) }], s)
    expect(hitState(s.draft.regions, wrapped)).toBe('all')
    s = run([{ type: 'setMatch', match: wrapped.key, rects: [] }], s)
    expect(hitState(s.draft.regions, wrapped)).toBe('none')
    expect(hitState(s.draft.regions, other)).toBe('all')
  })
  it('a late answer is ignored after leaving, after a geometry change and after a newer search', () => {
    const late = { type: 'searchDone', run: 1, found: answer([match(0, 0)]) }
    for (const between of [{ type: 'reset' }, { type: 'geometry' }, { type: 'searchStart', run: 2 }]) {
      const s = run([{ type: 'searchStart', run: 1 }, between, late])
      expect(s.draft.regions).toHaveLength(0)
      expect(s.search.hits).toHaveLength(0)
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
