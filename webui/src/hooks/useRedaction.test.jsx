// The bar limit of the redaction draft (audit round 24): beyond it nothing may be promised or lost silently.
import { describe, it, expect, afterEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { useRedaction } from './useRedaction'
import { MAX_REGIONS } from '../lib/redaction'

const NODE = { id: 'A', name: 'alpha', is_folder: false }
afterEach(() => { delete window.pywebview })

function withBars(count) {
  window.pywebview = { api: new Proxy({}, { get: (_t, k) => (typeof k !== 'string' || k === 'then' ? undefined : async () => ({ ok: true, patterns: [] })) }) }
  const { result } = renderHook(() => useRedaction({ session: 's', selected: NODE, run: (p) => p, afterChange: () => {} }))
  act(() => result.current.enter(NODE))
  act(() => { for (let i = 1; i < count; i++) result.current.add(0, { x0: 0.1, y0: 0.1, x1: 0.3, y1: 0.2 }) })
  act(() => result.current.addDefaultBar(0)) // this one is selected
  expect(result.current.summary.count).toBe(count)
  return result
}

describe('bar limit', () => {
  it('copying onto more pages than fit places no bar and says so', () => {
    const result = withBars(MAX_REGIONS - 1)
    let answer
    act(() => { answer = result.current.copyToRange('2-3', 3) })
    expect(answer).toEqual({ ok: false, error: 'limit' })
    expect(result.current.summary.count).toBe(MAX_REGIONS - 1)
    act(() => { answer = result.current.copyToRange('2', 3) })
    expect(answer).toEqual({ ok: true, count: 1 })
  })

  it('a bar drawn or added at the limit is refused with a hint', () => {
    const result = withBars(MAX_REGIONS)
    act(() => result.current.add(1, { x0: 0.1, y0: 0.1, x1: 0.3, y1: 0.2 }))
    expect(result.current.hint).toBe('limit')
    act(() => result.current.setHint(''))
    act(() => result.current.addDefaultBar(1))
    expect(result.current.hint).toBe('limit')
    expect(result.current.summary.count).toBe(MAX_REGIONS)
  })
})

describe('the chosen bar (audit round 81)', () => {
  it('is no longer chosen once it is undone', () => {
    const result = withBars(1)
    expect(result.current.selectedBar).not.toBeNull()
    act(() => result.current.undo())
    expect(result.current.selectedBar).toBeNull()
    act(() => result.current.redo())
    expect(result.current.selectedBar).not.toBeNull()
  })

  it('a proposal copied onto other pages is the user\'s own there: a new search leaves it alone', async () => {
    const match = { match: 0, page: 0, pattern: 'iban', label: 'IBAN', text: 'DE89', confidence: 'format', region: { page: 0, x0: 0.1, y0: 0.1, x1: 0.5, y1: 0.2 } }
    window.pywebview = { api: {
      redaction_patterns: async () => ({ ok: true, patterns: [{ id: 'iban', label: 'IBAN' }] }),
      find_redaction_matches: async () => ({ ok: true, matches: [match], warnings: [] }),
    } }
    const { result } = renderHook(() => useRedaction({ session: 's', selected: NODE, run: (p) => p, afterChange: () => {} }))
    await act(async () => result.current.enter(NODE))
    await act(async () => result.current.startSearch())
    act(() => result.current.setSelectedBar(result.current.draft.regions[0].id))
    act(() => { result.current.copyToRange('2-3', 3) })
    expect(result.current.draft.regions.map((r) => r.source)).toEqual(['pattern', 'manual', 'manual'])
  })
})
