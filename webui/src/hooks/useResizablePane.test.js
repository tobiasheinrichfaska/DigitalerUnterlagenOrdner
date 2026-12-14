// Manual case 07 MT-55: the tree width follows the splitter, stays in bounds and is remembered.
import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import { useResizablePane } from './useResizablePane'

const drag = (result, from, to) => {
  act(() => result.current.startResize({ clientX: from, preventDefault() {} }))
  act(() => { window.dispatchEvent(new MouseEvent('mousemove', { clientX: to })) })
  act(() => { window.dispatchEvent(new MouseEvent('mouseup')) })
}

describe('useResizablePane', () => {
  beforeEach(() => localStorage.clear())

  it('follows the drag and is restored by the next start', () => {
    const first = renderHook(() => useResizablePane())
    expect(first.result.current.width).toBe(340)
    drag(first.result, 340, 440)
    expect(first.result.current.width).toBe(440)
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

  it('ignores a stored width outside the bounds', () => {
    localStorage.setItem('beleg.treeWidth', '5000')
    expect(renderHook(() => useResizablePane()).result.current.width).toBe(340)
  })
})
