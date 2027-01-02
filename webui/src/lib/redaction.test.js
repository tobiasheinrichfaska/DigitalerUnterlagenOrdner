import { describe, it, expect } from 'vitest'
import {
  clamp01, pointToFraction, fractionToPoint, rectFromPoints, isUsable, rectStyle, shiftRect, growRect,
  parsePageRange, formatPages, emptyDraft, draftReducer, canUndo, canRedo, copyToPages, summarize, toWire,
  interpretResult, hasWarning, MAX_REGIONS, MIN_SIDE,
} from './redaction'

const box = { left: 100, top: 50, width: 400, height: 800 }
const rect = (page = 0, x0 = 0.1, y0 = 0.1, x1 = 0.5, y1 = 0.2) => ({ page, x0, y0, x1, y1 })
const run = (actions, s = emptyDraft()) => actions.reduce(draftReducer, s)

describe('coordinates', () => {
  it('converts pixels to fractions of the page box, clamped', () => {
    expect(pointToFraction({ x: 300, y: 450 }, box)).toEqual({ x: 0.5, y: 0.5 })
    expect(pointToFraction({ x: 0, y: 9999 }, box)).toEqual({ x: 0, y: 1 })
  })
  it('is independent of the page size on screen (zoom): same fraction at 2x', () => {
    const big = { left: 0, top: 0, width: 800, height: 1600 }
    expect(pointToFraction({ x: 400, y: 800 }, big)).toEqual(pointToFraction({ x: 200, y: 400 }, { left: 0, top: 0, width: 400, height: 800 }))
  })
  it('accounts for the scroll offset because the box is measured live', () => {
    const scrolled = { ...box, top: -150 } // page scrolled up by 200 px
    expect(pointToFraction({ x: 100, y: 250 }, scrolled).y).toBe(0.5)
  })
  it('a degenerate box yields 0,0 instead of NaN', () => {
    expect(pointToFraction({ x: 5, y: 5 }, { left: 0, top: 0, width: 0, height: 0 })).toEqual({ x: 0, y: 0 })
    expect(pointToFraction({ x: 5, y: 5 }, null)).toEqual({ x: 0, y: 0 })
  })
  it('round-trips', () => {
    const f = { x: 0.25, y: 0.75 }
    expect(pointToFraction(fractionToPoint(f, box), box)).toEqual(f)
  })
  it('orders the corners whatever the drag direction', () => {
    expect(rectFromPoints({ x: 500, y: 850 }, { x: 100, y: 50 }, box)).toEqual({ x0: 0, y0: 0, x1: 1, y1: 1 })
  })
  it('clamp01 handles NaN and out-of-range', () => {
    expect([clamp01(-1), clamp01(2), clamp01(NaN), clamp01(0.3)]).toEqual([0, 1, 0, 0.3])
  })
  it('percent style', () => {
    expect(rectStyle({ x0: 0.1, y0: 0.2, x1: 0.6, y1: 0.3 }).width).toMatch(/^50(\.0+\d*)?%$/)
  })
})

describe('moving and growing', () => {
  const r = { x0: 0.1, y0: 0.1, x1: 0.3, y1: 0.2 }
  it('keeps the size and stays inside the page', () => {
    const m = shiftRect(r, 5, -5)
    expect(m.x1).toBeCloseTo(1); expect(m.y0).toBe(0)
    expect(m.x1 - m.x0).toBeCloseTo(0.2)
  })
  it('grow never goes below the minimum or outside', () => {
    expect(growRect(r, -1, -1).x1).toBeCloseTo(r.x0 + MIN_SIDE)
    expect(growRect(r, 5, 5)).toMatchObject({ x1: 1, y1: 1 })
  })
})

