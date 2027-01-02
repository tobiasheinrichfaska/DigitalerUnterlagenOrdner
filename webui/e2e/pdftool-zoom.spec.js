// PDF-Tool zoom + page navigation (real Chromium + real PDF.js): buttons, Ctrl+wheel, fit-width,
// PgUp/PgDn, page jump box. The text/form layers are scaled by PDF.js itself; the dirty state must
// stay untouched by all of it.
import { test, expect } from '@playwright/test'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

test.use({ locale: 'de-DE' })
const HERE = path.dirname(fileURLToPath(import.meta.url))
const RADIO8_B64 = fs.readFileSync(path.join(HERE, 'fixtures', 'radio8.pdf')).toString('base64')

test.beforeEach(async ({ page }) => {
  await page.addInitScript((b64) => {
    window.__calls = []
    window.pywebview = { api: {
      config: () => ({ ok: true, dev: false, default_dpi: 150, startup_kind: 'node', startup_session: 'pz1' }),
      get_pdf_bytes: async () => ({ ok: true, data_b64: b64 }),
      open: () => ({ ok: false }),
      set_dirty: (v) => { window.__calls.push(['set_dirty', v]); return { ok: true } },
      datev_status: () => ({ ok: true, datev_mode: false, connected: false }),
    } }
  }, RADIO8_B64)
  await page.goto('/pdf-tool.html')
  await page.waitForFunction(() => window.__viewerDocReady === true, null, { timeout: 30000 })
  await expect(page.locator('#page-total')).not.toHaveText('/ 0')
  await page.waitForFunction(() => window.__viewerScaleReady === true)   // PDF.js applied its initial scale
})

test('zoom buttons change the scale label and the page width; fit-width fills the window', async ({ page }) => {
  const label = page.locator('#zoom-label')
  const width = () => page.locator('.page').first().evaluate((n) => n.getBoundingClientRect().width)
  await expect(label).toHaveText('100 %')
  const w100 = await width()
  await page.click('#btn-zoom-in')
  await expect(label).toHaveText('125 %')
  expect(await width()).toBeGreaterThan(w100)
  await page.click('#btn-zoom-out'); await page.click('#btn-zoom-out')
  await expect(label).toHaveText('75 %')
  await page.click('#btn-zoom-fit')
  const cw = await page.locator('#viewerContainer').evaluate((n) => n.clientWidth)
  const wf = await width()
  expect(wf).toBeGreaterThan(cw - 60)
  expect(wf).toBeLessThanOrEqual(cw)
})

test('Ctrl+wheel zooms, a plain wheel does not', async ({ page }) => {
  const label = page.locator('#zoom-label')
  const box = await page.locator('#viewerContainer').boundingBox()
  await page.mouse.move(box.x + box.width / 2, box.y + 200)
  await page.keyboard.down('Control')
  await page.mouse.wheel(0, -300)
  await page.keyboard.up('Control')
  await expect(label).not.toHaveText('100 %')
  const after = await label.textContent()
  expect(parseInt(after, 10)).toBeGreaterThan(100)
  await page.mouse.wheel(0, 200)   // plain wheel scrolls, label unchanged
  await expect(label).toHaveText(after)
})

test('the place under the pointer stays there while zooming with the wheel', async ({ page }) => {
  const view = await page.locator('#viewerContainer').boundingBox()
  await page.locator('#viewerContainer').evaluate((n) => { n.scrollTop = 200 })
  const y = view.y + 200
  const place = () => page.locator('.page').first().evaluate((n, at) => {
    const box = n.getBoundingClientRect()
    return (at - box.top) / box.height
  }, y)
  await page.mouse.move(view.x + view.width / 2, y)
  const before = await place()
  await page.keyboard.down('Control')
  for (let i = 0; i < 4; i += 1) { await page.mouse.wheel(0, -300); await page.waitForTimeout(50) }
  await page.keyboard.up('Control')
  await expect(page.locator('#zoom-label')).not.toHaveText('100 %')
  await expect.poll(async () => Math.abs(await place() - before)).toBeLessThan(0.015)
})

test('PgDn on the last page goes on to its end, not back to its top (audit round 76)', async ({ page }) => {
  const input = page.locator('#page-input')
  const total = Number((await page.locator('#page-total').textContent()).replace(/\D/g, ''))
  await page.click('#btn-zoom-in'); await page.click('#btn-zoom-in'); await page.click('#btn-zoom-in')
  await input.fill(String(total)); await input.press('Enter')
  await expect(input).toHaveValue(String(total))
  const box = page.locator('#viewerContainer')
  await box.click({ position: { x: 5, y: 5 } })
  const rest = () => box.evaluate((n) => n.scrollHeight - n.clientHeight - n.scrollTop)
  expect(await rest()).toBeGreaterThan(100)
  for (let i = 0; i < 6; i++) await page.keyboard.press('PageDown')
  await expect.poll(rest).toBeLessThan(2)
  await expect(input).toHaveValue(String(total))
})

test('PgDn/PgUp and the jump box navigate pages; zooming never marks the document dirty', async ({ page }) => {
  const input = page.locator('#page-input')
  await expect(input).toHaveValue('1')
  await page.locator('#viewerContainer').click({ position: { x: 5, y: 5 } })
  for (const held of ['Shift', 'Control', 'Alt']) await page.keyboard.press(`${held}+PageDown`) // not ours
  await page.keyboard.press('PageDown')
  await expect(input).toHaveValue('2')
  await page.keyboard.press('PageUp')
  await expect(input).toHaveValue('1')
  await input.fill('3'); await input.press('Enter')
  await expect(input).toHaveValue('3')
  await page.click('#btn-page-next')
  await expect(input).toHaveValue('4')
  await page.click('#btn-zoom-in')
  expect(await page.evaluate(() => window.__belegDirty)).toBe(false)
  expect(await page.evaluate(() => window.__calls.filter((c) => c[0] === 'set_dirty' && c[1] === true).length)).toBe(0)
})
