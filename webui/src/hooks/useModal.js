// Shared focus-management hook for modal dialogs.
//
// On mount:
//   - Focuses the first focusable element inside the dialog (or a supplied ref).
//   - Traps Tab within the dialog (Shift+Tab wraps from first → last, Tab wraps last → first).
//   - Closes on Escape by calling onClose().
//   - Restores focus to the element that was active before the dialog opened. If that element is gone
//     or disabled by then (e.g. the button that opened the dialog is spent), or if nothing had focus
//     (<body>: where a browser puts it once the focused button is disabled), `restoreFocus()` names
//     the element to focus instead, so focus never falls back to <body>.
//
// Usage:
//   const dialogRef = useModal({ onClose })
//   return <div ref={dialogRef} role="dialog" aria-modal="true"> … </div>
import { useEffect, useLayoutEffect, useRef } from 'react'

const FOCUSABLE = [
  'a[href]', 'button:not([disabled])', 'textarea:not([disabled])',
  'input:not([disabled])', 'select:not([disabled])', '[tabindex]:not([tabindex="-1"])',
].join(', ')

// Dialogs open right now. An answer that arrives late can put a second one over the first: only the
// one on top (last in the document, as all share one z-index) takes keys and focus (audit round 24).
const openDialogs = []
const topDialog = () => openDialogs.reduce(
  (top, el) => (!top || (top.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) ? el : top), null)

// Handlers for the backdrop: a click on it closes the dialog, but not one whose press began inside it
// (selecting text and letting go beside the dialog counts as a click on the backdrop; audit round 35),
// nor the second click of the double click that opened it (`detail` counts them; audit round 57).
export function useBackdrop(onClose) {
  const pressedInside = useRef(false)
  return {
    onMouseDown: (e) => { pressedInside.current = e.target !== e.currentTarget },
    onClick: (e) => {
      if (e.detail > 1) return
      const inside = pressedInside.current
      pressedInside.current = false
      if (!inside) onClose?.()
    },
  }
}

export function useModal({ onClose, restoreFocus }) {
  const dialogRef = useRef(null)
  const previousFocus = useRef(null)
  // Keep the latest onClose in a ref: callers pass inline arrows (new identity every
  // render), and an [onClose] dependency re-ran the effect on every parent render —
  // stealing focus back to the first control (F2, audit r1).
  const closeRef = useRef(onClose)
  const restoreRef = useRef(restoreFocus)
  useLayoutEffect(() => { closeRef.current = onClose; restoreRef.current = restoreFocus })

  // Before the dialog is painted: after a plain effect a busy computer showed it while it did not
  // hear a key yet, and a quick Escape was lost (audit round 86).
  useLayoutEffect(() => {
    // Remember who had focus before the dialog opened so we can restore it on unmount.
    previousFocus.current = document.activeElement

    const el = dialogRef.current
    if (!el) return

    // Focus the first focusable element in the dialog.
    const focusables = () => Array.from(el.querySelectorAll(FOCUSABLE))
    openDialogs.push(el)
    if (topDialog() === el) focusables()[0]?.focus()

    const onKey = (e) => {
      // one Escape closes one dialog, also when React removes it before the next listener runs
      if (e.defaultPrevented || topDialog() !== el) return
      if (e.key === 'Escape') {
        e.preventDefault()
        closeRef.current()
        return
      }
      if (e.key !== 'Tab') return
      const items = focusables()
      if (!items.length) { e.preventDefault(); return }
      const firstItem = items[0]
      const lastItem = items[items.length - 1]
      // a click on plain text takes the focus out of the dialog: Shift+Tab then went on behind it (audit round 90)
      const outside = !el.contains(document.activeElement)
      if (outside || document.activeElement === (e.shiftKey ? firstItem : lastItem)) {
        e.preventDefault()
        ;(e.shiftKey ? lastItem : firstItem).focus()
      }
    }

    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      openDialogs.splice(openDialogs.indexOf(el), 1)
    }
  }, [])

  // Once the dialog is gone and the button that opened it may be usable again.
  useEffect(() => {
    return () => {
      // Restore focus to whoever had it before the dialog opened.
      const prev = previousFocus.current
      const usable = prev && prev !== document.body && typeof prev.focus === 'function' && prev.isConnected && !prev.disabled
      const below = topDialog()
      if (below) { // another dialog is still open: focus belongs into it
        if (usable && below.contains(prev)) prev.focus()
        else if (!below.contains(document.activeElement)) below.querySelector(FOCUSABLE)?.focus()
        return
      }
      const target = usable ? prev : restoreRef.current?.()
      target?.focus?.()
    }
  }, [])

  return dialogRef
}