describe('page ranges', () => {
  it('parses lists and ranges to sorted unique 0-based pages', () => {
    expect(parsePageRange('3, 1-2 ; 2', 5)).toEqual({ ok: true, pages: [0, 1, 2] })
    expect(parsePageRange('2–3', 5).pages).toEqual([1, 2])
  })
  it('blanks around the hyphen are part of the range', () => {
    for (const t of ['1 - 3', '1 -3', '1- 3', '1 – 3', ' 1 -  3 ']) {
      expect(parsePageRange(t, 5)).toEqual({ ok: true, pages: [0, 1, 2] })
    }
    expect(parsePageRange('1 - 2, 4', 5).pages).toEqual([0, 1, 3])
    expect(parsePageRange('1 2', 5).pages).toEqual([0, 1])
    expect(parsePageRange('- 3', 5).ok).toBe(false)
  })
  it('reports the reason as a code', () => {
    expect(parsePageRange('', 5).error).toBe('empty')
    expect(parsePageRange('a', 5)).toMatchObject({ error: 'syntax', part: 'a' })
    expect(parsePageRange('6', 5).error).toBe('range')
    expect(parsePageRange('2-9', 5)).toMatchObject({ ok: false, error: 'range' })
    expect(parsePageRange('0', 5).error).toBe('range')
    expect(parsePageRange('3-2', 5).error).toBe('order')
  })
  it('formats runs for display', () => {
    expect(formatPages([4, 0, 1, 2, 2])).toBe('1–3, 5')
    expect(formatPages([])).toBe('')
  })
})

