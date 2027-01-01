// The DATEV filing dialog in a real browser (audit round 35): which client is marked, and a text
// selection that ends beside the dialog. jsdom has neither listbox clicks nor drags.
import { test, expect } from '@playwright/test'
import { installBridge } from './bridge.js'

test.use({ locale: 'de-DE' })

const CLIENTS = ['Adler', 'Baum', 'Clas', 'Zorn'].map((name, i) => ({ guid: `g-${name}`, number: `${i + 1}`, name }))
const MANY = Array.from({ length: 400 }, (_, i) => ({ guid: `g-${i}`, number: `${10000 + i}`, name: `Firma ${i}` }))

async function openOrganizer(page, clients = CLIENTS) {
  await installBridge(page)
  await page.addInitScript((clients) => {
    const api = window.pywebview.api
    const extra = {
      datev_status: () => ({ ok: true, datev_mode: true, connected: true }),
      datev_clients: () => ({ ok: true, clients }), datev_placements: () => ({ ok: true, folders: [] }),
    }
    window.pywebview.api = new Proxy({}, { get: (_t, p) => (typeof p === 'string' && extra[p] ? async (...a) => extra[p](...a) : api[p]) })
  }, clients)
  await page.goto('/')
  await page.getByRole('button', { name: /DATEV ablegen/ }).click()
  return page.locator('.datev-file-dialog')
}

async function openPdfTool(page, clients = CLIENTS) {
  await page.addInitScript((clients) => {
    window.pywebview = { api: {
      config: () => ({ ok: true, dev: false, default_dpi: 150, startup_kind: 'pdf', startup_path: 'C:/x.pdf' }),
      open: () => ({ ok: true, session: 's1', datev: { connected: false, source_name: 'x.pdf' } }),
      get_pdf_bytes: async () => {
        const bytes = new Uint8Array(await (await fetch('/spike-form.pdf')).arrayBuffer())
        let s = ''
        for (const c of bytes) s += String.fromCharCode(c)
        return { ok: true, data_b64: btoa(s) }
      },
      datev_status: () => ({ ok: true, datev_mode: true, connected: true }),
      datev_clients: () => ({ ok: true, clients }), datev_placements: () => ({ ok: true, folders: [] }),
    } }
  }, clients)
  await page.goto('/pdf-tool.html')
  await page.locator('#btn-datev').click()
  return page.locator('.pdftool-modal-backdrop [role=dialog]')
}

