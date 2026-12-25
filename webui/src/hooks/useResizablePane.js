import { useState, useEffect, useCallback } from 'react'

const STEP = 20

// A draggable pane width persisted to localStorage. Returns the current width, a `startResize`
// mousedown handler and an `onSplitterKey` keydown handler (arrow keys) for the splitter.
// `reserve` px of the window always stay for the other pane; the wish is kept for a larger window.
export function useResizablePane({ key = 'beleg.treeWidth', min = 220, max = 800, def = 340, reserve = 360 } = {}) {
  const [wish, setWish] = useState(() => {
    const v = parseInt(localStorage.getItem(key), 10)
    return v >= min && v <= max ? v : def // remembered across sessions (UI pref, not the document)
  })
  const [room, setRoom] = useState(() => window.innerWidth - reserve)
  const limit = Math.max(min, Math.min(max, room))
  const width = Math.min(wish, limit)

  useEffect(() => {
    const onResize = () => setRoom(window.innerWidth - reserve)
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [reserve])

  useEffect(() => { localStorage.setItem(key, String(wish)) }, [key, wish])

  const setWidth = useCallback((w) => setWish(Math.max(min, Math.min(limit, w))), [min, limit])

  const startResize = useCallback((e) => {
    e.preventDefault()
    const startX = e.clientX, startW = width
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    const onMove = (ev) => setWidth(startW + ev.clientX - startX)
    const onUp = () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }, [width, setWidth])

  const onSplitterKey = useCallback((e) => {
    const step = { ArrowLeft: -STEP, ArrowRight: STEP }[e.key]
    if (!step) return
    e.preventDefault()
    e.stopPropagation() // the same keys fold the tree
    setWidth(width + step)
  }, [width, setWidth])

  return { width, min, max: limit, startResize, onSplitterKey }
}
