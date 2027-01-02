// Tests for PreviewControls: auto-compute, methodMemory, applied/isBest, DPI guard.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, waitFor, act, fireEvent } from '@testing-library/react'
import { PreviewControls } from './PreviewControls'

// Minimal node shape used across tests
const makeNode = (overrides = {}) => ({
  id: 'n1',
  name: 'doc',
  is_folder: false,
  pdf_length: 2,
  has_source: true,
  is_compressed: false,
  no_compression: false,
  compression_undecided: true,
  compression_no_gain: false,
  dpi_current: 150,
  compression_method: null,
  ...overrides,
})

// Mock pywebview bridge
function installApi(compressOptionsResult = { ok: true, options: [{ method: 'jpg', size: 5000 }], original_size: 10000 }) {
  window.pywebview = {
    api: new Proxy({}, {
      get(_, prop) {
        if (prop === 'then') return undefined
        return () => Promise.resolve(
          prop === 'compress_options' ? compressOptionsResult : { ok: true }
        )
      },
    }),
  }
}

function setup(node, extra = {}) {
  const onPreview = vi.fn()
  const onResolved = vi.fn()
  const dispatch = vi.fn()
  const utils = render(
    <PreviewControls
      node={node}
      session="s1"
      dispatch={dispatch}
      onPreview={onPreview}
      defaultDpi={150}
      onResolved={onResolved}
      {...extra}
    />,
  )
  return { ...utils, onPreview, onResolved, dispatch }
}

beforeEach(() => {
  // Clear methodMemory between tests by re-importing or resetting via module internals.
  // Since methodMemory is module-level and we can't reset it directly, use a clean node id.
})
afterEach(() => {
  delete window.pywebview
  vi.restoreAllMocks()
})

describe('PreviewControls — auto-compute effect', () => {
  it('calls compress_options on mount for a small undecided node', async () => {
    let called = false
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => {
            if (prop === 'compress_options') called = true
            return Promise.resolve({ ok: true, options: [{ method: 'jpg', size: 5000 }], original_size: 10000 })
          }
        },
      }),
    }
    const node = makeNode({ pdf_length: 2 })
    setup(node)
    await waitFor(() => expect(called).toBe(true))
  })

  it('skips auto-compute for large nodes (> 5 pages)', async () => {
    installApi()
    let called = false
    window.pywebview.api = new Proxy({}, {
      get(_, prop) {
        if (prop === 'then') return undefined
        return () => {
          if (prop === 'compress_options') called = true
          return Promise.resolve({ ok: true, options: [], original_size: 0 })
        }
      },
    })
    const node = makeNode({ pdf_length: 10 })
    setup(node)
    // Give a tick for any async
    await new Promise((r) => setTimeout(r, 50))
    expect(called).toBe(false) // should NOT have auto-computed for a large node
  })

  it('skips auto-compute when no_compression is true', async () => {
    let called = false
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => { if (prop === 'compress_options') called = true; return Promise.resolve({ ok: true, options: [] }) }
        },
      }),
    }
    const node = makeNode({ no_compression: true, pdf_length: 2 })
    setup(node)
    await new Promise((r) => setTimeout(r, 50))
    expect(called).toBe(false)
  })

  it('calls onResolved(nodeId, false) when no options exist (no-gain)', async () => {
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => Promise.resolve({ ok: true, options: [], original_size: 5000 })
        },
      }),
    }
    const node = makeNode({ pdf_length: 2 })
    const { onResolved } = setup(node)
    await waitFor(() => expect(onResolved).toHaveBeenCalledWith('n1', false))
  })

  it('calls onResolved(nodeId, true) when options exist', async () => {
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => Promise.resolve({ ok: true, options: [{ method: 'jpg', size: 3000 }], original_size: 5000 })
        },
      }),
    }
    const node = makeNode({ pdf_length: 2 })
    const { onResolved } = setup(node)
    await waitFor(() => expect(onResolved).toHaveBeenCalledWith('n1', true))
  })
})