for (const [name, open] of [['organizer', openOrganizer], ['PDF tool', openPdfTool]]) {
  test.describe(name, () => {
    test('no client is marked until one is chosen, and the first one can be clicked', async ({ page }) => {
      const dialog = await open(page)
      const list = dialog.getByRole('listbox', { name: 'Mandant' })
      const file = dialog.getByRole('button', { name: 'Ablegen', exact: true })
      await dialog.getByRole('textbox', { name: 'Bezeichnung' }).fill('Beleg')
      expect(await list.evaluate((e) => e.selectedIndex)).toBe(-1)
      await expect(file).toBeDisabled()
      await list.click({ position: { x: 30, y: 10 } })
      await expect(list).toHaveValue('g-Adler')
      await expect(file).toBeEnabled()
    })

    test('the marked client is always the one that is filed to', async ({ page }) => {
      const dialog = await open(page)
      const list = dialog.getByRole('listbox', { name: 'Mandant' })
      const file = dialog.getByRole('button', { name: 'Ablegen', exact: true })
      const search = dialog.getByRole('searchbox')
      await dialog.getByRole('textbox', { name: 'Bezeichnung' }).fill('Beleg')
      for (const text of ['zorn', '', 'a', '']) {
        await search.fill(text)
        const marked = await list.evaluate((e) => e.selectedIndex >= 0)
        expect(await file.isEnabled(), `search „${text}“`).toBe(marked)
      }
    })

    test('a client that stays chosen is scrolled into the refilled list (audit round 80)', async ({ page }) => {
      const dialog = await open(page, MANY)
      const list = dialog.getByRole('listbox', { name: 'Mandant' })
      const shown = () => list.evaluate((e) => {
        const box = e.getBoundingClientRect()
        const row = e.options[e.selectedIndex].getBoundingClientRect()
        return row.top >= box.top && row.bottom <= box.bottom
      })
      await dialog.getByRole('searchbox').fill('Firma 250')
      await dialog.getByRole('searchbox').fill('')
      await expect(list).toHaveValue('g-250')
      expect(await shown()).toBe(true)
      await list.evaluate((e) => { e.scrollTop = 0 }) // looking around in the list: typing elsewhere leaves it there
      await dialog.getByRole('textbox', { name: 'Bezeichnung' }).fill('Beleg')
      expect(await list.evaluate((e) => e.scrollTop)).toBe(0)
    })

    test('the buttons are reachable in a low window (audit round 80)', async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 300 })
      const dialog = await open(page)
      const cancel = dialog.getByRole('button', { name: 'Abbrechen' })
      expect((await dialog.getByRole('listbox', { name: 'Mandant' }).boundingBox()).height).toBeGreaterThan(80)
      await cancel.scrollIntoViewIfNeeded()
      await expect(cancel).toBeInViewport({ ratio: 0.9 })
      await cancel.click()
      await expect(dialog).toHaveCount(0)
    })

    test('a date that is incomplete or impossible is refused, not left out (audit round 79)', async ({ page }) => {
      const dialog = await open(page)
      const file = dialog.getByRole('button', { name: 'Ablegen', exact: true })
      const date = dialog.getByLabel('Belegdatum')
      const hint = dialog.getByText('Bitte ein gültiges Belegdatum wählen.')
      await dialog.getByRole('searchbox').fill('zorn')
      await dialog.getByRole('textbox', { name: 'Bezeichnung' }).fill('Beleg')
      await expect(file).toBeEnabled()
      const first = async () => { // the caret at the first part of the date
        await dialog.getByRole('textbox', { name: 'Bezeichnung' }).focus()
        await date.focus()
      }
      for (const [typed, good] of [['14', false], ['14032025', true], ['31022025', false], ['14032025', true]]) {
        await first()
        await page.keyboard.type(typed)
        if (good) await expect(file).toBeEnabled()
        else await expect(file).toBeDisabled()
        await expect(hint).toHaveCount(good ? 0 : 1)
      }
      for (let i = 0; i < 3; i += 1) { await page.keyboard.press('Backspace'); await page.keyboard.press('ArrowLeft') }
      await expect(date).toHaveValue('') // emptied again: filed without a date
      await expect(file).toBeEnabled()
    })

    test('selecting text and letting go beside the dialog keeps it open', async ({ page }) => {
      const dialog = await open(page)
      const field = dialog.getByRole('textbox', { name: 'Bezeichnung' })
      await field.fill('Ein langer Name')
      const f = await field.boundingBox()
      const d = await dialog.boundingBox()
      await page.mouse.move(f.x + 100, f.y + f.height / 2)
      await page.mouse.down()
      await page.mouse.move(d.x - 20, f.y + f.height / 2, { steps: 5 })
      await page.mouse.up()
      await expect(field).toHaveValue('Ein langer Name')
      await page.mouse.click(d.x - 20, f.y) // a real click beside it still closes
      await expect(dialog).toHaveCount(0)
    })
  })
}