describe('draft reducer', () => {
  it('adds a manual bar with an id and source', () => {
    const s = run([{ type: 'add', rect: rect() }])
    expect(s.regions).toHaveLength(1)
    expect(s.regions[0]).toMatchObject({ id: 'r1', page: 0, source: 'manual' })
  })
  it('drops slivers, bad pages and unknown sources become manual', () => {
    expect(run([{ type: 'add', rect: rect(0, 0.1, 0.1, 0.1005, 0.5) }]).regions).toHaveLength(0)
    expect(run([{ type: 'add', rect: rect(-1) }]).regions).toHaveLength(0)
    expect(run([{ type: 'add', rect: rect(), source: 'x' }]).regions[0].source).toBe('manual')
  })
  it('clamps and orders corners', () => {
    const r = run([{ type: 'add', rect: { page: 0, x0: 2, y0: 0.5, x1: 0.2, y1: -1 } }]).regions[0]
    expect([r.x0, r.y0, r.x1, r.y1]).toEqual([0.2, 0, 1, 0.5])
  })
  it('undo and redo walk the history; a new action clears redo', () => {
    let s = run([{ type: 'add', rect: rect() }, { type: 'add', rect: rect(1) }])
    s = run([{ type: 'undo' }], s)
    expect(s.regions).toHaveLength(1); expect(canRedo(s)).toBe(true)
    s = run([{ type: 'redo' }], s)
    expect(s.regions).toHaveLength(2)
    s = run([{ type: 'undo' }, { type: 'add', rect: rect(2) }], s)
    expect(canRedo(s)).toBe(false)
    expect(run([{ type: 'undo' }], emptyDraft())).toEqual(emptyDraft())
  })
  it('undo and redo go more than one step, in order (audit round 81)', () => {
    const count = (s) => s.regions.length
    let s = run([0, 1, 2].map((n) => ({ type: 'add', rect: rect(n) })))
    const seen = []
    for (const type of ['undo', 'undo', 'redo', 'undo', 'undo', 'redo', 'redo', 'redo']) { s = run([{ type }], s); seen.push(count(s)) }
    expect(seen).toEqual([2, 1, 2, 1, 0, 1, 2, 3])
    expect(s.regions.map((r) => r.page)).toEqual([0, 1, 2])
  })
  it('ids are never reused after undo', () => {
    const s = run([{ type: 'add', rect: rect() }, { type: 'undo' }, { type: 'add', rect: rect() }])
    expect(s.regions[0].id).toBe('r2')
  })
  it('update moves a bar, ignores unknown ids and no-ops', () => {
    let s = run([{ type: 'add', rect: rect() }])
    const same = run([{ type: 'update', id: 'r1', rect: { x0: 0.1 } }], s)
    expect(same).toBe(s)
    expect(run([{ type: 'update', id: 'zz', rect: { x0: 0.3 } }], s)).toBe(s)
    s = run([{ type: 'update', id: 'r1', rect: { x0: 0.2, x1: 0.6 } }], s)
    expect(s.regions[0]).toMatchObject({ x0: 0.2, x1: 0.6 }); expect(canUndo(s)).toBe(true)
  })
  it('a click on a bar is no step of its own (audit round 83)', () => {
    for (let i = 1; i < 300; i += 1) { // moving by nothing rounds in the last digit
      const x0 = i / 907, y0 = i / 1301
      const s = run([{ type: 'add', rect: rect(0, x0, y0, 0.4 + i / 1109, 0.3 + i / 1013) }])
      expect(draftReducer(s, { type: 'update', id: 'r1', rect: shiftRect(s.regions[0], 0, 0) })).toBe(s)
    }
  })
  it('update refuses to shrink a bar to a sliver', () => {
    const s = run([{ type: 'add', rect: rect() }])
    expect(run([{ type: 'update', id: 'r1', rect: { x1: 0.1 } }], s)).toBe(s)
  })
  it('remove and clear are undoable', () => {
    let s = run([{ type: 'add', rect: rect() }, { type: 'add', rect: rect(1) }, { type: 'remove', id: 'r1' }])
    expect(s.regions.map((r) => r.id)).toEqual(['r2'])
    s = run([{ type: 'clear' }, { type: 'undo' }], s)
    expect(s.regions).toHaveLength(1)
    expect(run([{ type: 'remove', id: 'nope' }], s)).toBe(s)
  })
  it('a copy of a tiny search hit (small print on a large page) is not dropped', () => { // audit round 25
    const tiny = rect(0, 0.1, 0.1, 0.3, 0.1 + MIN_SIDE / 2)
    let s = run([{ type: 'addMany', rects: [tiny], source: 'pattern' }])
    s = draftReducer(s, { type: 'addMany', rects: copyToPages(s.regions[0], [0, 1, 2]), source: 'manual' })
    expect(s.regions.map((r) => r.page)).toEqual([0, 1, 2])
    const copy = s.regions[1]
    s = draftReducer(s, { type: 'update', id: copy.id, rect: shiftRect(copy, 0.1, 0.1) }) // and it can be moved
    expect(s.regions[1].x0).toBeCloseTo(copy.x0 + 0.1)
  })

  it('addMany adds all usable rects with consecutive ids', () => {
    const s = run([{ type: 'addMany', rects: [rect(0), rect(1, 0, 0, 0, 0), rect(2)] }])
    expect(s.regions.map((r) => [r.id, r.page])).toEqual([['r1', 0], ['r2', 2]])
    expect(s.nextId).toBe(3)
  })
  it('caps the number of bars like the backend', () => {
    const rects = Array.from({ length: MAX_REGIONS + 5 }, () => rect())
    const s = run([{ type: 'addMany', rects }])
    expect(s.regions).toHaveLength(MAX_REGIONS)
    expect(run([{ type: 'add', rect: rect() }], s)).toBe(s)
  })
  it('replaceSource swaps only the pattern bars (placeholder for the pattern search)', () => {
    let s = run([{ type: 'add', rect: rect() }, { type: 'addMany', rects: [rect(1), rect(2)], source: 'pattern' }])
    s = run([{ type: 'replaceSource', source: 'pattern', rects: [rect(3)] }], s)
    expect(s.regions.map((r) => [r.page, r.source])).toEqual([[0, 'manual'], [3, 'pattern']])
    s = run([{ type: 'undo' }], s)
    expect(s.regions.filter((r) => r.source === 'pattern')).toHaveLength(2)
  })
  it('keeps the label of pattern bars', () => {
    const s = run([{ type: 'addMany', rects: [{ ...rect(), label: 'IBAN' }], source: 'pattern' }])
    expect(s.regions[0].label).toBe('IBAN')
  })
  it('history is bounded', () => {
    let s = emptyDraft()
    for (let i = 0; i < 150; i++) s = draftReducer(s, { type: 'add', rect: rect(0, 0.1, 0.1 + (i % 50) / 100, 0.5, 0.2 + (i % 50) / 100) })
    expect(s.past.length).toBeLessThanOrEqual(100)
  })
  it('unknown action and reset', () => {
    const s = run([{ type: 'add', rect: rect() }])
    expect(draftReducer(s, { type: 'bogus' })).toBe(s)
    expect(draftReducer(s, { type: 'reset' })).toEqual(emptyDraft())
  })
})