describe('PreviewControls — applied / isBest state', () => {
  it('shows ✓ übernommen when method matches the applied compression', async () => {
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => Promise.resolve({ ok: true, options: [], original_size: 5000 })
        },
      }),
    }
    const node = makeNode({ is_compressed: true, compression_method: 'jpg', dpi_current: 150 })
    setup(node)
    await waitFor(() => expect(screen.getByText(/übernommen/)).toBeInTheDocument())
  })

  it.each([
    ['method', (c) => fireEvent.change(c.querySelector('select'), { target: { value: 'png' } }), { method: 'png', dpi: 150 }],
    ['DPI', (c) => {
      const slider = c.querySelector('input[type="range"]')
      fireEvent.change(slider, { target: { value: '100' } })
      fireEvent.mouseUp(slider)
    }, { method: 'jpg', dpi: 100 }],
  ])('another %s than the applied one can be applied', async (_what, choose, sent) => {
    installApi({ ok: true, options: [{ method: 'jpg', size: 5000 }, { method: 'png', size: 6000 }], original_size: 10000 })
    const { container, dispatch } = setup(makeNode({ is_compressed: true, compression_method: 'jpg', dpi_current: 150 }))
    fireEvent.focus(container.querySelector('select')) // opening the list evaluates
    fireEvent.mouseDown(container.querySelector('select'))
    await waitFor(() => expect(container.querySelector('option[value="png"]')).toBeTruthy())
    expect(screen.getByText(/übernommen/)).toBeDisabled()
    choose(container)
    fireEvent.click(await screen.findByText(/Lesbarkeit geprüft/))
    expect(dispatch).toHaveBeenCalledWith(expect.objectContaining({ type: 'Compress', ...sent }))
  })
})

describe('PreviewControls — no_compression / no_source locks', () => {
  it('shows "bereits komprimiert" for a node with no source', async () => {
    window.pywebview = {
      api: new Proxy({}, { get(_, prop) { if (prop === 'then') return undefined; return () => Promise.resolve({ ok: true }) } }),
    }
    const node = makeNode({ has_source: false, no_compression: false })
    setup(node)
    expect(screen.getByText(/bereits komprimiert/)).toBeInTheDocument()
  })
})

describe('PreviewControls — rotate button order (v3.10.0 #4)', () => {
  it('renders left-then-right (↺ before ↻)', () => {
    window.pywebview = {
      api: new Proxy({}, { get(_, prop) { if (prop === 'then') return undefined; return () => Promise.resolve({ ok: true, options: [] }) } }),
    }
    const node = makeNode({ pdf_length: 10 }) // large → no auto-compute noise
    setup(node)
    const left = screen.getByTitle('links drehen')
    const right = screen.getByTitle('rechts drehen')
    // left must appear BEFORE right in document order
    expect(left.compareDocumentPosition(right) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})

describe('PreviewControls — loadOptions .catch guard', () => {
  it('each rotate button turns its own way', () => {
    const { dispatch } = setup(makeNode())
    for (const [name, direction] of [['links drehen', 'left'], ['rechts drehen', 'right']]) {
      fireEvent.click(screen.getByRole('button', { name }))
      expect(dispatch).toHaveBeenLastCalledWith({ type: 'Rotate', node_id: 'n1', direction })
    }
  })

  it('choosing „unkomprimierte Fassung“ for an applied entry takes the compression back', async () => {
    const { dispatch } = setup(makeNode({ is_compressed: true, compression_method: 'jpg', compression_undecided: false }))
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'original' } })
    fireEvent.click(screen.getByRole('button', { name: /Lesbarkeit geprüft/ }))
    expect(dispatch).toHaveBeenCalledWith({ type: 'Reset', node_id: 'n1' })
  })

  it('clears loading state when compress_options rejects', async () => {
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => prop === 'compress_options'
            ? Promise.reject(new Error('bridge failure'))
            : Promise.resolve({ ok: true })
        },
      }),
    }
    // Use a large node so auto-compute doesn't trigger; trigger loadOptions via onFocus
    const node = makeNode({ pdf_length: 10 })
    const { container } = setup(node)
    const select = container.querySelector('.compress-select')
    // Trigger loadOptions via focus
    act(() => { select.dispatchEvent(new Event('focus', { bubbles: true })) })
    // Loading spinner should clear when the rejection is caught
    await waitFor(() => expect(screen.queryByText(/Komprimierung läuft/)).toBeFalsy())
  })
})