// Audit 44: with the text tool on, PDF.js takes Backspace, Ctrl+X, Ctrl+V … from the whole window. In the
// dialog that deleted the note behind it, and DATEV got the document without it.
test('PDF tool: keys typed in the dialog never reach the note behind it', async ({ page }) => {
  let dialog = await openPdfTool(page)
  await dialog.getByRole('button', { name: 'Abbrechen' }).click()
  await page.locator('#btn-text').click()
  const layer = await page.locator('.annotationEditorLayer').first().boundingBox()
  await page.mouse.click(layer.x + 200, layer.y + 200)
  await page.keyboard.type('Wichtige Notiz')
  const note = page.locator('.freeTextEditor', { hasText: 'Wichtige Notiz' })
  await expect(note).toHaveCount(1)
  await page.locator('#btn-datev').click()
  dialog = page.locator('.pdftool-modal-backdrop [role=dialog]')
  const search = dialog.getByRole('searchbox')
  await expect(search).toBeFocused()
  await page.keyboard.type('Zornx')
  await page.keyboard.press('Backspace')
  await expect(search).toHaveValue('Zorn')
  await expect(note).toHaveCount(1)
  await page.keyboard.press('Control+a')
  await page.keyboard.press('Control+x')
  await expect(search).toHaveValue('')
  await page.keyboard.press('Control+v')
  await expect(search).toHaveValue('Zorn')
  await dialog.getByRole('listbox', { name: 'Mandant' }).focus()
  await page.keyboard.press('Delete')
  await dialog.locator('h2').click() // no field has the focus now
  await page.keyboard.press('Backspace')
  await expect(note).toHaveCount(1)
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  // the page number in the toolbar is a text field as well
  await page.locator('#page-input').focus()
  await page.keyboard.press('Control+a')
  await page.keyboard.press('Control+x')
  await expect(page.locator('#page-input')).toHaveValue('')
  await expect(note).toHaveCount(1)
})

test('PDF tool: Tab stays inside the filing dialog', async ({ page }) => {
  const dialog = await openPdfTool(page)
  const inside = () => dialog.evaluate((d) => d.contains(document.activeElement))
  await expect(dialog.getByRole('searchbox')).toBeFocused()
  await page.keyboard.press('Shift+Tab')
  expect(await inside()).toBe(true)
  await expect(dialog.getByRole('searchbox')).not.toBeFocused()
  for (let i = 0; i < 16; i++) {
    await page.keyboard.press('Tab')
    expect(await inside(), `Tab ${i + 1}`).toBe(true)
  }
})

test('PDF tool: Backspace in a multi-line form field spares the note', async ({ page }) => {
  // the fixture's text field, made multi-line in place (same length, so the file stays intact)
  await page.route('**/spike-form.pdf', async (route) => {
    const resp = await route.fetch()
    const text = (await resp.body()).toString('latin1')
    const multi = text.replace(/\/DV \(\) (\/F 4 \/FT \/Tx\s+)\/Ff 0 /, '$1/Ff 4096     ')
    expect(multi).not.toBe(text)
    expect(multi.length).toBe(text.length)
    await route.fulfill({ response: resp, body: Buffer.from(multi, 'latin1') })
  })
  const dialog = await openPdfTool(page)
  await dialog.getByRole('button', { name: 'Abbrechen' }).click()
  const field = page.locator('.annotationLayer textarea').first()
  await expect(field).toBeAttached()
  await page.locator('#btn-text').click()
  const layer = await page.locator('.annotationEditorLayer').first().boundingBox()
  await page.mouse.click(layer.x + 200, layer.y + 300)
  await page.keyboard.type('Wichtige Notiz')
  await page.keyboard.press('Escape') // the note is selected now
  await expect(async () => { // PDF.js focuses the note once more some 20 ms later: no user is that fast
    await field.focus()
    await page.waitForTimeout(60)
    await expect(field).toBeFocused({ timeout: 1 })
  }).toPass()
  await page.keyboard.press('Control+a')
  await page.keyboard.type('Abx')
  await page.keyboard.press('Backspace')
  await expect(field).toHaveValue('Ab')
  await expect(page.locator('.freeTextEditor', { hasText: 'Wichtige Notiz' })).toHaveCount(1)
  await page.keyboard.press('Control+a')
  await page.keyboard.press('Control+x')
  await expect(field).toHaveValue('')
  await expect(page.locator('.freeTextEditor', { hasText: 'Wichtige Notiz' })).toHaveCount(1)
})
