// LY-1/4/5 (layout audit): the organizer header must not overflow horizontally at narrow widths
// even with a long DATEV-linked document name; the PDF-Tool link badge carries a full-text tooltip.
import { test, expect } from '@playwright/test'
import { installBridge } from './bridge.js'

test.use({ locale: 'de-DE' })  // the PDF-Tool follows the browser language; assertions use German text

const LONG = 'Steuerunterlagen 2024 Mandant Müller & Söhne Maschinenbau Verwaltungsgesellschaft mbH und Co KG'

async function bridge(page) {
  await page.addInitScript((LONG) => {
    const tree = { id: 'root', name: LONG, is_folder: true, children: [], datev: { doc_guid: 'g', file_id: 1, source_name: 'x.belegtool', connected: true } }
    const ok = (e = {}) => ({ ok: true, session: 's', tree, can_undo: false, can_redo: false, ...e })
    const base = {
      config: () => ({ ok: true, dev: false, default_dpi: 150, app_name: 'BelegTool', datev_mode: true, startup_path: 'C:/x.belegtool' }),
      open: () => ok({ datev: tree.datev }),
      get_state: () => ok(),
      datev_status: () => ({ ok: true, datev_mode: true, connected: true }),
      page_count: () => ({ ok: true, count: 0 }),
    }
    window.pywebview = { api: new Proxy({}, { get: (_t, p) => (typeof p !== 'string' || p === 'then') ? undefined : (...a) => (base[p] || (() => ({ ok: true })))(...a) }) }
  }, LONG)
}

test.describe('header layout', () => {
  for (const w of [800, 1024]) {
    test(`no horizontal page scroll at ${w}px with a long linked document name`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: 700 })
      await bridge(page)
      await page.goto('/')
      await expect(page.locator('header h1')).toBeVisible()
      await expect(page.locator('header h1')).toHaveAttribute('title', LONG)
      const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
      expect(over).toBeLessThanOrEqual(0)
    })
  }

  // audit 43: a click whose button moves between press and release is lost (rename, then 💾)
  test('the toolbar does not move while a command runs or the document becomes unsaved', async ({ page }) => {
    await installBridge(page)
    await page.addInitScript(() => {
      const api = window.pywebview.api
      let release
      window.__release = () => release()
      window.pywebview = { api: new Proxy({}, { get: (_t, p) => (p === 'dispatch'
        ? (...a) => new Promise((done) => { release = () => done(api.dispatch(...a)) }) : api[p]) }) }
    })
    await page.goto('/')
    const boxes = () => page.locator('.toolbar button').evaluateAll((all) => all.map((b) => {
      const { x, width } = b.getBoundingClientRect()
      return [Math.round(x), Math.round(width)]
    }))
    await expect(page.getByRole('treeitem').first()).toBeVisible()
    await expect(page.locator('.app.busy')).toHaveCount(0)
    const before = await boxes()
    expect(before.length).toBeGreaterThan(5)
    page.once('dialog', (d) => d.accept('Neu'))
    await page.getByRole('button', { name: 'Ordner', exact: true }).click()
    await expect(page.locator('.app.busy')).toHaveCount(1)
    expect(await boxes()).toEqual(before)
    await page.evaluate(() => window.__release())
    await expect(page.locator('.save-main .dirty-dot')).toBeVisible()
    await expect(page.locator('.app.busy')).toHaveCount(0)
    expect(await boxes()).toEqual(before)
  })

  // The result of the evaluation makes the method list wider: the rotate buttons slid away while being pressed,
  // and what came under the pointer was "Lesbarkeit geprüft", which applies the compression (2026-12-31).
  for (const width of [1500, 1280, 900]) {
    test(`the rotate buttons stay in place when the compression result arrives (${width} px)`, async ({ page }) => {
      await page.setViewportSize({ width, height: 700 })
      await installBridge(page, { pageCount: 3 })
      await page.addInitScript(() => {
        const api = window.pywebview.api
        const result = { ok: true, original_size: 900000, options: [{ method: 'jpg', size: 100000 }, { method: 'png', size: 200000 }] }
        window.pywebview = { api: new Proxy({}, { get: (_t, p) => {
          if (p === 'compress_options') return () => new Promise((done) => { window.__answer = () => done(result) })
          return p === 'render_compressed_window' ? (s, id, _dpi, _method, ...range) => api.render_window(s, id, ...range) : api[p]
        } }) }
      })
      await page.goto('/')
      await page.getByText('alpha').click()
      await page.waitForFunction(() => window.__answer)
      const buttons = page.locator('.preview-controls').getByRole('button', { name: /drehen|rotate/i })
      const boxes = () => buttons.evaluateAll((all) => all.map((b) => {
        const { x, y } = b.getBoundingClientRect()
        return [Math.round(x), Math.round(y)]
      }))
      const before = await boxes()
      expect(before).toHaveLength(2)
      await page.evaluate(() => window.__answer())
      await expect(page.locator('.compress-select option')).toHaveCount(3)
      expect(await boxes()).toEqual(before)
    })
  }

  test('PDF-Tool link badge has a tooltip with its full text', async ({ page }) => {
    await page.addInitScript(() => {
      window.pywebview = { api: {
        config: () => ({ ok: true, dev: false, default_dpi: 150, startup_kind: 'pdf', startup_path: 'C:/x.pdf' }),
        open: () => ({ ok: true, session: 's1', datev: { connected: true, source_name: 'A_very_long_name.pdf', checked_out_at_open: true } }),
        get_pdf_bytes: async () => { const b = new Uint8Array(await (await fetch('/spike-form.pdf')).arrayBuffer()); let s = ''; b.forEach((c) => { s += String.fromCharCode(c) }); return { ok: true, data_b64: btoa(s) } },
        datev_status: () => ({ ok: true, datev_mode: true, connected: true }),
      } }
    })
    await page.goto('/pdf-tool.html')
    const link = page.locator('#datev-link')
    await expect(link).toHaveText(/Mit DATEV verknüpft/, { timeout: 20000 })
    await expect(link).toHaveAttribute('title', /A_very_long_name\.pdf/)
  })
})

test('a very long message leaves room for tree and preview (audit round 56)', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await installBridge(page)
  await page.goto('/')
  await expect(page.locator('.tree-pane')).toBeVisible()
  for (const kind of ['error', 'notice']) {
    await page.locator(`p.${kind}`).evaluate((el) => { el.textContent = 'Film.mp4: Dateityp nicht unterstützt; '.repeat(300) })
  }
  expect((await page.locator('.tree-pane').boundingBox()).height).toBeGreaterThan(150)
  const scrolls = await page.locator('p.error').evaluate((el) => el.scrollHeight > el.clientHeight && getComputedStyle(el).overflowY === 'auto')
  expect(scrolls).toBe(true) // still readable to the end
})