describe('PreviewControls — a failed evaluation reaches the user', () => {
  it('shows the backend error and retries on the next dropdown open', async () => {
    let calls = 0
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => {
            if (prop !== 'compress_options') return Promise.resolve({ ok: true })
            calls += 1
            return Promise.resolve(calls === 1
              ? { ok: false, error: 'Komprimierung wegen Datenfehler fehlgeschlagen.' }
              : { ok: true, options: [{ method: 'jpg', size: 3000 }], original_size: 5000 })
          }
        },
      }),
    }
    const { container, onResolved } = setup(makeNode({ id: 'fail1', pdf_length: 2 }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('wegen Datenfehler'))
    expect(onResolved).not.toHaveBeenCalled()
    act(() => { container.querySelector('.compress-select').focus() })
    await waitFor(() => expect(onResolved).toHaveBeenCalledWith('fail1', true))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('shows an error when the bridge call rejects', async () => {
    window.pywebview = {
      api: new Proxy({}, {
        get(_, prop) {
          if (prop === 'then') return undefined
          return () => prop === 'compress_options' ? Promise.reject(new Error('bridge')) : Promise.resolve({ ok: true })
        },
      }),
    }
    setup(makeNode({ id: 'fail2', pdf_length: 2 }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Komprimierung fehlgeschlagen.'))
  })
})

describe('the entry changes under the controls (audit round 30)', () => {
  const api = (answer) => {
    const calls = []
    window.pywebview = { api: new Proxy({}, { get(_, prop) {
      if (prop === 'then') return undefined
      return async (...args) => { if (prop === 'compress_options') { calls.push(args); return answer(calls.length) } return { ok: true } }
    } }) }
    return calls
  }
  const both = { ok: true, options: [{ method: 'png', size: 10 }, { method: 'jpg', size: 20 }], original_size: 100 }
  const update = (utils, node, extra) => utils.rerender(<PreviewControls node={node} session="s1" dispatch={utils.dispatch}
    onPreview={utils.onPreview} defaultDpi={150} onResolved={utils.onResolved} {...extra} />)
  const flush = () => act(async () => { await new Promise((r) => { setTimeout(r, 10) }) })

  it('undoing an applied compression also ends the preview of another method', async () => {
    api(() => both)
    const utils = setup(makeNode({ id: 'undo30', is_compressed: true, compression_method: 'jpg' }))
    await flush()
    expect(utils.onPreview).not.toHaveBeenCalled() // mounting starts nothing
    update(utils, makeNode({ id: 'undo30' }))
    await flush()
    expect(screen.getByRole('combobox').value).toBe('original')
    expect(utils.onPreview).toHaveBeenLastCalledWith(null)
  })

  it('a short entry is evaluated again after a rotation withdrew „nothing smaller“', async () => {
    const calls = api(() => ({ ok: true, options: [], original_size: 100 }))
    const utils = setup(makeNode({ id: 'rot30', compression_no_gain: true }))
    await flush()
    expect(calls).toHaveLength(0)
    update(utils, makeNode({ id: 'rot30' }))
    await flush()
    expect(calls).toHaveLength(1)
    expect(utils.onResolved).toHaveBeenLastCalledWith('rot30', false)
  })

  it('„beste“ stands beside the smallest version only (audit round 94)', async () => {
    api(() => both)
    setup(makeNode({ id: 'best94' }))
    await flush()
    const size = () => document.querySelector('.csize').textContent
    expect(size()).toContain('beste')
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'jpg' } })
    expect(size()).not.toContain('beste')
  })

  it('the sizes of a short entry follow its new content; a method that is gone is not kept', async () => {
    api((n) => (n === 1 ? both : { ok: true, options: [{ method: 'jpg', size: 30720 }], original_size: 102400 }))
    const utils = setup(makeNode({ id: 'size30' }))
    await flush()
    expect(screen.getByRole('combobox').value).toBe('png')
    update(utils, makeNode({ id: 'size30' }))
    await flush()
    expect(screen.getByRole('combobox').value).toBe('jpg')
    expect(screen.getByRole('option', { name: /JPEG \(Graustufen\) — 30 KB/ })).toBeInTheDocument()
    expect(utils.onPreview).toHaveBeenLastCalledWith({ dpi: 150, method: 'jpg' })
  })

  it('a long entry drops its old list and computes only when the list is opened', async () => {
    const calls = api(() => both)
    const utils = setup(makeNode({ id: 'long30', pdf_length: 50 }))
    act(() => { screen.getByRole('combobox').focus() })
    await flush()
    expect(calls).toHaveLength(1)
    act(() => { screen.getByRole('combobox').blur() })
    update(utils, makeNode({ id: 'long30', pdf_length: 50 }))
    await flush()
    expect(calls).toHaveLength(1)
    expect(screen.queryByRole('option', { name: /PNG/ })).toBeNull()
    act(() => { screen.getByRole('combobox').focus() })
    await flush()
    expect(calls).toHaveLength(2)
  })

  it.each([100, 200])('an undone compression at %i DPI is evaluated at the DPI the slider shows (audit round 31)', async (dpi) => {
    const calls = api(() => both)
    const utils = setup(makeNode({ id: `dpi31-${dpi}`, is_compressed: true, compression_method: 'jpg', dpi_current: dpi }))
    update(utils, makeNode({ id: `dpi31-${dpi}`, dpi_current: null }))
    await flush()
    expect(screen.getByRole('slider').value).toBe('150')
    expect(calls.map((c) => c[2])).toEqual([150])
  })

  it('opening the list while the evaluation runs neither repeats it nor loses the proposal (audit round 31)', async () => {
    let answer
    const calls = api(() => new Promise((r) => { answer = r }))
    const utils = setup(makeNode({ id: 'open31' }))
    act(() => { screen.getByRole('combobox').focus() })
    await flush()
    expect(calls).toHaveLength(1)
    await act(async () => { answer(both) })
    expect(screen.getByRole('combobox').value).toBe('png')
    expect(utils.onPreview).toHaveBeenLastCalledWith({ dpi: 150, method: 'png' })
  })

  it('a late answer after leaving a re-evaluated no-gain entry sets no preview (audit round 32)', async () => {
    let answer
    const calls = api(() => new Promise((r) => { answer = r }))
    const utils = setup(makeNode({ id: 'left32', compression_no_gain: true }))
    update(utils, makeNode({ id: 'left32' })) // other bytes: evaluated again
    await flush()
    expect(calls).toHaveLength(1)
    utils.unmount() // another entry is selected (the component is keyed by the entry)
    utils.onPreview.mockClear()
    await act(async () => { answer(both) })
    expect(utils.onPreview).not.toHaveBeenCalled()
    expect(utils.onResolved).not.toHaveBeenCalled()
  })

  it('an entry that became not compressible meanwhile gets no compressed preview (audit round 32)', async () => {
    let answer
    api(() => new Promise((r) => { answer = r }))
    const utils = setup(makeNode({ id: 'off32' }))
    await flush()
    update(utils, makeNode({ id: 'off32', no_compression: true }))
    await act(async () => { answer(both) })
    expect(utils.onPreview).not.toHaveBeenCalledWith(expect.objectContaining({ dpi: 150 }))
  })

  it('a refused apply leaves the tried version on screen, next to its name in the list (audit round 33)', async () => {
    api(() => both)
    const dispatch = vi.fn(() => Promise.resolve({ ok: false, error: 'x' }))
    const utils = setup(makeNode({ id: 'refused33' }), { dispatch })
    await flush()
    const button = screen.getByRole('button', { name: /Lesbarkeit|Readab|legib/i })
    await act(async () => { button.click() })
    expect(dispatch).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('combobox').value).toBe('png')
    expect(utils.onPreview).toHaveBeenLastCalledWith({ dpi: 150, method: 'png' })
    // the accepted one shows the stored bytes as soon as the model has changed
    update(utils, makeNode({ id: 'refused33', is_compressed: true, compression_method: 'png' }))
    await flush()
    expect(utils.onPreview).toHaveBeenLastCalledWith(null)
  })

  it('a saved compressed entry says why its list is locked (audit round 34)', () => {
    api(() => both)
    setup(makeNode({ id: 'locked34', has_source: false, is_compressed: true, compression_method: 'jpg' }))
    const list = screen.getByRole('combobox')
    expect(list).toBeDisabled()
    expect(list.selectedOptions[0]).toHaveTextContent('bereits komprimiert (keine Quelle)')
  })

  it('undo and redo of an applied compression never show the sizes of another DPI (audit round 46)', async () => {
    api(() => both)
    const utils = setup(makeNode({ id: 'redo46', dpi_current: null }))
    await flush() // sizes for 150 DPI
    const done = makeNode({ id: 'redo46', is_compressed: true, compression_method: 'png', dpi_current: 70 })
    const sizes = () => utils.container.textContent
    expect(sizes()).toContain('KB')
    update(utils, done) // redo: the entry was compressed at 70 DPI
    await flush()
    expect(sizes()).not.toContain('KB')
    expect([...screen.getByRole('combobox').options].some((o) => /KB/.test(o.textContent))).toBe(false)
  })

  it('a change that does not touch the compression leaves the slider and its list (audit round 80)', async () => {
    const calls = api(() => both)
    const utils = setup(makeNode({ id: 'status80' }))
    await flush()
    fireEvent.change(screen.getByRole('slider'), { target: { value: '100' } })
    fireEvent.mouseUp(screen.getByRole('slider'))
    await flush()
    update(utils, makeNode({ id: 'status80', status: 'erfasst' }))
    await flush()
    expect(screen.getByRole('slider')).toHaveValue('100')
    expect(calls.at(-1)[2]).toBe(100)
  })

  it('the uncompressed version of an uncompressed entry is what is stored: nothing to apply (audit round 80)', async () => {
    api(() => both)
    setup(makeNode({ id: 'plain80' }))
    await flush()
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'original' } })
    expect(screen.getByRole('button', { name: /übernommen/ })).toBeDisabled()
  })

  it('the sizes stay when the shown choice itself was applied (audit round 46)', async () => {
    const calls = api(() => both)
    const utils = setup(makeNode({ id: 'apply46' }))
    await flush()
    await act(async () => { screen.getByRole('button', { name: /Lesbarkeit/ }).click() })
    update(utils, makeNode({ id: 'apply46', is_compressed: true, compression_method: 'png' }))
    await flush()
    expect(utils.container.textContent).toContain('KB')
    expect(calls).toHaveLength(1)
  })

  it('the slider moved while the choice is applied: list and sizes never belong to another DPI (audit round 79)', async () => {
    for (const late of [false, true]) {
      const id = `slide79${late}`
      const waiting = []
      const calls = api((n) => (n === 1 ? both : new Promise((r) => { waiting.push(r) })))
      const utils = setup(makeNode({ id }))
      await flush()
      act(() => { screen.getByRole('button', { name: /Lesbarkeit/ }).click() })
      const slider = screen.getByRole('slider')
      fireEvent.change(slider, { target: { value: '300' } })
      fireEvent.mouseUp(slider)
      await flush()
      const none = () => act(async () => { waiting[0]({ ok: true, options: [], original_size: 100 }) })
      if (!late) await none()
      update(utils, makeNode({ id, is_compressed: true, compression_method: 'png' }))
      if (late) await none()
      await flush()
      expect(slider.value).toBe('150')
      expect(screen.getByRole('combobox').value).toBe('png')
      expect(screen.getByRole('button', { name: /übernommen/ })).toBeDisabled()
      fireEvent.mouseDown(screen.getByRole('combobox')) // the list is computed for the entry's own DPI
      await flush()
      expect(calls.at(-1)[2]).toBe(150)
      utils.unmount()
    }
  })

  it('„unkomprimierte Fassung“ chosen once stays chosen when the entry is shown again (audit round 79)', async () => {
    api(() => both)
    const first = setup(makeNode({ id: 'kept79' }))
    await flush()
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'original' } })
    first.unmount()
    const again = setup(makeNode({ id: 'kept79' }))
    await flush()
    expect(screen.getByRole('combobox').value).toBe('original')
    expect(again.onPreview).not.toHaveBeenCalled()
  })

  // audit round 53: „Lesbarkeit geprüft“ may only confirm the version that is on screen
  const slide = (to, up = (s) => fireEvent.mouseUp(s)) => {
    const slider = screen.getByRole('slider')
    fireEvent.change(slider, { target: { value: String(to) } })
    up(slider)
  }
  const shownIsApplied = (utils, dpi, method) => {
    expect(utils.onPreview).toHaveBeenLastCalledWith({ dpi, method })
    act(() => { screen.getByRole('button', { name: /Lesbarkeit/ }).click() })
    expect(utils.dispatch).toHaveBeenLastCalledWith(expect.objectContaining({ type: 'Compress', dpi, method }))
  }

  it.each(['mouseUp', 'touchEnd'])('the list is asked for anew when the slider is let go (%s)', async (letGo) => {
    const calls = api(() => Promise.resolve(both))
    setup(makeNode({ id: `let-go-${letGo}` }))
    await flush()
    slide(100, (slider) => fireEvent[letGo](slider))
    await flush()
    expect(calls.map((c) => c[2])).toEqual([150, 100])
  })

  it('the slider moved while the first evaluation runs: shown, listed and applied at the same DPI', async () => {
    const waiting = []
    const calls = api(() => new Promise((r) => { waiting.push(r) }))
    const utils = setup(makeNode({ id: 'race53' }))
    await flush()
    slide(50)
    await flush()
    expect(calls.map((c) => c[2])).toEqual([150, 50])
    await act(async () => { waiting[1](both) })
    await act(async () => { waiting[0]({ ...both, options: [{ method: 'jpg', size: 1 }] }) })
    shownIsApplied(utils, 50, 'png')
  })

  it('the slider moved with the keyboard shows the new version too', async () => {
    api(() => both)
    const utils = setup(makeNode({ id: 'keys53' }))
    await flush()
    slide(100, (s) => fireEvent.keyUp(s, { key: 'ArrowLeft' }))
    await waitFor(() => expect(utils.onPreview).toHaveBeenLastCalledWith({ dpi: 100, method: 'png' }))
    shownIsApplied(utils, 100, 'png')
  })

  it('the slider moved step by step with the keyboard is evaluated once, at the end (audit round 88)', async () => {
    const calls = api(() => both)
    const utils = setup(makeNode({ id: 'steps88' }))
    await flush()
    const key = (s) => fireEvent.keyUp(s, { key: 'ArrowRight' })
    for (const dpi of [160, 170, 180, 180]) slide(dpi, key)
    await waitFor(() => expect(calls.map((c) => c[2])).toEqual([150, 180]))
    slide(180, key) // at the end of the slider: nothing new
    await new Promise((r) => setTimeout(r, 300))
    expect(calls).toHaveLength(2)
    // leaving the slider (e.g. for „Lesbarkeit geprüft“) does not wait
    slide(200, (s) => { key(s); fireEvent.blur(s) })
    shownIsApplied(utils, 200, 'png')
    await new Promise((r) => setTimeout(r, 300))
    expect(calls.map((c) => c[2])).toEqual([150, 180, 200])
  })

  it('the next step taken before the pause is over is not taken back (audit round 89)', async () => {
    const calls = api(() => both)
    setup(makeNode({ id: 'pause89' }))
    await flush()
    const slider = screen.getByRole('slider')
    slide(160, (s) => fireEvent.keyUp(s, { key: 'ArrowRight' }))
    fireEvent.change(slider, { target: { value: '170' } }) // the key is held down
    await act(() => new Promise((r) => setTimeout(r, 300)))
    expect(slider.value).toBe('170')
    expect(calls.map((c) => c[2])).toEqual([150])
    fireEvent.keyUp(slider, { key: 'ArrowRight' })
    await waitFor(() => expect(calls.map((c) => c[2])).toEqual([150, 170]))
    expect(slider.value).toBe('170')
  })

  it('another entry chosen right after a key press: nothing is shown in its place', async () => {
    const calls = api(() => both)
    const utils = setup(makeNode({ id: 'left88' }))
    await flush()
    slide(200, (s) => fireEvent.keyUp(s, { key: 'ArrowRight' }))
    utils.unmount()
    const shown = utils.onPreview.mock.calls.length
    await new Promise((r) => setTimeout(r, 300))
    expect(calls).toHaveLength(1)
    expect(utils.onPreview).toHaveBeenCalledTimes(shown)
  })

  it('an undo right after a key press keeps the DPI of the entry', async () => {
    const calls = api(() => both)
    const utils = setup(makeNode({ id: 'undo88', is_compressed: true, compression_method: 'png', dpi_current: 150 }))
    slide(200, (s) => fireEvent.keyUp(s, { key: 'ArrowRight' }))
    update(utils, makeNode({ id: 'undo88' }))
    await new Promise((r) => setTimeout(r, 300))
    expect(screen.getByRole('slider').value).toBe('150')
    expect(calls.map((c) => c[2])).toEqual([150])
  })

  it('with the uncompressed version chosen the list follows the slider and nothing is proposed', async () => {
    const calls = api(() => both)
    const utils = setup(makeNode({ id: 'orig53' }))
    await flush()
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'original' } })
    slide(80)
    await flush()
    expect(calls.map((c) => c[2])).toEqual([150, 80])
    expect(screen.getByRole('combobox').value).toBe('original')
    expect(utils.onPreview).toHaveBeenLastCalledWith({ dpi: 150, method: 'original' })
  })

  it('a method the new DPI does not offer is replaced by one that is listed; the red dot stays', async () => {
    api((n) => (n === 1 ? both : { ok: true, options: n === 2 ? [{ method: 'jpg', size: 30 }] : [], original_size: 100 }))
    const utils = setup(makeNode({ id: 'gone53' }))
    await flush()
    slide(200)
    await flush()
    expect(screen.getByRole('combobox').value).toBe('jpg')
    expect(utils.onPreview).toHaveBeenLastCalledWith({ dpi: 200, method: 'jpg' })
    slide(300)
    await flush()
    expect(screen.getByRole('combobox').value).toBe('original')
    expect(utils.onPreview).toHaveBeenLastCalledWith(null)
    expect(utils.onResolved).not.toHaveBeenCalledWith('gone53', false) // 300 DPI decides nothing
  })

  it('an applied entry at a DPI without a smaller version: list and preview show the same (audit round 54)', async () => {
    const at = { 150: both, 300: { ok: true, options: [], original_size: 100 } }
    const calls = api(() => at[calls.at(-1)[2]])
    const utils = setup(makeNode({ id: 'applied54', is_compressed: true, compression_method: 'png' }))
    slide(300)
    await flush()
    expect(screen.getByRole('combobox').value).toBe('original')
    expect(utils.onPreview).toHaveBeenLastCalledWith({ dpi: 300, method: 'original' }) // null = the applied bytes
    slide(150)
    await flush()
    expect(screen.getByRole('combobox').value).toBe('png')
    expect(utils.onPreview).toHaveBeenLastCalledWith({ dpi: 150, method: 'png' })
    expect(screen.getByRole('button', { name: /übernommen/ })).toBeDisabled()
  })

  it('a method the slider lost comes back with it, but not over a choice made since (audit round 54)', async () => {
    const at = { 150: both, 200: { ...both, options: [both.options[1]] }, 300: { ok: true, options: [], original_size: 100 } }
    const calls = api(() => at[calls.at(-1)[2]])
    setup(makeNode({ id: 'back54' }))
    await flush()
    const list = screen.getByRole('combobox')
    for (const [dpi, method] of [[200, 'jpg'], [300, 'original'], [150, 'png'], [300, 'original']]) {
      slide(dpi)
      await flush()
      expect(list.value).toBe(method)
    }
    slide(200)
    await flush()
    fireEvent.change(list, { target: { value: 'original' } })
    slide(150)
    await flush()
    expect(list.value).toBe('original')
  })

  it('the applied method also comes back after another change of the entry (audit round 55)', async () => {
    const at = { 150: both, 300: { ok: true, options: [], original_size: 100 } }
    const calls = api(() => at[calls.at(-1)[2]])
    const node = makeNode({ id: 'status55', is_compressed: true, compression_method: 'png' })
    const utils = setup(node)
    slide(300)
    await flush()
    utils.rerender(<PreviewControls node={{ ...node, status: 'erfasst' }} session="s1" dispatch={utils.dispatch}
      onPreview={utils.onPreview} defaultDpi={150} onResolved={utils.onResolved} />)
    await flush()
    slide(150)
    await flush()
    expect(screen.getByRole('combobox').value).toBe('png')
    expect(screen.getByRole('button', { name: /übernommen/ })).toBeDisabled()
  })
})
