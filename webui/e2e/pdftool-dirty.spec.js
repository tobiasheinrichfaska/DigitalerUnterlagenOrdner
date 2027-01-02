// PDF-Tool audit x4: unsaved-edit tracking + close guard feed (PT-2), unedited save is a no-op
// (PT-4), in-flight Save guard + Text tool disabled after a failed load (PT-7), encrypted PDF
// password prompt (PT-1). Stub bridge injected before load; real Chromium + real PDF.js.
import { test, expect } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

test.use({ locale: 'de-DE' })
const HERE = path.dirname(fileURLToPath(import.meta.url))
const RADIO8 = fs.readFileSync(path.join(HERE, 'fixtures', 'radio8.pdf'))
const ENC_B64 = fs.readFileSync(path.join(HERE, 'fixtures', 'enc-form.pdf')).toString('base64')

function installBridge(page, { enc = false, loadFails = false, saveDelay = 0, pdf = '/spike-form.pdf', saveResults = null } = {}) {
  return page.addInitScript(({ enc, encB64, loadFails, saveDelay, pdf, saveResults }) => {
    const calls = []
    window.__calls = calls
    const toB64 = (bytes) => {
      let s = ''
      for (let i = 0; i < bytes.length; i += 1) s += String.fromCharCode(bytes[i])
      return btoa(s)
    }
    window.pywebview = { api: {
      config: () => ({ ok: true, dev: false, default_dpi: 150, startup_kind: 'node', startup_session: 'pt1' }),
      get_pdf_bytes: async () => {
        if (loadFails) return { ok: false, error: 'kaputt' }
        if (enc) return { ok: true, data_b64: encB64 }
        const buf = await (await fetch(pdf)).arrayBuffer()
        return { ok: true, data_b64: toB64(new Uint8Array(buf)) }
      },
      open: () => ({ ok: false }),
      set_dirty: (v) => { calls.push(['set_dirty', v]); return { ok: true } },
      save_node_back: async (s, b64) => {
        calls.push(['save_node_back', s]); window.__lastSaved = b64
        if (saveDelay) await new Promise((r) => setTimeout(r, saveDelay))
        if (saveResults) return saveResults.shift() || { ok: true }
        return { ok: true }
      },
      datev_status: () => ({ ok: true, datev_mode: false, connected: false }),
    } }
  }, { enc, encB64: ENC_B64, loadFails, saveDelay, pdf, saveResults })
}

const names = (page, n) => page.evaluate((n) => window.__calls.filter((c) => c[0] === n).map((c) => c[1]), n)

async function fillField(page, value = 'edited') {
  const field = page.locator('.annotationLayer input').first()
  await expect(field).toBeVisible({ timeout: 20000 })
  await field.fill(value)
  await field.blur()
}

