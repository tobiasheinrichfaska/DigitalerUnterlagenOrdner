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

  // audit 88: a long tag made the tag line wider than its area, and the field for the next one was out of reach
  for (const [width, length] of [[900, 50], [800, 150]]) {
    test(`a tag of ${length} letters leaves the tag field within reach (${width} px)`, async ({ page }) => {
      await page.setViewportSize({ width, height: 600 })
      await installBridge(page)
      await page.addInitScript((tag) => {
        const api = window.pywebview.api
        const open = () => { const r = api.open(); r.tree.children[0].tags = [tag]; return r }
        window.pywebview = { api: new Proxy({}, { get: (_t, p) => (p === 'open' ? open : api[p]) }) }
      }, 'X'.repeat(length))
      await page.goto('/')
      await page.getByText('alpha').click()
      const splitter = await page.locator('.splitter').boundingBox()
      await page.mouse.move(splitter.x + 5, splitter.y + 50)
      await page.mouse.down()
      await page.mouse.move(width - 250, splitter.y + 50)
      await page.mouse.up()
      const [pane, field] = await Promise.all(['.preview-pane', '.te-input'].map((s) => page.locator(s).boundingBox()))
      expect(field.x).toBeGreaterThanOrEqual(pane.x)
      expect(field.x + field.width).toBeLessThanOrEqual(pane.x + pane.width)
    })
  }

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
      // audit 90: the size became „…“ while the next DPI was computed, and a click on the button behind it was lost
      const apply = page.locator('.preview-controls > button').last()
      const place = await apply.boundingBox()
      const moved = async () => { // „160“ is a hair wider than „150“
        const now = await apply.boundingBox()
        return Math.max(Math.abs(now.x - place.x), Math.abs(now.y - place.y))
      }
      await page.evaluate(() => { window.__answer = null })
      await page.locator('.dpi input').press('ArrowRight')
      await page.waitForFunction(() => window.__answer)
      await expect(page.locator('.csize')).toHaveAttribute('aria-busy', 'true')
      await expect(page.locator('.csize')).toHaveCSS('opacity', '0.4')
      expect(await moved()).toBeLessThan(2)
      await page.evaluate(() => window.__answer())
      await expect(page.locator('.csize')).toHaveCSS('opacity', '1')
      expect(await moved()).toBeLessThan(2)
    })
  }

  // Audit round 69: "✓ Gespeichert" pushed everything below it down by two rows and its going away pulled it up
  // again, so the second of two quick clicks met another row or none of the rotate buttons.
  test('tree and preview stay where they are when a message comes and goes', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 720 })
    await installBridge(page, { more: 5 })
    await page.addInitScript(() => {
      const api = window.pywebview.api
      window.pywebview = { api: new Proxy({}, { get: (_t, p) => (p === 'save_info'
        ? () => ({ ok: true, has_alternatives: false }) : p === 'save_file' ? () => ({ ok: true, path: 'C:/x.belegtool', dirty: false }) : api[p]) }) }
    })
    await page.goto('/')
    await page.getByText('alpha').click()
    await expect(page.locator('.win-page img').first()).toBeVisible()
    const places = () => page.locator('.tree-pane [role=treeitem], .preview-controls button, .win-page, .status-bar').evaluateAll(
      (all) => all.slice(0, 12).map((el) => Math.round(el.getBoundingClientRect().top)))
    const before = await places()
    expect(before.length).toBe(12)
    await page.getByRole('button', { name: /^(Speichern|Save)$/ }).click()
    await expect(page.locator('p.notice')).not.toBeEmpty()
    await expect(page.locator('p.notice')).toBeInViewport({ ratio: 1 })
    expect(await places()).toEqual(before)
    await page.locator('p.error').evaluate((el) => { el.textContent = 'Film.mp4: Dateityp nicht unterstützt; '.repeat(20) })
    expect(await places()).toEqual(before)
    await page.locator('p.error').evaluate((el) => { el.textContent = '' })
    await page.locator('.preview-controls').getByRole('button', { name: /drehen|rotate/i }).last().click()
    await expect(page.locator('p.notice')).toBeEmpty()
    expect(await places()).toEqual(before)
  })

  // Audit round 70: the message took its room from tree and preview; scrolled to their end, both jumped when it went away.
  test('scrolled to the end, tree and preview do not jump when a message goes away', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 720 })
    await installBridge(page, { more: 40 })
    await page.goto('/')
    await page.getByText('mehr 30').click()
    await expect(page.locator('.win-page img').first()).toBeVisible()
    await page.getByRole('button', { name: /^(Speichern|Save)$/ }).click()
    await expect(page.locator('p.notice')).not.toBeEmpty()
    await page.locator('.tree-pane, .win-preview').evaluateAll((all) => all.forEach((el) => { el.scrollTop = el.scrollHeight }))
    const last = page.locator('.tree-pane [role=treeitem], .win-page')
    const places = () => last.evaluateAll((all) => all.slice(-40).map((el) => Math.round(el.getBoundingClientRect().bottom)))
    const treeEnd = await page.getByRole('treeitem').last().evaluate((el) => el.getBoundingClientRect().bottom)
    const pageEnd = await page.locator('.win-page').last().evaluate((el) => el.getBoundingClientRect().bottom)
    const message = await page.locator('p.notice').evaluate((el) => el.getBoundingClientRect().top)
    expect(Math.max(treeEnd, pageEnd)).toBeLessThanOrEqual(message) // nothing stays covered
    const before = await places()
    await page.locator('.preview-controls').getByRole('button', { name: /drehen|rotate/i }).last().click()
    await expect(page.locator('p.notice')).toBeEmpty()
    expect(await places()).toEqual(before)
  })

  // Audit round 71: lying over tree and preview, the message hid the row in use, the scroll bar and the lower edge
  // where a dragged entry makes the tree scroll.
  const lines = { one: 'Film.mp4: Dateityp nicht unterstützt', many: 'Film.mp4: Dateityp nicht unterstützt; '.repeat(60) }
  for (const [name, text] of Object.entries(lines)) {
    test(`with a message of ${name} line(s) the row in use stays in sight and dragging still scrolls`, async ({ page }) => {
      await page.setViewportSize({ width: 1280, height: 720 })
      await installBridge(page, { more: 40 })
      await page.goto('/')
      await page.getByText('alpha').click()
      await page.locator('p.error').evaluate((el, v) => { el.textContent = v }, text)
      const top = await page.locator('p.error').evaluate((el) => el.getBoundingClientRect().top)
      const paneEnd = await page.locator('.tree-pane').evaluate((el) => el.getBoundingClientRect().bottom)
      if (name === 'one') expect(top).toBeGreaterThanOrEqual(paneEnd) // covers nothing at all
      else expect(top).toBeLessThan(paneEnd)
      for (let i = 0; i < 34; i++) {
        await page.keyboard.press('ArrowDown')
        const end = await page.locator('.row.primary').evaluate((el) => el.getBoundingClientRect().bottom)
        expect(end).toBeLessThanOrEqual(Math.min(top, paneEnd))
      }
      const pane = page.locator('.tree-pane')
      await pane.evaluate((el) => { el.scrollTop = 0 })
      const from = await page.getByText('beta').boundingBox()
      await page.mouse.move(from.x + 10, from.y + 8)
      await page.mouse.down()
      await page.mouse.move(from.x + 20, from.y + 40, { steps: 4 })
      await expect.poll(async () => {
        await page.mouse.move(from.x + 20 + Math.random() * 3, paneEnd - 6)
        return pane.evaluate((el) => el.scrollTop)
      }).toBeGreaterThan(100)
      await page.mouse.up()
    })
  }

  // Audit round 72: background work took the message's room; with every count it wrapped anew.
  for (const [lang, width] of [['de', 1280], ['fr', 900], ['de', 683]]) {
    test(`a message keeps its room while work goes on in the background (${lang}, ${width} px)`, async ({ page }) => {
      await page.setViewportSize({ width, height: 600 })
      await installBridge(page)
      await page.addInitScript((l) => {
        localStorage.setItem('beleg.lang', l)
        const api = window.pywebview.api
        const own = {
          import_dialog: () => ({ ok: false, error: 'Vertrag.docx: Datei ist passwortgeschützt; Film.mp4: Dateityp nicht unterstützt' }),
          render_window: () => new Promise((done) => { window.__done = () => done({ ok: true, pages: [] }) }),
          render_stats: () => ({ ok: true, cache_used: 187 * 1048576, cache_budget: 200 * 1048576, cache_free: 13 * 1048576, cache_pages: 1234, prefetch_active: true }),
        }
        window.pywebview = { api: new Proxy({}, { get: (_t, p) => own[p] || api[p] }) }
      }, lang)
      await page.goto('/')
      await page.getByText('alpha').click()
      await page.keyboard.press('Control+i')
      await page.locator('.toolbar button[title^="Import"]').first().click()
      await expect(page.locator('p.error')).not.toBeEmpty()
      await expect(page.locator('.sb-activity')).toHaveClass(/busy/)
      const place = () => page.locator('p.error').evaluate((el) => {
        const { width: w, height: h } = el.getBoundingClientRect()
        return [Math.round(w), Math.round(h)]
      })
      const working = await place()
      expect(working[0]).toBeGreaterThan(width - 260)
      const [close, cache] = await Promise.all(['.message button', '.sb-cache'].map((s) => page.locator(s).first().boundingBox()))
      expect(close.x + close.width).toBeLessThanOrEqual(cache.x)
      await expect.poll(() => page.locator('.sb-activity').textContent()).toMatch(/\d/) // still told to screen readers
      await page.evaluate(() => window.__done())
      expect(await place()).toEqual(working)
    })
  }

  test('closing a message keeps the focus and moves no carried entry (audit round 72)', async ({ page }) => {
    await installBridge(page, { more: 5 })
    await page.goto('/')
    const say = async () => {
      await page.getByRole('button', { name: /^(Speichern|Save)$/ }).click()
      await expect(page.locator('p.notice')).not.toBeEmpty()
    }
    const close = page.locator('.messages').getByRole('button', { name: /Schließen|Close/ })
    const beta = page.getByRole('treeitem', { name: /beta/ })
    await page.getByText('beta').click()
    await say()
    await page.getByText('beta').click()
    await expect(beta).toBeFocused()
    await close.click()
    await expect(page.locator('p.notice')).toBeEmpty()
    await expect(beta).toBeFocused()
    await say()
    await close.focus()
    await page.keyboard.press('Enter')
    await expect(page.locator('p.notice')).toBeEmpty()
    expect(await page.evaluate(() => document.activeElement !== document.body)).toBe(true)
    await say()
    await page.getByText('beta').click()
    await page.keyboard.press('Insert')
    await page.keyboard.press('ArrowDown')
    await expect(page.locator('.row.grabbed')).toHaveCount(1)
    await close.click()
    await expect(page.locator('p.notice')).toBeEmpty()
    await expect(page.locator('.row.grabbed')).toHaveCount(1)
    expect(await page.evaluate(() => window.__beleg.calls.filter((c) => c.method === 'dispatch'))).toEqual([])
  })

  test('closing a long message that took the focus itself gives it back (audit round 73)', async ({ page }) => {
    await page.setViewportSize({ width: 900, height: 480 })
    await installBridge(page, { more: 5 })
    await page.goto('/')
    await page.evaluate(() => {
      const api = window.pywebview.api
      window.pywebview.api = new Proxy(api, { get: (o, p) => (p === 'save_file'
        ? async () => ({ ok: false, error: 'Zeile '.repeat(600) }) : o[p]) })
    })
    await page.getByText('beta').click()
    await page.keyboard.press('Control+s')
    await expect(page.locator('p.error')).not.toBeEmpty()
    const at = () => page.evaluate(() => document.activeElement.className || document.activeElement.tagName)
    const close = page.locator('.messages').getByRole('button', { name: /Schließen|Close/ })
    let before
    for (let i = 0; i < 60 && !/error/.test(await at()); i += 1) { before = await at(); await page.keyboard.press('Tab') }
    expect(await at()).toMatch(/error/) // the scrolling text is a stop of its own
    await page.keyboard.press('Tab')
    await expect(close).toBeFocused()
    await page.keyboard.press('Enter')
    await expect(page.locator('p.error')).toBeEmpty()
    expect(await at()).toBe(before)
  })

  test('a message can be closed, and two long ones never cover the end of the lists', async ({ page }) => {
    await page.setViewportSize({ width: 1000, height: 480 })
    await installBridge(page, { more: 40 })
    await page.goto('/')
    await page.getByText('alpha').click()
    await page.getByRole('button', { name: /^(Speichern|Save)$/ }).click()
    await expect(page.locator('p.notice')).not.toBeEmpty()
    await page.locator('.messages').getByRole('button', { name: /Schließen|Close/ }).click()
    await expect(page.locator('p.notice')).toBeEmpty()
    for (const kind of ['error', 'notice']) await page.locator(`p.${kind}`).evaluate((el, v) => { el.textContent = v }, lines.many)
    await page.locator('.tree-pane, .win-preview').evaluateAll((all) => all.forEach((el) => { el.scrollTop = el.scrollHeight }))
    const top = await page.locator('.messages-box').evaluate((el) => el.getBoundingClientRect().top)
    for (const last of [page.getByRole('treeitem').last(), page.locator('.win-page').last()]) {
      expect(await last.evaluate((el) => el.getBoundingClientRect().bottom)).toBeLessThanOrEqual(top)
    }
    for (const kind of ['error', 'notice']) { // both readable to the end
      expect(await page.locator(`p.${kind}`).evaluate((el) => el.clientHeight > 20 && el.scrollHeight > el.clientHeight)).toBe(true)
    }
  })

  test('with high contrast the chosen entries and the drop position can be seen', async ({ page }) => {
    await page.emulateMedia({ forcedColors: 'active' })
    await installBridge(page)
    await page.goto('/')
    const [a, b, c] = ['alpha', 'beta', 'gamma'].map((name) => page.getByRole('treeitem', { name }))
    const row = (item) => item.evaluate((el) => {
      const r = el.matches('.row') ? el : el.querySelector('.row')
      const line = getComputedStyle(r, '::before')
      return [getComputedStyle(r).outlineStyle, getComputedStyle(r).outlineWidth, line.borderTopWidth, line.borderBottomWidth].join(' ')
    })
    const mark = (item, cls) => item.evaluate((el, name) => (el.matches('.row') ? el : el.querySelector('.row')).classList.add(name), cls)
    await page.getByText('alpha').click()
    await page.getByText('beta').click({ modifiers: ['Control'] })
    await page.locator('body').evaluate(() => document.activeElement.blur())
    const looks = [await row(a), await row(b), await row(c)]
    expect(new Set(looks).size).toBe(3) // chosen, shown in the preview, neither
    await mark(c, 'drop-before')
    expect(await row(c)).toMatch(/^none \S+ 2px 0px$/)
  })

  test('with high contrast it shows which switches are on (audit round 90)', async ({ page }) => {
    await page.emulateMedia({ forcedColors: 'active' })
    await installBridge(page)
    await page.goto('/')
    await page.getByText('alpha').click()
    for (const name of ['.redact-toggle', '.tag-toggle']) {
      const button = page.locator(name)
      for (const [pressed, line] of [['false', 'none'], ['true', 'solid'], ['false', 'none']]) {
        await expect(button).toHaveAttribute('aria-pressed', pressed)
        await page.locator('body').evaluate(() => document.activeElement.blur()) // not the line of the focus
        await expect(button).toHaveCSS('outline-style', line)
        await button.click()
      }
      await button.click()
    }
  })

  // Audit round 69: "verbinde…" went away once DATEV answered; Rückgängig then lay where Schwärzen had been.
  for (const width of [1920, 1500, 1350, 1280, 1000]) {
    for (const settled of [{ connected: true, connecting: false }, { connected: false, connecting: false }]) {
      test(`the toolbar stays in place when DATEV is ${settled.connected ? 'connected' : 'not reachable'} (${width} px)`, async ({ page }) => {
        await page.setViewportSize({ width, height: 720 })
        await installBridge(page)
        await page.addInitScript(() => {
          const api = window.pywebview.api
          window.__datev = { connected: false, connecting: true }
          window.pywebview = { api: new Proxy({}, { get: (_t, p) => (p === 'datev_status'
            ? () => ({ ok: true, datev_mode: true, ...window.__datev }) : api[p]) }) }
        })
        await page.goto('/')
        await expect(page.locator('.datev-conn')).toContainText(/verbinde|connecting/)
        const places = () => page.locator('header button').evaluateAll((all) => all.map((el) => {
          const { x, y } = el.getBoundingClientRect()
          return [Math.round(x), Math.round(y)]
        }))
        const before = await places()
        expect(before.length).toBeGreaterThan(10)
        await page.evaluate((s) => { window.__datev = s }, settled)
        await expect(page.locator('.datev-conn.connecting')).toHaveCount(0, { timeout: 15000 })
        expect(await places()).toEqual(before)
      })
    }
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

// audit round 77: the submenu always opened to the right, out of a narrow window or beside a wide tree
for (const [width, treeWidth] of [[540, 340], [900, 600], [1280, 340]]) {
  test(`the submenu „Aufteilen“ stays inside the window (${width} px, tree ${treeWidth} px)`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await installBridge(page)
    await page.goto('/')
    const pane = page.locator('.tree-pane')
    await pane.evaluate((el, w) => { el.style.flexBasis = `${w}px` }, treeWidth)
    const box = await pane.boundingBox()
    await page.locator('.row', { hasText: 'alpha' }).click({ button: 'right', position: { x: box.width - 60, y: 10 } })
    await page.getByRole('menuitem', { name: /^Aufteilen/ }).click()
    const items = page.locator('.cm-flyout button')
    await expect(items).toHaveCount(4)
    for (const b of await items.all()) {
      const { x, width: w } = await b.boundingBox()
      expect(x).toBeGreaterThanOrEqual(0)
      expect(x + w).toBeLessThanOrEqual(width)
      await b.click({ trial: true })
    }
  })
}

