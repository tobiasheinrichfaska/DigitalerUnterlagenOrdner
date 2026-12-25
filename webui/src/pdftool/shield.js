// While the text tool is on, PDF.js listens on the whole window and document: Backspace, Delete,
// Ctrl+A/X/Z and pasting act on its text notes, and it spares only plain text and number fields.
// A dialog or toolbar field keeps these events to itself.
import { zoomForKey } from './zoom.js'

const stop = (e) => e.stopPropagation()

export function keepClipboard(node) {
  for (const type of ['copy', 'cut', 'paste']) node.addEventListener(type, stop)
}

export function shieldDialog(overlay) {
  overlay.tabIndex = -1 // a click on an empty spot keeps the focus in here
  overlay.style.outline = 'none'
  keepClipboard(overlay)
  overlay.addEventListener('keydown', (e) => {
    if (zoomForKey(e, 1) !== null) e.preventDefault() // the viewer's own zoom keys: never zoom the window
    stop(e)
  })
}