test.describe('PDF-Tool dirty tracking + save', () => {
  test('not dirty on load; a form edit pushes set_dirty(true); save pushes false', async ({ page }) => {
    await installBridge(page)
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    expect(await page.evaluate(() => window.__belegDirty)).toBe(false)
    expect(await names(page, 'set_dirty')).toEqual([])
    await fillField(page)
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true)
    expect(await names(page, 'set_dirty')).toEqual([true])
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    expect(await names(page, 'save_node_back')).toEqual(['pt1'])
    expect(await page.evaluate(() => window.__belegDirty)).toBe(false)
    expect(await names(page, 'set_dirty')).toEqual([true, false])
  })

  test('Ctrl+S saves what is being typed, in a form field and in a note (audit round 80)', async ({ page }) => {
    await installBridge(page)
    await page.goto('/pdf-tool.html')
    const field = page.locator('.annotationLayer input').first()
    await field.click({ timeout: 20000 })
    await page.keyboard.type('Feldwert')
    await page.keyboard.press('Control+s')
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    await expect(field).toBeFocused() // goes on typing where the caret was
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(false)
    await page.locator('#btn-text').click()
    const layer = await page.locator('.annotationEditorLayer').first().boundingBox()
    await page.mouse.click(layer.x + 200, layer.y + 300)
    await page.keyboard.type('Notiztext')
    await page.keyboard.press('Control+s')
    await expect.poll(() => names(page, 'save_node_back')).toEqual(['pt1', 'pt1'])
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(false)
    const saved = Buffer.from(await page.evaluate(() => window.__lastSaved), 'base64').toString('latin1')
    expect(saved).toContain('Feldwert')
    expect(saved).toContain('Notiztext')
    await page.keyboard.type(' weiter!') // the note is still being written, no key deletes it
    await page.keyboard.press('Backspace')
    await expect(page.locator('.freeTextEditor', { hasText: 'Notiztext' })).toHaveText('Notiztext weiter')
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true)
  })

  const openNote = async (page, text) => {
    await page.goto('/pdf-tool.html')
    await page.locator('#btn-text').click({ timeout: 20000 })
    const layer = await page.locator('.annotationEditorLayer').first().boundingBox()
    await page.mouse.click(layer.x + 200, layer.y + 300)
    await page.keyboard.type(text)
    return page.locator('.freeTextEditor')
  }

  test('Ctrl+S with Caps Lock on writes the open note as well (audit round 81)', async ({ page }) => {
    await installBridge(page)
    await openNote(page, 'NOTIZTEXT')
    await page.keyboard.press('Control+S')
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    expect(Buffer.from(await page.evaluate(() => window.__lastSaved), 'base64').toString('latin1')).toContain('NOTIZTEXT')
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(false)
  })

  test('Ctrl+S while a save runs leaves the note open for typing (audit round 81)', async ({ page }) => {
    await installBridge(page, { saveDelay: 400 })
    const note = await openNote(page, 'abc')
    await page.keyboard.press('Control+s')
    await page.keyboard.press('Control+s')
    await page.keyboard.type('def')
    await page.keyboard.press('Backspace')
    await expect(note).toHaveText('abcde')
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    expect(await names(page, 'save_node_back')).toEqual(['pt1'])
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true) // „de“ is not in the file yet
    await page.keyboard.type('f')
    await expect(note).toHaveText('abcdef')
  })

  test('the caret stays where it was on Ctrl+S (audit round 81)', async ({ page }) => {
    await installBridge(page)
    const note = await openNote(page, 'abcdef\nzweite')
    await page.keyboard.press('ArrowUp')
    await page.keyboard.press('Home')
    await page.keyboard.press('ArrowRight')
    await page.keyboard.type('1')
    for (const text of ['2', '3']) { // the second time the lines are other elements than while typing
      await page.keyboard.press('Control+s')
      await page.keyboard.type(text)
    }
    await expect.poll(() => note.evaluate((el) => el.innerText.trim().split(/\n+/))).toEqual(['a123bcdef', 'zweite'])
  })

  test('zooming while a note is being written leaves it open for typing (audit round 100)', async ({ page }) => {
    await installBridge(page)
    const note = await openNote(page, 'Betrag')
    const layer = await page.locator('.annotationEditorLayer').first().boundingBox()
    const zooms = [() => page.keyboard.press('Control++'), () => page.keyboard.press('Control+-'), async () => {
      await page.mouse.move(layer.x + 100, layer.y + 100)
      await page.keyboard.down('Control')
      await page.mouse.wheel(0, -100)
      await page.keyboard.up('Control')
    }]
    for (const [i, zoom] of zooms.entries()) {
      const before = await page.locator('#zoom-label').textContent()
      await zoom()
      await page.keyboard.type(`${i}x`) // at once, and after the page has been drawn anew
      await expect(page.locator('#zoom-label')).not.toHaveText(before)
      await page.waitForTimeout(400)
      await page.keyboard.press('Backspace')
      await page.keyboard.type('.')
    }
    for (const id of ['in', 'out', 'fit']) { // the buttons took the keys away (audit round 101)
      await page.locator(`#btn-zoom-${id}`).click()
      await page.waitForTimeout(400)
      await page.keyboard.type('x')
      await page.keyboard.press('Backspace')
    }
    await expect(note).toHaveText('Betrag0.1.2.')
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    await page.keyboard.type('x')
    await page.keyboard.press('Backspace') // it deleted the whole note
    await expect(note).toHaveText('Betrag0.1.2.')
    await page.getByRole('button', { name: 'Speichern' }).focus()
    await page.keyboard.press('Control++')
    await page.waitForTimeout(400)
    await expect(page.locator('#btn-save')).toBeFocused() // a note no longer written does not take the keys back
  })

  test('zooming while a form field is being filled leaves the keys in it (audit round 101)', async ({ page }) => {
    await installBridge(page)
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    const field = page.locator('.annotationLayer input[type="text"], .annotationLayer textarea').first()
    await field.click()
    await field.evaluate((el) => { window.__left = 0; el.addEventListener('blur', () => { window.__left += 1 }) })
    for (const key of ['Control++', 'Control++', 'Control+-']) {
      await page.keyboard.press(key)
      await page.waitForTimeout(400)
    }
    await page.locator('#btn-zoom-out').click()
    await page.waitForTimeout(400)
    expect(await page.evaluate(() => window.__left)).toBe(0)
    await expect(field).toBeFocused()
  })

  test('the key is ours: the page save of the browser never opens', async ({ page }) => {
    await installBridge(page, { loadFails: true })
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#pdf-status')).toHaveText(/kaputt/, { timeout: 20000 })
    expect(await page.evaluate(() => document.body.dispatchEvent(
      new KeyboardEvent('keydown', { key: 's', ctrlKey: true, bubbles: true, cancelable: true })))).toBe(false)
  })

  test('a Save without edits never reaches save_node_back', async ({ page }) => {
    await installBridge(page)
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Keine Änderungen/)
    expect(await names(page, 'save_node_back')).toEqual([])
  })

  test('triple click on Save saves once (in-flight guard)', async ({ page }) => {
    await installBridge(page, { saveDelay: 400 })
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    await fillField(page)
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true)
    await page.evaluate(() => { const b = document.getElementById('btn-save'); b.click(); b.click(); b.click() })
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    expect(await names(page, 'save_node_back')).toEqual(['pt1'])
  })

  test('R11-2: a PDF with radio buttons opens clean (no dirty, no set_dirty)', async ({ page }) => {
    await installBridge(page, { pdf: '/spike-radio.pdf' })
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    await expect(page.locator('.annotationLayer input[type=radio]').first()).toBeVisible({ timeout: 20000 })
    await page.waitForTimeout(800)
    expect(await page.evaluate(() => window.__belegDirty)).toBe(false)
    expect(await names(page, 'set_dirty')).toEqual([])
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Keine Änderungen/)
    // a real radio change afterwards still counts
    await page.locator('.annotationLayer input[type=radio]').nth(1).check({ force: true })
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true)
  })

  test('R12-5: navigation keys + scrolling to a radio page stay clean; a radio click is dirty', async ({ page }) => {
    await page.route('**/spike-radio8.pdf', (r) => r.fulfill({ body: RADIO8, contentType: 'application/pdf' }))
    await installBridge(page, { pdf: '/spike-radio8.pdf' })
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    await page.mouse.move(400, 300)
    for (const k of ['PageDown', 'ArrowDown', 'ArrowDown', 'PageDown', 'Tab']) await page.keyboard.press(k)
    await page.evaluate(() => {
      const c = document.getElementById('viewerContainer') || document.scrollingElement
      c.scrollTop = 1e7
    })
    await expect(page.locator('.annotationLayer input[type=radio]').first()).toBeVisible({ timeout: 20000 })
    await page.waitForTimeout(800)
    expect(await page.evaluate(() => window.__belegDirty)).toBe(false)
    expect(await names(page, 'set_dirty')).toEqual([])
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Keine Änderungen/)
    await page.locator('.annotationLayer input[type=radio]').nth(1).check({ force: true })
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true)
  })

  test('R11-3: a failed save keeps dirty; the second Save retries and succeeds', async ({ page }) => {
    await installBridge(page, { saveResults: [{ ok: false, error: 'Platte voll' }] })
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    await fillField(page)
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true)
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Platte voll/, { timeout: 20000 })
    expect(await page.evaluate(() => window.__belegDirty)).toBe(true)
    expect(await names(page, 'set_dirty')).toEqual([true])
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    expect(await names(page, 'save_node_back')).toEqual(['pt1', 'pt1'])
    expect(await page.evaluate(() => window.__belegDirty)).toBe(false)
  })

  test('R11-3: a local_error result also keeps dirty', async ({ page }) => {
    await installBridge(page, { saveResults: [{ ok: true, local_error: 'gesperrt' }] })
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    await fillField(page)
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/gesperrt/, { timeout: 20000 })
    expect(await page.evaluate(() => window.__belegDirty)).toBe(true)
  })

  test('R11-3: an edit made while the save is in flight stays dirty', async ({ page }) => {
    await installBridge(page, { saveDelay: 1200 })
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    await fillField(page, 'one')
    await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true)
    await page.locator('#btn-save').click()
    await expect.poll(async () => (await names(page, 'save_node_back')).length).toBe(1)
    await fillField(page, 'two-during-save')
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    expect(await page.evaluate(() => window.__belegDirty)).toBe(true)
  })

  test('after a failed load the Text tool is disabled too', async ({ page }) => {
    await installBridge(page, { loadFails: true })
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#pdf-status')).toHaveText(/Fehler/, { timeout: 20000 })
    await expect(page.locator('#btn-text')).toBeDisabled()
    await expect(page.locator('#btn-save')).toBeDisabled()
  })

  test('whether the Text tool is on shows with high contrast and is told to a screen reader (audit round 74)', async ({ page }) => {
    await page.emulateMedia({ forcedColors: 'active' })
    await installBridge(page)
    await page.goto('/pdf-tool.html')
    const text = page.locator('#btn-text')
    await expect(text).toBeEnabled({ timeout: 20000 })
    for (const [pressed, line] of [['false', 'none'], ['true', 'solid'], ['false', 'none']]) {
      await expect(text).toHaveAttribute('aria-pressed', pressed)
      await page.locator('#page-input').focus() // not the line of the focus
      await expect(text).toHaveCSS('outline-style', line)
      await text.click()
    }
  })
})

