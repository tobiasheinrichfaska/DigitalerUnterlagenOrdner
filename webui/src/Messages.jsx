// Error and notice. Their place is the middle of the status bar: one line covers nothing and moves nothing.
// More lines reach up over the lower edge of tree and preview (the whole box is limited, a long text scrolls);
// how far is told to the style sheet as --message-cover, so that the tree scrolls the chosen row clear of it.
import { useLayoutEffect, useRef } from 'react'
import { useT } from './i18n/LanguageProvider'

export function Messages({ error, notice, onCloseError, onCloseNotice }) {
  const { t } = useT()
  const slot = useRef(null)
  const box = useRef(null)
  const cameFrom = useRef(null)

  useLayoutEffect(() => {
    const root = document.documentElement
    const measure = () => root.style.setProperty('--message-cover',
      `${Math.max(0, Math.ceil(box.current.offsetHeight - slot.current.offsetHeight))}px`)
    measure()
    if (typeof ResizeObserver === 'undefined') return undefined
    const watch = new ResizeObserver(measure)
    watch.observe(box.current)
    return () => { watch.disconnect(); root.style.removeProperty('--message-cover') }
  }, [])

  // While something is dragged the box lets the pointer through: the tree below scrolls at its lower edge.
  useLayoutEffect(() => {
    const set = (on) => () => box.current?.classList.toggle('let-through', on)
    const [start, end] = [set(true), set(false)]
    const types = { dragstart: start, dragenter: start, dragend: end, drop: end, pointermove: end }
    for (const [type, fn] of Object.entries(types)) window.addEventListener(type, fn, true)
    return () => { for (const [type, fn] of Object.entries(types)) window.removeEventListener(type, fn, true) }
  }, [])

  // ✕ goes away with its message. The mouse leaves the focus where it was; the keyboard gets back to where it
  // came from, else to the chosen entry (menu key, arrows on a redaction bar).
  const closeWith = (close) => (e) => {
    const focused = document.activeElement === e.currentTarget
    close()
    if (!focused) return
    const back = cameFrom.current?.isConnected ? cameFrom.current : document.querySelector('[role="tree"] [tabindex="0"]')
    back?.focus({ preventScroll: true })
  }

  // The regions stay mounted: screen readers only announce TEXT inserted into an existing aria-live node.
  // Empty → collapsed by the :empty rule (never display:none, which would drop them from the accessibility tree).
  const line = (kind, text, close) => (
    <div className="message">
      <p className={kind} dir="auto" aria-live="polite">{text}</p>
      {text && <button type="button" title={t('Schließen')} aria-label={t('Schließen')} onClick={closeWith(close)}
        onMouseDown={(e) => e.preventDefault()}>✕</button>}
    </div>
  )
  return (
    <div className="messages" ref={slot}>
      <div className="messages-box" ref={box} // a long text takes the focus as well: where it came from lies outside
        onFocus={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) cameFrom.current = e.relatedTarget }}>
        {line('error', error, onCloseError)}
        {line('notice', notice, onCloseNotice)}
      </div>
    </div>
  )
}
