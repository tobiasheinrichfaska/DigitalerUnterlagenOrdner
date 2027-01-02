// A note of the PDF tool that is opened again and edited stays where it was. PDF.js took the last line of it
// for the first and, on sheets turned by 270°, counted the cropped edge the wrong way (audit round 97).
import { test, expect } from '@playwright/test'

const sheet = (attributes) => Buffer.from(
  `%PDF-1.7\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/Resources<<>>${attributes}>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF`)

/** Opens `pdf` as an entry in a fresh window, does `edit` with the text tool on and answers the saved file. */
async function edited(context, pdf, edit) {
  const page = await context.newPage()
  await page.addInitScript((data_b64) => {
    window.pywebview = { api: {
      config: () => ({ ok: true, startup_kind: 'node', startup_session: 's1' }),
      open: () => ({ ok: false }),
      get_pdf_bytes: () => ({ ok: true, name: 'Plan', data_b64 }),
      datev_status: () => ({ ok: true, datev_mode: false }),
      set_dirty: () => ({ ok: true }),
      save_node_back: (_, saved) => { window.__saved = saved; return { ok: true } },
    } }
  }, pdf.toString('base64'))
  await page.goto('/pdf-tool.html')
  await expect(page.locator('#btn-text')).toBeEnabled({ timeout: 20000 })
  await page.locator('#btn-text').click()
  await expect(page.locator('.annotationEditorLayer.freetextEditing')).toBeVisible()
  await edit(page)
  await page.keyboard.press('Escape')
  await page.locator('#btn-save').click()
  await expect.poll(() => page.evaluate(() => !!window.__saved)).toBe(true)
  const saved = Buffer.from(await page.evaluate(() => window.__saved), 'base64')
  await page.close()
  return saved
}

/** The note as the last save wrote it: its rectangle and its text. */
const note = (pdf) => {
  const last = pdf.toString('latin1').split('/Subtype /FreeText').at(-1)
  return { rect: last.match(/\/Rect \[([^\]]+)\]/)[1].split(' ').map(Number), text: last.match(/\/Contents \(([^)]*)\)/)[1] }
}

for (const turn of [0, 90, 180, 270]) {
  for (const lines of [['Eins'], ['Eins', 'Zwei', '', 'Vier']]) {
    test(`a note of ${lines.length} line(s) stays in place when edited again (sheet turned by ${turn}°)`, async ({ context }) => {
      let pdf = await edited(context, sheet(`/MediaBox[0 0 600 600]/CropBox[30 60 530 510]/Rotate ${turn}`), async (page) => {
        const box = await page.locator('.page').boundingBox()
        await page.mouse.click(box.x + box.width * 0.4, box.y + box.height * 0.4)
        await expect(page.locator('.freeTextEditor [contenteditable="true"]')).toBeFocused()
        for (const [i, line] of lines.entries()) {
          if (i) await page.keyboard.press('Enter')
          if (line) await page.keyboard.type(line)
        }
      })
      const first = note(pdf)
      for (const round of [1, 2]) {
        pdf = await edited(context, pdf, async (page) => {
          await page.locator('.freeTextEditor').dblclick()
          await page.keyboard.press('Control+End')
          await page.keyboard.type('.')
        })
        const now = note(pdf)
        expect(now.text, `round ${round}`).toBe(first.text + '.'.repeat(round))
        // the corner the text begins at; the other one moves with the added letters
        const corner = { 0: [0, 3], 90: [0, 1], 180: [2, 1], 270: [2, 3] }[turn]
        for (const side of corner) expect(Math.abs(now.rect[side] - first.rect[side]), `round ${round}`).toBeLessThan(2)
      }
    })
  }
}