describe('copy, summary, wire', () => {
  it('copies a bar to other pages but not its own', () => {
    expect(copyToPages({ page: 1, x0: 0.1, y0: 0.1, x1: 0.2, y1: 0.2 }, [0, 1, 2]).map((r) => r.page)).toEqual([0, 2])
  })
  it('summarizes counts, pages and sources', () => {
    const s = run([{ type: 'add', rect: rect(0) }, { type: 'add', rect: rect(1) }, { type: 'add', rect: rect(2) },
      { type: 'addMany', rects: [rect(4)], source: 'pattern' }])
    expect(summarize(s.regions)).toMatchObject({ count: 4, manual: 3, pattern: 1, pages: [0, 1, 2, 4], pageLabel: '1–3, 5' })
    expect(summarize([]).count).toBe(0)
  })
  it('wire format is [page,x0,y0,x1,y1]', () => {
    const s = run([{ type: 'add', rect: rect(2, 0.1, 0.2, 0.3, 0.4) }])
    expect(toWire(s.regions)).toEqual([[2, 0.1, 0.2, 0.3, 0.4]])
  })
  it('the pages are named in order, whatever the order of drawing', () => {
    const s = run([{ type: 'add', rect: rect(4) }, { type: 'add', rect: rect(0) }, { type: 'add', rect: rect(1) }])
    expect(summarize(s.regions)).toMatchObject({ pages: [0, 1, 4], pageLabel: '1–2, 5' })
  })
  it('a bar over one line of print or one word is a bar, not a click', () => {
    expect(isUsable({ x0: 0.1, y0: 0.5, x1: 0.9, y1: 0.51 })).toBe(true) // 8 pt on A4
    expect(isUsable({ x0: 0.1, y0: 0.5, x1: 0.115, y1: 0.52 })).toBe(true)
  })
  it('isUsable', () => {
    expect(isUsable({ x0: 0, y0: 0, x1: 0.5, y1: 0.5 })).toBe(true)
    expect(isUsable({ x0: 0, y0: 0, x1: 0.001, y1: 0.5 })).toBe(false)
    expect(isUsable(null)).toBe(false)
  })
})

describe('interpretResult', () => {
  it('a token answer asks for confirmation and carries the warnings', () => {
    expect(interpretResult({ ok: false, code: 'needs_confirmation', confirmation: 'tok', warnings: [{ code: 'name_tags' }] }))
      .toEqual({ kind: 'confirm', token: 'tok', warnings: [{ code: 'name_tags' }] })
  })
  it('a second needs_confirmation (expired token) is an error, not a loop', () => {
    expect(interpretResult({ ok: false, code: 'needs_confirmation', confirmation: 'x' }, { sentToken: true }).kind).toBe('error')
  })
  it('ok carries warnings, node id and mode', () => {
    expect(interpretResult({ ok: true, warnings: [{ code: 'a' }], node_id: 'n', mode: 'copy' }))
      .toEqual({ kind: 'done', warnings: [{ code: 'a' }], nodeId: 'n', mode: 'copy' })
  })
  it('errors keep the reason (self-check failures included)', () => {
    expect(interpretResult({ ok: false, error: 'Selbstprüfung fehlgeschlagen' })).toMatchObject({ kind: 'error', message: 'Selbstprüfung fehlgeschlagen' })
    expect(interpretResult({ ok: false, code: 'node_locked', error: 'x' }).code).toBe('node_locked')
    expect(interpretResult(null).kind).toBe('error')
  })
  it('hasWarning', () => {
    expect(hasWarning([{ code: 'compressed_source' }], 'compressed_source')).toBe(true)
    expect(hasWarning(undefined, 'x')).toBe(false)
  })
})
