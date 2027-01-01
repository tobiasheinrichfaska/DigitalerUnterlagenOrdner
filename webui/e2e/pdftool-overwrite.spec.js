// PDF-Tool on a directly opened .pdf („Öffnen mit“): „Speichern“ replaces the original only after
// the dialog. Stub bridge; the decision itself lives in core/save_policy.py.
import { test, expect } from '@playwright/test'

test.use({ locale: 'de-DE' })

function installBridge(page) {
  return page.addInitScript(() => {
    const calls = []
    window.__calls = calls
    const toB64 = (bytes) => {
      let s = ''
      for (let i = 0; i < bytes.length; i += 1) s += String.fromCharCode(bytes[i])
      return btoa(s)
    }
    window.pywebview = { api: {
      config: () => ({ ok: true, dev: false, default_dpi: 150, startup_kind: 'pdf', startup_path: 'C:\\x\\scan.pdf' }),
      open: () => ({ ok: true, session: 'pt1' }),
      get_pdf_bytes: async () => {
        const buf = await (await fetch('/spike-form.pdf')).arrayBuffer()
        return { ok: true, data_b64: toB64(new Uint8Array(buf)) }
      },
      set_dirty: () => ({ ok: true }),
      save_node_back: () => ({ ok: false }),
      save_pdf_bytes: () => {
        calls.push('save_pdf_bytes')
        return { ok: false, code: 'confirm_overwrite', path: 'C:\\x\\scan.pdf', name: 'scan.pdf', backup: 'scan.pdf.original.bak' }
      },
      overwrite_original_pdf: (s, path) => {
        calls.push(`overwrite ${path}`)
        return { ok: true, local_saved: path, local_error: null }
      },
      save_pdf_as: () => ({ ok: false, error: 'cancelled' }),
      datev_status: () => ({ ok: true, datev_mode: false, connected: false }),
    } }
  })
}

async function editAndSave(page) {
  await installBridge(page)
  await page.goto('/pdf-tool.html')
  const field = page.locator('.annotationLayer input').first()
  await expect(field).toBeVisible({ timeout: 20000 })
  await field.fill('edited')
  await field.blur()
  await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true)
  await page.locator('#btn-save').click()
  await expect(page.getByRole('dialog', { name: 'Originaldatei überschreiben?' })).toBeVisible()
}

test('confirming overwrites the original and marks the document saved', async ({ page }) => {
  await editAndSave(page)
  await expect(page.getByRole('dialog')).toContainText('scan.pdf.original.bak')
  await page.getByRole('button', { name: 'Überschreiben' }).click()
  await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/)
  expect(await page.evaluate(() => window.__calls)).toEqual(['save_pdf_bytes', 'overwrite C:\\x\\scan.pdf'])
  expect(await page.evaluate(() => window.__belegDirty)).toBe(false)
})

test('cancelling writes nothing and keeps the document dirty', async ({ page }) => {
  await editAndSave(page)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(await page.evaluate(() => window.__calls)).toEqual(['save_pdf_bytes'])
  expect(await page.evaluate(() => window.__belegDirty)).toBe(true)
})

test('a file opened with damage says so and is saved under a new name (audit round 47)', async ({ page }) => {
  await installBridge(page)
  await page.addInitScript(() => {
    const { api } = window.pywebview
    api.open = () => ({ ok: true, session: 'pt1', warning: 'scan.pdf: In der Datei beschädigte Seiten fehlen (Anzahl: 1)' })
    api.save_pdf_bytes = () => ({ ok: false, code: 'no_path', error: 'Kein lokaler Speicherort gebunden.' })
    api.save_pdf_as = () => {
      window.__calls.push('save_pdf_as')
      return { ok: true, path: 'C:\\x\\neu.pdf', local_saved: 'C:\\x\\neu.pdf', local_error: null }
    }
  })
  await page.goto('/pdf-tool.html')
  const field = page.locator('.annotationLayer input').first()
  await expect(field).toBeVisible({ timeout: 20000 })
  await expect(page.locator('#pdf-status')).toHaveText(/beschädigte Seiten fehlen \(Anzahl: 1\)/)
  await field.fill('edited')
  await field.blur()
  await expect.poll(() => page.evaluate(() => window.__belegDirty)).toBe(true)
  await page.locator('#btn-save').click()
  await expect(page.locator('#pdf-status')).toHaveText(/Gespeichert/)
  expect(await page.evaluate(() => window.__calls)).toEqual(['save_pdf_as'])
  expect(await page.evaluate(() => window.__belegDirty)).toBe(false)
})

