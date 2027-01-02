// SPIKE proof (step 1 of the two-surface design, docs/pdf-tool.md):
// the PDF-Tool surface renders a SELECTABLE text layer and an INTERACTIVE AcroForm
// field in real Chromium (the same engine as the pywebview WebView2 host). If this
// passes, the rich-interaction features the raster organizer can't do are confirmed
// feasible in this app's runtime.
import { test, expect } from '@playwright/test'

test.describe('PDF-Tool surface (spike)', () => {
  test('renders a selectable text layer and a fillable AcroForm field', async ({ page }) => {
    const errors = []
    page.on('pageerror', (e) => errors.push(String(e)))
    await page.goto('/pdf-tool.html')

    // 1) Text layer renders with the sample's known text.
    const textLayer = page.locator('.textLayer')
    await expect(textLayer).toContainText('SPIKE-SELECTABLE-TEXT', { timeout: 20000 })

    // 2) Selection works: triple-click the line, read the live DOM selection.
    await page.locator('.textLayer span', { hasText: 'SPIKE' }).first().click({ clickCount: 3 })
    const selected = await page.evaluate(() => window.getSelection().toString())
    expect(selected).toContain('SPIKE-SELECTABLE-TEXT')

    // 3) AcroForm field renders as an interactive input and accepts a value.
    const field = page.locator('.annotationLayer input').first()
    await expect(field).toBeVisible({ timeout: 20000 })
    await field.fill('filled-by-spike')
    await expect(field).toHaveValue('filled-by-spike')

    expect(errors, `page errors: ${errors.join('; ')}`).toEqual([])
  })
})

// H2 (audit 2026-11-03): a link inside an untrusted PDF must NOT navigate the
// bridged window (pywebview re-injects the full JS API into whatever loads there).
// With externalLinkTarget=BLANK, pdf.js renders the annotation as target="_blank",
// which pywebview routes to the SYSTEM browser instead of the app window.
test.describe('PDF-Tool external links', () => {
  test('an external link annotation targets _blank, never the app window', async ({ page }) => {
    await page.goto('/pdf-tool.html?file=/spike-link.pdf')
    const link = page.locator('.annotationLayer a[href="https://example.com/"]').first()
    await expect(link).toBeVisible({ timeout: 20000 })
    await expect(link).toHaveAttribute('target', '_blank')
    await expect(link).toHaveAttribute('rel', /noopener/)
  })
})

test('„✎ Text“ waits until the document can take text (audit round 53)', async ({ page }) => {
  let release
  const held = new Promise((r) => { release = r })
  await page.route((url) => url.pathname === '/spike-link.pdf', async (route) => { await held; await route.continue() })
  await page.goto('/pdf-tool.html?file=/spike-link.pdf')
  const button = page.locator('#btn-text')
  await expect(button).toBeDisabled()
  release()
  await expect(button).toBeEnabled({ timeout: 20000 })
  await button.click()
  await page.locator('.annotationEditorLayer.freetextEditing').first().click({ position: { x: 200, y: 300 } })
  await expect(page.locator('.freeTextEditor')).toHaveCount(1)
})

/** A PDF written by hand; PDF.js rebuilds the missing table of objects. */
const onePage = (page, content, image) => Buffer.concat([
  `%PDF-1.7\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/Contents 4 0 R/Resources<</XObject<</I 5 0 R>>>>${page}>>endobj
4 0 obj<</Length ${content.length}>>stream\n${content}\nendstream endobj
5 0 obj<</Type/XObject/Subtype/Image/Width 16/Height 16/ColorSpace/DeviceGray/BitsPerComponent 8/Filter/JPXDecode/Length ${image.length}>>stream\n`,
  image, '\nendstream endobj\ntrailer<</Root 1 0 R>>\n%%EOF',
].map((part) => Buffer.from(part)))
// 16 x 16 points of grey 60, packed as JPEG 2000
const SCAN = Buffer.from('AAAADGpQICANCocKAAAAFGZ0eXBqcDIgAAAAAGpwMiAAAAAtanAyaAAAABZpaGRyAAAAEAAAABAAAQcHAAAAAAAPY29scgEAAAAAABEAAACVanAyY/9P/1EAKQAAAAAAEAAAABAAAAAAAAAAAAAAABAAAAAQAAAAAAAAAAAAAQcBAf9SAAwAAAABAAQEBAAB/1wAEEBASEhQSEhQSEhQSEhQ/2QAJQABQ3JlYXRlZCBieSBPcGVuSlBFRyB2ZXJzaW9uIDIuNS40/5AACgAAAAAAFwAB/5PPtAgHL4CAgID/2Q==', 'base64')