// audit round 78: a gap of 2 px closed the submenu under a slow mouse
for (const [side, treeWidth, from] of [['right', 340, 40], ['left', 960, 910]]) {
  test(`the submenu „Aufteilen“ stays open under a slow mouse (${side})`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    await installBridge(page)
    await page.goto('/')
    await page.locator('.tree-pane').evaluate((el, w) => { el.style.flexBasis = `${w}px` }, treeWidth)
    await page.locator('.row', { hasText: 'alpha' }).click({ button: 'right', position: { x: from, y: 10 } })
    const item = await page.getByRole('menuitem', { name: /^Aufteilen/ }).boundingBox()
    const y = item.y + item.height / 2
    await page.mouse.move(item.x + item.width / 2, y)
    const fly = await page.locator('.cm-flyout').boundingBox()
    expect(fly.x > item.x ? 'right' : 'left').toBe(side)
    const start = item.x + item.width / 2
    const way = (side === 'right' ? fly.x + 20 : fly.x + fly.width - 20) - start
    for (let i = 0; i <= Math.abs(way); i += 1) await page.mouse.move(start + Math.sign(way) * i, y)
    await expect(page.locator('.cm-flyout')).toBeVisible()
  })
}

// audit round 77: at 300 % and more the toolbar left tree and preview 16 px
test('tree and preview stay usable in a very low window', async ({ page }) => {
  await page.setViewportSize({ width: 427, height: 273 })
  await installBridge(page)
  await page.goto('/')
  await page.getByText('beta').click()
  expect((await page.locator('.tree-pane').boundingBox()).height).toBeGreaterThanOrEqual(140)
  await page.mouse.move(200, 100)
  await page.mouse.wheel(0, 1000) // the page itself scrolls to the rest
  await expect(page.locator('.status-bar')).toBeInViewport({ ratio: 1 })
  await page.setViewportSize({ width: 1280, height: 720 })
  expect(await page.evaluate(() => document.documentElement.scrollHeight <= innerHeight)).toBe(true)
})