test('the repaired version of a damaged file can be saved without editing it first (audit round 48)', async ({ page }) => {
  await installBridge(page)
  await page.addInitScript(() => {
    const { api } = window.pywebview
    localStorage.setItem('beleg.lang', 'en-US')
    api.set_language = (lang) => { window.__calls.push(`set_language ${lang}`); return { ok: true } }
    api.open = () => ({ ok: true, session: 'pt1', warning: 'scan.pdf: In der Datei beschädigte Seiten fehlen (Anzahl: 1)' })
    api.save_pdf_bytes = () => ({ ok: false, code: 'no_path', error: 'Kein lokaler Speicherort gebunden.' })
    let answers = [{ ok: false, error: 'cancelled' }, { ok: true, local_saved: 'C:\\x\\neu.pdf', local_error: null }]
    api.save_pdf_as = () => { window.__calls.push('save_pdf_as'); return answers.shift() }
  })
  await page.goto('/pdf-tool.html')
  await expect(page.locator('#pdf-status')).toHaveText(/Anzahl: 1|count: 1/, { timeout: 20000 })
  const warned = await page.locator('#pdf-status').textContent()
  await page.locator('#btn-save').click()
  await expect(page.locator('#pdf-status')).toHaveText(warned) // cancelled: the warning still applies
  await page.locator('#btn-save').click()
  await expect(page.locator('#pdf-status')).toHaveText(/neu\.pdf/)
  await page.locator('#btn-save').click() // saved: nothing left to do
  await expect(page.locator('#pdf-status')).toHaveText('No changes to save.')
  // the window's own system dialogs follow the language of the page
  expect(await page.evaluate(() => window.__calls)).toEqual(['set_language en-US', 'save_pdf_as', 'save_pdf_as'])
})

// Audit round 76: PDF.js lifts the chosen note to z-index 100000, so it lay over the buttons of the dialog.
test('a note in the middle of the page never covers the dialog', async ({ page }) => {
  await installBridge(page)
  await page.goto('/pdf-tool.html')
  await page.locator('#btn-text').click({ timeout: 20000 })
  await expect(page.locator('.annotationEditorLayer.freetextEditing')).toBeVisible() // a click before that makes no note
  const view = page.viewportSize()
  await page.mouse.click(view.width / 2 - 150, view.height / 2 + 10)
  await page.keyboard.type('Eine lange Notiz quer über die Mitte\nmit einer zweiten Zeile\nund einer dritten')
  await page.locator('#btn-save').click()
  const dialog = page.getByRole('dialog', { name: 'Originaldatei überschreiben?' })
  await expect(dialog).toBeVisible()
  const [d, n] = [await dialog.boundingBox(), await page.locator('.freeTextEditor').boundingBox()]
  expect(n.x < d.x + d.width && n.x + n.width > d.x && n.y < d.y + d.height && n.y + n.height > d.y).toBe(true)
  const covered = await dialog.evaluate((el) => {
    const r = el.getBoundingClientRect()
    for (let x = r.left + 2; x < r.right; x += 7) for (let y = r.top + 2; y < r.bottom; y += 7) if (document.elementFromPoint(x, y).closest('#viewerContainer')) return true
    return false
  })
  expect(covered).toBe(false)
})

// Audit round 81: the dialog took the note's caret for good; the next Backspace deleted the whole note.
for (const [answer, calls] of [['Überschreiben', 2], ['Abbrechen', 1]]) {
  test(`after Ctrl+S and „${answer}“ the note goes on being written`, async ({ page }) => {
    await installBridge(page)
    await page.goto('/pdf-tool.html')
    await page.locator('#btn-text').click({ timeout: 20000 })
    const layer = await page.locator('.annotationEditorLayer.freetextEditing').first().boundingBox()
    await page.mouse.click(layer.x + 200, layer.y + 200)
    await page.keyboard.type('ac')
    await page.keyboard.press('ArrowLeft')
    await page.keyboard.press('Control+s')
    await page.getByRole('button', { name: answer }).click()
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await page.keyboard.type('bx')
    await page.keyboard.press('Backspace')
    await expect(page.locator('.freeTextEditor')).toHaveText('abc')
    expect(await page.evaluate(() => window.__calls.length)).toBe(calls)
  })
}

// Audit round 82: PDF.js took the focus back into the note, behind the open dialog.
test('after Ctrl+S in a note the keys work in the dialog, not behind it', async ({ page }) => {
  await installBridge(page)
  await page.goto('/pdf-tool.html')
  await page.locator('#btn-text').click({ timeout: 20000 })
  const layer = await page.locator('.annotationEditorLayer.freetextEditing').first().boundingBox()
  await page.mouse.click(layer.x + 200, layer.y + 200)
  await page.keyboard.type('abc')
  await page.keyboard.press('Control+s')
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await page.waitForTimeout(300)
  await expect(page.getByRole('button', { name: 'Speichern unter…' })).toBeFocused()
  await page.keyboard.press('Backspace')
  await page.keyboard.press('Tab')
  await expect(page.getByRole('button', { name: 'Überschreiben' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(page.locator('.freeTextEditor')).toHaveText('abc')
})

test('no key typed in the dialog reaches the document', async ({ page }) => {
  await editAndSave(page)
  await page.evaluate(() => {
    window.__keys = []
    window.addEventListener('keydown', (e) => window.__keys.push(e.key))
  })
  await page.keyboard.press('x')
  expect(await page.evaluate(() => window.__keys)).toEqual([])
})
