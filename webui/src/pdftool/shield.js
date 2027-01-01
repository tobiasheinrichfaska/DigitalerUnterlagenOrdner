// While the text tool is on, PDF.js listens on the whole window and document: Backspace, Delete,
// Ctrl+A/X/Z and pasting act on its text notes, and it spares only plain text and number fields.
// Whoever types in a field or works in a dialog must never change a note behind it.
import { zoomForKey } from './zoom.js'

const CLIPBOARD = ['copy', 'cut', 'paste']
const FIELD = 'input, textarea, select'
const FOCUSABLE = 'button, input, textarea, select'

// Every form field of the page. PDF.js has its key listener on the window and its clipboard
// listeners on the document, so the events end just below; our own zoom keys (on the document) stay.
export function shieldFields() {
  const stop = (e) => { if (e.target.closest?.(FIELD)) e.stopPropagation() }
  document.addEventListener('keydown', stop)
  for (const type of CLIPBOARD) document.body.addEventListener(type, stop)
}

function keepTabInside(overlay, e) {
  const items = [...overlay.querySelectorAll(FOCUSABLE)].filter((n) => !n.disabled)
  const [first, last] = [items[0], items[items.length - 1]]
  const at = document.activeElement
  if (e.shiftKey ? at === first || at === overlay : at === last) {
    e.preventDefault();
    (e.shiftKey ? last : first).focus()
  }
}

// PDF.js takes the focus back into a note it has just finished; the keys would then work there, behind the dialog.
const open = [] // { overlay, at: where the focus belongs in it }
document.addEventListener('focusin', (e) => {
  while (open.length && !open.at(-1).overlay.isConnected) open.pop()
  const top = open.at(-1)
  if (!top) return
  if (top.overlay.contains(e.target)) { top.at = e.target; return }
  top.at.focus()
  if (!top.overlay.contains(document.activeElement)) top.overlay.focus() // a button that is greyed out by now
}, true)

// `start`: what has the focus first. PDF.js can take it away before it has arrived there.
export function shieldDialog(overlay, start) {
  open.push({ overlay, at: start })
  overlay.tabIndex = -1 // a click on an empty spot keeps the focus in here
  overlay.style.outline = 'none'
  for (const type of CLIPBOARD) overlay.addEventListener(type, (e) => e.stopPropagation())
  overlay.addEventListener('keydown', (e) => {
    if (zoomForKey(e, 1) !== null) e.preventDefault() // the viewer's own zoom keys: never zoom the window
    if (e.key === 'Tab' && !e.defaultPrevented) keepTabInside(overlay, e)
    e.stopPropagation()
  })
}