// Added objects that already exist (loaded with the document, or already saved in this window):
// PDF.js reports only the FIRST change of its annotation storage, so changing, moving, deleting
// or undoing such an object must be detected from the editor itself.
test.describe('PDF-Tool existing added objects', () => {
  const editor = (page) => page.locator('.freeTextEditor')
  const field = (page) => page.locator('.freeTextEditor [contenteditable]')
  const isDirty = (page) => page.evaluate(() => window.__belegDirty)
  const saves = async (page) => (await names(page, 'save_node_back')).length

  // Opens whatever `doc.body` holds (null = the spike form); save() feeds the saved bytes back.
  async function start(page) {
    const doc = { body: null }
    await page.route('**/note.pdf', async (route) => route.fulfill({
      contentType: 'application/pdf',
      body: doc.body || fs.readFileSync(path.join(HERE, '..', 'public', 'spike-form.pdf')),
    }))
    await installBridge(page, { pdf: '/note.pdf' })
    const open = async () => {
      await page.goto('/pdf-tool.html')
      await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    }
    await open()
    return { doc, open }
  }

  async function save(page, doc) {
    const before = await saves(page)
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    expect(await saves(page)).toBe(before + 1)
    await expect.poll(() => isDirty(page)).toBe(false)
    doc.body = Buffer.from(await page.evaluate(() => window.__lastSaved), 'base64')
  }

  async function addNote(page, text = 'first note') {
    await page.locator('#btn-text').click()
    await page.locator('.annotationEditorLayer').first().click({ position: { x: 200, y: 300 } })
    await expect(field(page)).toBeFocused()
    await page.keyboard.type(text)
    await page.locator('#pdftoolbar').click({ position: { x: 2, y: 2 } }) // blur commits
    await expect.poll(() => isDirty(page)).toBe(true)
  }

  // a document that already contains one saved note, opened afresh with the Text tool on
  async function openWithNote(page) {
    const { doc, open } = await start(page)
    await addNote(page)
    await save(page, doc)
    await open()
    await page.locator('#btn-text').click()
    await expect(editor(page)).toHaveText('first note')
    expect(await isDirty(page)).toBe(false)
    return { doc, open }
  }

  async function retype(page, text) {
    await editor(page).dblclick()
    await expect(field(page)).toBeFocused()
    await page.keyboard.press('Control+a')
    await page.keyboard.type(text)
    await page.locator('#pdftoolbar').click({ position: { x: 2, y: 2 } })
  }

  async function reopened(page, open) {
    await open()
    await page.locator('#btn-text').click()
    await expect(page.locator('.textLayer').first()).toBeVisible()
    await page.waitForTimeout(500)
    return editor(page)
  }

  test('edited text of an existing note is dirty and saved', async ({ page }) => {
    const { doc, open } = await openWithNote(page)
    await retype(page, 'second note')
    await expect.poll(() => isDirty(page)).toBe(true)
    await save(page, doc)
    await expect(await reopened(page, open)).toHaveText(['second note'])
  })

  test('dirty already while an existing note is still being typed in', async ({ page }) => {
    await openWithNote(page)
    await editor(page).dblclick()
    await expect(field(page)).toBeFocused()
    await page.keyboard.type('x')
    await expect.poll(() => isDirty(page)).toBe(true)
    await page.waitForTimeout(300)
    expect(await isDirty(page)).toBe(true)
  })

  test('moving an existing note by drag is dirty and saved', async ({ page }) => {
    const { doc } = await openWithNote(page)
    await editor(page).click()
    await expect(editor(page)).toHaveClass(/selectedEditor/)
    const box = await editor(page).boundingBox()
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
    await page.mouse.down()
    await page.mouse.move(box.x + box.width / 2 + 90, box.y + box.height / 2 + 60, { steps: 8 })
    await page.mouse.up()
    await expect.poll(() => isDirty(page)).toBe(true)
    await save(page, doc)
  })

  test('moving an existing note with the arrow keys is dirty', async ({ page }) => {
    await openWithNote(page)
    await editor(page).click()
    await expect(editor(page)).toHaveClass(/selectedEditor/)
    await page.keyboard.press('ArrowRight')
    await expect.poll(() => isDirty(page)).toBe(true)
  })

  test('deleting an existing note is dirty and saved; undo makes it clean again', async ({ page }) => {
    const { doc, open } = await openWithNote(page)
    await editor(page).click()
    await page.keyboard.press('Delete')
    await expect(editor(page)).toHaveCount(0)
    await expect.poll(() => isDirty(page)).toBe(true)
    await page.keyboard.press('Control+z')
    await expect(editor(page)).toHaveCount(1)
    await expect.poll(() => isDirty(page)).toBe(false)
    await page.keyboard.press('Control+y')
    await expect.poll(() => isDirty(page)).toBe(true)
    await save(page, doc)
    await expect(await reopened(page, open)).toHaveCount(0)
  })

  test('same window after a save: edit, undo and delete of the saved note', async ({ page }) => {
    const { doc, open } = await start(page)
    await addNote(page)
    await save(page, doc)
    // neither zooming nor switching the Text tool off and on is an edit
    await page.locator('#btn-zoom-in').click()
    await page.locator('#btn-text').click()
    await page.locator('#btn-text').click()
    await page.waitForTimeout(300)
    expect(await isDirty(page)).toBe(false)
    await retype(page, 'second note')
    await expect.poll(() => isDirty(page)).toBe(true)
    await save(page, doc)
    await page.keyboard.press('Control+z')
    await expect(editor(page)).toHaveText('first note')
    await expect.poll(() => isDirty(page)).toBe(true)
    await save(page, doc)
    await editor(page).click()
    await page.keyboard.press('Delete')
    await expect.poll(() => isDirty(page)).toBe(true)
    await save(page, doc)
    await expect(await reopened(page, open)).toHaveCount(0)
  })

  test('a form value changed back to the saved one and changed again stays tracked', async ({ page }) => {
    await installBridge(page)
    await page.goto('/pdf-tool.html')
    await expect(page.locator('#btn-save')).toBeEnabled({ timeout: 20000 })
    await fillField(page, 'saved value')
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    await fillField(page, 'other')
    await expect.poll(() => isDirty(page)).toBe(true)
    await fillField(page, 'saved value')
    await expect.poll(() => isDirty(page)).toBe(false)
    await fillField(page, 'third')
    await expect.poll(() => isDirty(page)).toBe(true)
  })
})

