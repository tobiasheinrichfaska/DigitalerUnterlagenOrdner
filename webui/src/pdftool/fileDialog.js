// Vanilla-DOM DATEV filing dialog for the PDF-Tool surface (the organizer uses the React
// DatevFileDialog). Shares the pure logic in lib/datevFiling.js so both surfaces behave the
// same. openFileDialog(...) resolves to the datev_file opts object, or null on cancel.
import { filterClients, registersFor, MONTHS, yearChoices, validateFiling, buildFileOpts, soleClientGuid }
  from '../lib/datevFiling.js'
import { toolT } from './lang.js'
import { shieldDialog } from './shield.js'

const el = (tag, props = {}, kids = []) => {
  const n = Object.assign(document.createElement(tag), props)
  for (const k of kids) n.append(k)
  return n
}

export function openFileDialog({ clients, placements = [], currentYear, defaultName = '' }) {
  return new Promise((resolve) => {
    const state = { clientGuid: '', description: defaultName, folderId: '', registerId: '',
      documentDate: '', dateBad: false, fiscalYear: '', fiscalMonth: '' }

    const search = el('input', { type: 'search', placeholder: toolT('Suchen (Nummer oder Name)…'),
      ariaLabel: toolT('Mandant suchen') })
    const clientSel = el('select', { size: 6, ariaLabel: toolT('Mandant'), style: 'width:100%;flex-shrink:0' })
    const descInp = el('input', { type: 'text', value: defaultName,
      placeholder: toolT('Name des Dokuments in DATEV'), ariaLabel: toolT('Bezeichnung') })
    const folderSel = el('select', { ariaLabel: toolT('Ordner') })
    const registerSel = el('select', { ariaLabel: toolT('Register'), disabled: true })
    const dateInp = el('input', { type: 'date', ariaLabel: toolT('Belegdatum') })
    const yearSel = el('select', { ariaLabel: toolT('Veranlagungsjahr') })
    const monthSel = el('select', { ariaLabel: toolT('Veranlagungsmonat') })
    const fileBtn = el('button', { type: 'button', textContent: toolT('Ablegen'), disabled: true })
    const cancelBtn = el('button', { type: 'button', textContent: toolT('Abbrechen') })
    const hint = el('div', { dir: 'auto', style: 'color:#b91c1c;font-size:13px;min-height:1em' })

    const opt = (v, label) => el('option', { value: String(v), textContent: label, title: label })
    const fillClients = () => {
      const matches = filterClients(clients, search.value)
      clientSel.replaceChildren(...matches.map(
        (c) => opt(c.guid, `${c.number ? `${c.number} — ` : ''}${c.name}`)))
      // auto-select the sole match (a 1-option listbox doesn't fire change on click in WebView2);
      // if the current selection scrolled out of the filtered set, drop it so a stale guid can't submit.
      const sole = soleClientGuid(matches)
      if (sole) state.clientGuid = sole
      else if (!matches.some((c) => c.guid === state.clientGuid)) state.clientGuid = ''
      clientSel.value = state.clientGuid   // the refilled list always marks the client that is filed to
      refresh()
    }
    const fillRegisters = () => {
      const regs = registersFor(placements, state.folderId)
      registerSel.disabled = !regs.length
      registerSel.replaceChildren(opt('', toolT('— ohne —')), ...regs.map((r) => opt(r.id, r.name || r.id)))
    }
    folderSel.replaceChildren(opt('', toolT('— ohne —')),
      ...placements.map((f) => opt(f.id, f.name || f.id)))
    yearSel.replaceChildren(opt('', toolT('— ohne —')),
      ...yearChoices(currentYear).map((y) => opt(y, y)))
    monthSel.replaceChildren(opt('', toolT('— ohne —')), ...MONTHS.map((m) => opt(m, m)))

    const refresh = () => {
      const v = validateFiling(state)
      fileBtn.disabled = !v.ok
      hint.textContent = v.ok ? '' : toolT(v.error)
    }
    search.oninput = fillClients
    descInp.oninput = () => { state.description = descInp.value; refresh() }
    clientSel.onchange = () => { state.clientGuid = clientSel.value; refresh() }
    folderSel.onchange = () => { state.folderId = folderSel.value; state.registerId = ''; fillRegisters(); refresh() }
    registerSel.onchange = () => { state.registerId = registerSel.value; refresh() }
    // an incomplete date is no change for the browser as long as the value stays empty: ask after each key too
    dateInp.onchange = dateInp.onkeyup = dateInp.onblur = () => {
      state.documentDate = dateInp.value; state.dateBad = dateInp.validity.badInput; refresh()
    }
    yearSel.onchange = () => { state.fiscalYear = yearSel.value; refresh() }
    monthSel.onchange = () => { state.fiscalMonth = monthSel.value; refresh() }
    fillClients()   // initial fill (after refresh is defined) — auto-selects a sole client
    fillRegisters()

    const field = (label, control) => el('label', { style: 'display:flex;flex-direction:column;gap:3px;font-size:13px;flex:1' },
      [el('span', { textContent: label }), control])
    const row = (...kids) => el('div', { style: 'display:flex;gap:10px' }, kids)

    const backdrop = el('div', { className: 'pdftool-modal-backdrop',
      style: 'position:fixed;inset:0;background:rgba(0,0,0,.4);display:flex;align-items:center;justify-content:center;z-index:50' })
    const modal = el('div', { role: 'dialog',
      style: 'background:#fff;border-radius:10px;padding:18px;width:460px;max-width:92vw;box-sizing:border-box;max-height:calc(100vh - 24px);overflow:auto;box-shadow:0 12px 40px rgba(0,0,0,.3);display:flex;flex-direction:column;gap:10px' },
      [
        el('h2', { textContent: toolT('Nach DATEV ablegen'), style: 'margin:0 0 4px;font-size:18px' }),
        field(toolT('Mandant'), search), clientSel,
        field(toolT('Bezeichnung'), descInp),
        row(field(toolT('Ordner'), folderSel), field(toolT('Register'), registerSel)),
        row(field(toolT('Belegdatum'), dateInp), field(toolT('Veranlagungsjahr'), yearSel), field(toolT('Veranlagungsmonat'), monthSel)),
        hint,
        el('div', { style: 'display:flex;gap:8px;justify-content:flex-end' }, [fileBtn, cancelBtn]),
      ])
    modal.setAttribute('aria-modal', 'true')  // hyphenated ARIA attr isn't set via Object.assign
    backdrop.append(modal)

    const prev = document.activeElement
    let closed = false
    const close = (result) => {
      if (closed) return            // idempotent: a stray Esc after close must not double-remove
      closed = true
      document.removeEventListener('keydown', onKey)
      if (backdrop.parentNode) backdrop.parentNode.removeChild(backdrop)
      prev?.focus?.()
      resolve(result)
    }
    const onKey = (e) => { if (e.key === 'Escape') close(null) }
    cancelBtn.onclick = () => close(null)
    // not when the press began inside (selecting text and letting go beside the dialog)
    let pressedInside = false
    backdrop.onmousedown = (e) => { pressedInside = e.target !== backdrop }
    // detail > 1: the second click of the double click that opened the dialog
    backdrop.onclick = (e) => { if (e.target === backdrop && !pressedInside && e.detail < 2) close(null) }
    fileBtn.onclick = () => { if (validateFiling(state).ok) close(buildFileOpts(state)) }
    backdrop.addEventListener('keydown', onKey) // shielded: these never reach the document
    document.addEventListener('keydown', onKey) // the focus is outside
    shieldDialog(backdrop, search)
    document.body.append(backdrop)
    search.focus()
  })
}
