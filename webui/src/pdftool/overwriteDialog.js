// Accessible vanilla-DOM dialog (like passwordDialog.js) before the opened PDF is replaced.
// Resolves to 'overwrite' | 'saveas' | null.
import { toolT } from './lang.js'
import { shieldDialog } from './shield.js'

const el = (tag, props = {}, kids = []) => {
  const n = Object.assign(document.createElement(tag), props)
  for (const k of kids) n.append(k)
  return n
}

export function openOverwriteDialog({ name, backup }) {
  return new Promise((resolve) => {
    const prev = document.activeElement
    const title = el('h2', { id: 'ow-title', textContent: toolT('Originaldatei überschreiben?') })
    title.style.cssText = 'font-size:16px;margin:0 0 8px'
    const text = el('p', {
      id: 'ow-text',
      textContent: backup
        ? toolT('„{name}“ wird durch die bearbeitete Fassung ersetzt. Vorher wird die Sicherungskopie „{backup}“ angelegt.', { name, backup })
        : toolT('„{name}“ wird durch die bearbeitete Fassung ersetzt. Es wird keine Sicherungskopie angelegt.', { name }),
    })
    text.style.overflowWrap = 'anywhere'
    const overwrite = el('button', { type: 'button', textContent: toolT('Überschreiben') })
    const saveAs = el('button', { type: 'button', textContent: toolT('Speichern unter…') })
    const cancel = el('button', { type: 'button', textContent: toolT('Abbrechen') })
    const items = [saveAs, overwrite, cancel]
    const row = el('div', {}, items)
    row.style.cssText = 'display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap'
    const box = el('div', { role: 'dialog', ariaModal: 'true' }, [title, text, row])
    box.setAttribute('role', 'dialog')
    box.setAttribute('aria-labelledby', 'ow-title')
    box.setAttribute('aria-describedby', 'ow-text')
    box.style.cssText = 'background:#fff;padding:16px;border-radius:8px;width:420px;max-width:90vw'
    const overlay = el('div', { id: 'ow-overlay' }, [box])
    overlay.style.cssText = 'position:fixed;inset:0;z-index:50;background:rgba(0,0,0,.45);'
      + 'display:flex;align-items:center;justify-content:center'

    const done = (value) => {
      overlay.remove()
      try { prev && prev.focus && prev.focus() } catch { /* ignore */ }
      resolve(value)
    }
    overwrite.addEventListener('click', () => done('overwrite'))
    saveAs.addEventListener('click', () => done('saveas'))
    cancel.addEventListener('click', () => done(null))
    overlay.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') { e.preventDefault(); done(null) }
      if (e.key === 'Tab') {  // keep focus inside the modal
        const i = items.indexOf(document.activeElement)
        e.preventDefault()
        items[(i + (e.shiftKey ? items.length - 1 : 1)) % items.length].focus()
      }
    })
    shieldDialog(overlay, saveAs)
    document.body.append(overlay)
    saveAs.focus()  // the harmless choice: Enter never overwrites by accident
  })
}