test.describe('PDF-Tool encrypted PDF', () => {
  test('asks for the password, retries on a wrong one, then opens', async ({ page }) => {
    await installBridge(page, { enc: true })
    await page.goto('/pdf-tool.html')
    const dlg = page.getByRole('dialog')
    await expect(dlg).toBeVisible({ timeout: 20000 })
    await expect(dlg).toContainText('passwortgeschützt')
    await page.locator('#pw-input').fill('wrong')
    await page.locator('#pw-input').press('Enter')
    await expect(page.locator('#pw-hint')).toContainText('Falsches Passwort', { timeout: 20000 })
    await page.locator('#pw-input').fill('secret')
    await page.locator('#pw-input').press('Enter')
    await expect(dlg).toBeHidden()
    await page.waitForFunction(() => window.__viewerDocReady === true, null, { timeout: 20000 })
    await expect(page.locator('.textLayer')).toContainText('SPIKE-SELECTABLE-TEXT', { timeout: 20000 })
    expect(await page.evaluate(() => JSON.stringify(window.__calls))).not.toContain('secret')
  })

  test('cancel closes the load with a clear message', async ({ page }) => {
    await installBridge(page, { enc: true })
    await page.goto('/pdf-tool.html')
    await expect(page.getByRole('dialog')).toBeVisible({ timeout: 20000 })
    await page.getByRole('button', { name: 'Abbrechen' }).click()
    await expect(page.locator('#pdf-status')).toContainText('Passwort-Eingabe abgebrochen', { timeout: 20000 })
    await expect(page.locator('#btn-text')).toBeDisabled()
    await expect(page.locator('#btn-save')).toBeDisabled()
  })

  test('saving an edited encrypted PDF (recorded for the audit log)', async ({ page }) => {
    await installBridge(page, { enc: true })
    await page.goto('/pdf-tool.html')
    await page.locator('#pw-input').fill('secret')
    await page.locator('#pw-input').press('Enter')
    await fillField(page)
    await page.locator('#btn-save').click()
    await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/, { timeout: 20000 })
    const b64 = await page.evaluate(() => window.__lastSaved)
    if (process.env.PT_DUMP) fs.writeFileSync(process.env.PT_DUMP, Buffer.from(b64, 'base64'))
    expect(b64.length).toBeGreaterThan(100)
  })
})
