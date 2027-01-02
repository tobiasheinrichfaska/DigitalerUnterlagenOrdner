// Manual case 07 MT-55: the tree width follows the splitter, stays in bounds and is remembered.
import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useResizablePane } from './useResizablePane'

const drag = (result, from, to) => {
  act(() => result.current.startResize({ clientX: from, preventDefault() {} }))
  act(() => { window.dispatchEvent(new MouseEvent('mousemove', { clientX: to })) })
  act(() => { window.dispatchEvent(new MouseEvent('mouseup')) })
}

describe('useResizablePane', () => {
  beforeEach(() => { localStorage.clear(); window.innerWidth = 1600 })

  it('follows the drag and is restored by the next start', () => {
    const first = renderHook(() => useResizablePane())
    expect(first.result.current.width).toBe(340)
    drag(first.result, 340, 440)
    expect(first.result.current.width).toBe(440)
    expect(document.body.style.userSelect).toBe('') // text can be marked again
    first.unmount()
    expect(renderHook(() => useResizablePane()).result.current.width).toBe(440)
  })

  it('stays within its bounds and stops following after the button is released', () => {
    const { result } = renderHook(() => useResizablePane())
    drag(result, 340, 2000)
    expect(result.current.width).toBe(800)
    drag(result, 800, 0)
    expect(result.current.width).toBe(220)
    act(() => { window.dispatchEvent(new MouseEvent('mousemove', { clientX: 600 })) })
    expect(result.current.width).toBe(220)
  })

  // Audit round 58: a tree drawn wide in a large window left 50 px for the preview in a small one.
  it('leaves room for the preview in a small window and is wide again in a large one', () => {
    localStorage.setItem('beleg.treeWidth', '800')
    const { result } = renderHook(() => useResizablePane())
    expect(result.current.width).toBe(800)
    act(() => { window.innerWidth = 900; window.dispatchEvent(new Event('resize')) })
    expect(result.current.width).toBe(540)
    act(() => { window.innerWidth = 1600; window.dispatchEvent(new Event('resize')) })
    expect(result.current.width).toBe(800)
  })

  it('a drag in a small window remembers what was possible there', () => {
    window.innerWidth = 900
    const { result } = renderHook(() => useResizablePane())
    drag(result, 340, 790)
    act(() => { window.innerWidth = 1600; window.dispatchEvent(new Event('resize')) })
    expect(result.current.width).toBe(540) // not the 790 nobody ever saw
  })

  it('can be moved with the arrow keys, which then do nothing else', () => {
    const { result } = renderHook(() => useResizablePane())
    const press = (key) => {
      const e = { key, preventDefault: vi.fn(), stopPropagation: vi.fn() }
      act(() => result.current.onSplitterKey(e))
      return e
    }
    expect(press('ArrowRight').stopPropagation).toHaveBeenCalled()
    expect(result.current.width).toBe(360)
    press('ArrowLeft'); press('ArrowLeft')
    expect(result.current.width).toBe(320)
    expect(press('Tab').preventDefault).not.toHaveBeenCalled()
    expect(result.current.width).toBe(320)
  })

  it('ignores a stored width outside the bounds', () => {
    localStorage.setItem('beleg.treeWidth', '5000')
    expect(renderHook(() => useResizablePane()).result.current.width).toBe(340)
  })
})