/** Opens `pdf` as an entry of the organizer; what is saved lands in window.__saved. */
async function openEntry(page, pdf) {
  await page.addInitScript((data_b64) => {
    window.pywebview = { api: {
      config: () => ({ ok: true, startup_kind: 'node', startup_session: 's1' }),
      open: () => ({ ok: false }),
      get_pdf_bytes: () => ({ ok: true, name: 'Plan', data_b64 }),
      datev_status: () => ({ ok: true, datev_mode: false }),
      set_dirty: () => ({ ok: true }),
      save_node_back: (_, saved) => { window.__saved = atob(saved); return { ok: true } },
    } }
  }, pdf.toString('base64'))
  await page.goto('/pdf-tool.html')
  await expect(page.locator('#btn-text')).toBeEnabled({ timeout: 20000 })
}

test('a scan packed as JPEG 2000 is shown, not a blank page (audit round 85)', async ({ page }) => {
  await openEntry(page, onePage('/MediaBox[0 0 300 400]', 'q 300 0 0 400 0 0 cm /I Do Q', SCAN))
  await expect.poll(() => page.evaluate(() => {
    const canvas = document.querySelector('.page canvas')
    return canvas && canvas.getContext('2d').getImageData(canvas.width / 2, canvas.height / 2, 1, 1).data[0]
  }), { timeout: 20000 }).toBe(60)
})

for (const unit of [1, 2]) {
  test(`a note stands where the user clicked (UserUnit ${unit}, audit round 85)`, async ({ page }) => {
    await openEntry(page, onePage(`/MediaBox[0 0 400 300]/UserUnit ${unit}`, '', SCAN))
    await page.locator('#btn-text').click()
    await expect(page.locator('.annotationEditorLayer.freetextEditing')).toBeVisible()
    const sheet = await page.locator('.page').boundingBox()
    const at = { x: sheet.x + sheet.width * 0.6, y: sheet.y + sheet.height * 0.3 }
    await page.mouse.click(at.x, at.y)
    await page.keyboard.type('BEZAHLT')
    const note = await page.locator('.freeTextEditor').boundingBox()
    expect(Math.abs(note.x - at.x)).toBeLessThan(15)
    expect(Math.abs(note.y + note.height / 2 - at.y)).toBeLessThan(15)
    await page.locator('#btn-save').click()
    await expect.poll(() => page.evaluate(() => !!window.__saved)).toBe(true)
    const [left, bottom, , top] = await page.evaluate(() => window.__saved.match(/\/Subtype \/FreeText[^]*?\/Rect \[([^\]]+)\]/)[1].split(' ').map(Number))
    expect(Math.abs(left - 240)).toBeLessThan(15) // in the units of the page
    expect(Math.abs((bottom + top) / 2 - 210)).toBeLessThan(15)
  })
}

test('fit-width fits the page one is on, not the first one (audit round 97)', async ({ page }) => {
  await openEntry(page, Buffer.from(`%PDF-1.7\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/Resources<<>>/MediaBox[0 0 300 900]>>endobj
4 0 obj<</Type/Page/Parent 2 0 R/Resources<<>>/MediaBox[0 0 900 900]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF`))
  const left = (n) => page.evaluate((i) => document.querySelector('#viewerContainer').clientWidth
    - document.querySelectorAll('.page')[i].getBoundingClientRect().width, n)
  await page.locator('#btn-page-next').click()
  await expect(page.locator('#page-input')).toHaveValue('2')
  await page.locator('#btn-zoom-fit').click()
  await expect.poll(() => left(1)).toBeLessThan(60)
  expect(await left(1)).toBeGreaterThanOrEqual(0)
})
