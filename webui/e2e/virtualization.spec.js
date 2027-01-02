// Real-Chromium test for the windowed preview's scroll virtualization — the one
// thing jsdom cannot exercise (it has no layout, so offsetTop/scrollTop are 0 and
// the binary-search visibleRange never advances). Here, scrolling the container
// must fetch and render pages that were NOT in the initial window.
import { test, expect } from '@playwright/test'
import { installBridge } from './bridge.js'

const renderedFirsts = (page) =>
  page.evaluate(() =>
    window.__beleg.calls.filter((c) => c.method === 'render_window').map((c) => c.args[2])) // `first` page index

test.describe('windowed preview virtualization', () => {
  test('initially fetches only the top pages, not the whole document', async ({ page }) => {
    await installBridge(page, { pageCount: 60 })
    await page.goto('/')
    await page.getByText('alpha').click()
    await expect(page.locator('.win-preview')).toBeVisible()
    // it must NOT have requested all 60 pages up front
    await expect.poll(async () => (await renderedFirsts(page)).length).toBeGreaterThan(0)
    const firsts = await renderedFirsts(page)
    expect(Math.max(...firsts)).toBeLessThan(20) // only near the top
    // and only a handful of page placeholders carry a real <img> so far
    expect(await page.locator('.win-preview img').count()).toBeLessThan(60)
  })

  test('scrolling to the bottom fetches and renders later pages', async ({ page }) => {
    await installBridge(page, { pageCount: 60 })
    await page.goto('/')
    await page.getByText('alpha').click()
    const scroller = page.locator('.win-preview')
    await expect(scroller).toBeVisible()

    await scroller.evaluate((el) => { el.scrollTop = el.scrollHeight })

    // a high page index gets requested only because real layout put it in view
    await expect.poll(async () => Math.max(0, ...(await renderedFirsts(page)))).toBeGreaterThan(30)
    // the last page box now shows a rendered image (was a skeleton before)
    await expect(page.locator('.win-preview .win-page').last().locator('img')).toBeVisible()
  })

  test('the page shown belongs to the chosen document, also while the next one still loads', async ({ page }) => {
    await installBridge(page, { pageCount: 60, pageCounts: { B: 3 } })
    await page.goto('/')
    await page.getByText('alpha').click()
    await expect(page.locator('.page-info')).toContainText('1 / 60')
    await page.evaluate(() => { const { api } = window.pywebview; window.pywebview = { api: new Proxy(api, { get: (t, k) => (/^page_/.test(k) ? () => new Promise(() => {}) : t[k]) }) } })
    await page.getByText('beta').click()
    await expect(page.locator('.page-info')).not.toContainText('60')
  })

  // MT-39: each node keeps its own position, also across a much shorter document.
  test('the scroll position survives a visit to a shorter document', async ({ page }) => {
    await installBridge(page, { pageCount: 60, pageCounts: { B: 3 } })
    await page.goto('/')
    const scroller = page.locator('.win-preview')
    const top = () => scroller.evaluate((el) => el.scrollTop)
    // two frames: a pending scroll event (which stores the position) has run by then
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))))
    await page.getByText('alpha').click()
    await expect(scroller.locator('.win-page')).toHaveCount(60)
    await scroller.locator('[data-page="30"]').evaluate((el) => { el.parentElement.scrollTop = el.offsetTop })
    await expect(scroller.locator('[data-page="30"] img')).toBeVisible()
    const position = await top()
    // In the real app a frame can fall between a position write and the next render, so
    // its scroll event sees that render. Make that happen on every write.
    await scroller.evaluate((el) => {
      const own = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollTop')
      Object.defineProperty(el, 'scrollTop', {
        get: () => own.get.call(el),
        set: (v) => { own.set.call(el, v); el.dispatchEvent(new Event('scroll')) },
      })
    })

    for (const visit of [1, 2]) { // second round: the geometry of both is cached
      await page.getByText('beta').click()
      await expect(scroller.locator('.win-page')).toHaveCount(3)
      await settle()
      expect(await top(), `visit ${visit}: the short document starts at its own position`).toBe(0)
      await page.getByText('alpha').click()
      await expect(scroller.locator('.win-page')).toHaveCount(60)
      await settle()
      expect(await top(), `visit ${visit}: back where it was`).toBe(position)
    }
  })

  // Audit round 30: at the top nothing scrolls when more pages come into view, so only a scroll fetched them.
  for (const [name, height, reveal] of [
    ['zooming out', 1000, async (page) => { for (let i = 0; i < 3; i++) await page.locator('.zoom-bar button').first().click() }],
    ['a taller window', 600, (page) => page.setViewportSize({ width: 1280, height: 2600 })],
  ]) {
    test(`${name} at the top loads the pages that come into view`, async ({ page }) => {
      await page.setViewportSize({ width: 1280, height })
      await installBridge(page, { pageCount: 60 })
      await page.goto('/')
      await page.getByText('alpha').click()
      await expect(page.locator('[data-page="0"] img')).toBeVisible()
      await page.waitForTimeout(300)
      await reveal(page)
      const missing = () => page.locator('.win-preview').evaluate((root) => {
        const box = root.getBoundingClientRect()
        const seen = [...root.querySelectorAll('.win-page')].filter((el) => el.getBoundingClientRect().top < box.bottom - 5)
        return { seen: seen.length, missing: seen.filter((el) => !el.querySelector('img')).length }
      })
      await expect.poll(async () => (await missing()).missing).toBe(0)
      expect((await missing()).seen).toBeGreaterThan(2)
      expect(await page.locator('.win-preview').evaluate((el) => el.scrollTop)).toBe(0)
    })
  }

  // Audit round 96: pages in front of ones already loaded must be fetched as well, not only those behind them.
  test('scrolling back to just before the loaded pages shows them', async ({ page }) => {
    await installBridge(page, { pageCount: 60 })
    await page.goto('/')
    await page.getByText('alpha').click()
    const scroller = page.locator('.win-preview')
    const to = (n) => scroller.evaluate((el, i) => { el.scrollTop = el.querySelector(`[data-page="${i}"]`).offsetTop }, n)
    const loaded = () => scroller.evaluate((el) => [...el.querySelectorAll('.win-page')].flatMap((p) => (p.querySelector('img') ? [Number(p.dataset.page)] : [])))
    await expect(scroller.locator('.win-page')).toHaveCount(60)
    await to(30)
    await expect(scroller.locator('[data-page="30"] img')).toBeVisible()
    await expect.poll(async () => Math.max(...await loaded())).toBeGreaterThan(30)
    await page.waitForTimeout(300)
    const first = Math.min(...(await loaded()).filter((n) => n > 15))
    for (let i = 0; i < 3; i++) await page.getByRole('button', { name: /^(kleiner|smaller|zoom out)$/i }).click()
    await to(first - 1)
    await expect(scroller.locator(`[data-page="${first - 1}"] img`)).toBeVisible()
  })

  // Audit round 69: the message stood at the start of the scrolled area, out of sight.
  test('a page further back that cannot be loaded says so where the user is', async ({ page }) => {
    await installBridge(page, { pageCount: 40 })
    await page.addInitScript(() => {
      const api = window.pywebview.api
      window.pywebview = { api: new Proxy({}, { get: (_t, p) => (p === 'render_window'
        ? (s, id, first, count) => (first + count > 20 ? { ok: false, error: 'kaputt' } : api.render_window(s, id, first, count)) : api[p]) }) }
    })
    await page.goto('/')
    await page.getByText('alpha').click()
    await expect(page.locator('[data-page="0"] img')).toBeVisible()
    const message = page.locator('.win-preview .error')
    await expect(message).toHaveCount(0)
    await page.locator('[data-page="30"]').evaluate((el) => { el.parentElement.scrollTop = el.offsetTop })
    await expect(message).toBeInViewport({ ratio: 1 })
  })

  // Audit round 57: a page wider than the preview was centred over its left edge, where no
  // scrolling leads: the first letters of every line could not be read.
  test('the whole width of an enlarged page can be reached', async ({ page }) => {
    await installBridge(page, { pageCount: 3 })
    await page.setViewportSize({ width: 900, height: 600 })
    await page.goto('/')
    await page.getByText('alpha').click()
    await expect(page.locator('.win-page img').first()).toBeVisible()
    const edges = () => page.locator('.win-preview').evaluate((el) => {
      const sheet = el.querySelector('.win-page')
      const box = () => [sheet.getBoundingClientRect(), el.getBoundingClientRect()]
      el.scrollLeft = 0
      const [a, view] = box()
      el.scrollLeft = el.scrollWidth
      const [b] = box()
      return { left: a.left - view.left, right: view.right - b.right, wider: a.width > view.width }
    })
    for (let i = 0; i < 4; i += 1) await page.getByRole('button', { name: /^(größer|larger|zoom in)$/i }).click()
    const wide = await edges()
    expect(wide.wider).toBe(true)
    expect(wide.left).toBeGreaterThanOrEqual(0)
    expect(wide.right).toBeGreaterThanOrEqual(0)
    for (let i = 0; i < 7; i += 1) await page.getByRole('button', { name: /^(kleiner|smaller|zoom out)$/i }).click()
    const small = await edges()
    expect(small.wider).toBe(false)
    expect(Math.abs(small.left - small.right)).toBeLessThan(20) // still in the middle (scroll bar aside)
  })

  // Audit round 58: the zoom kept the place from top to bottom but not from side to side: from the
  // amounts column at the right edge it slid to the middle of the page.
  test('zooming keeps the place across the page', async ({ page }) => {
    await installBridge(page, { pageCount: 3 })
    await page.setViewportSize({ width: 900, height: 600 })
    await page.goto('/')
    await page.getByText('alpha').click()
    await expect(page.locator('.win-page img').first()).toBeVisible()
    const middle = () => page.locator('.win-preview').evaluate((el) => {
      const [a, v] = [el.querySelector('.win-page').getBoundingClientRect(), el.getBoundingClientRect()]
      return (v.left + el.clientWidth / 2 - a.left) / a.width
    })
    const zoomIn = async (n) => {
      for (let i = 0; i < n; i += 1) await page.getByRole('button', { name: /^(größer|larger|zoom in)$/i }).click()
    }
    const start = await middle()
    await zoomIn(4)
    expect(Math.abs(await middle() - start)).toBeLessThan(0.02)
    await page.locator('.win-preview').evaluate((el) => { el.scrollLeft = el.scrollWidth })
    await page.waitForTimeout(100)
    const before = await middle()
    expect(before).toBeGreaterThan(0.6)
    await zoomIn(3)
    expect(Math.abs(await middle() - before)).toBeLessThan(0.02)
  })

  test('zooming keeps the place from top to bottom (audit round 87)', async ({ page }) => {
    await installBridge(page, { pageCount: 20 })
    await page.goto('/')
    await page.getByText('alpha').click()
    const scroller = page.locator('.win-preview')
    await expect(scroller.locator('.win-page')).toHaveCount(20)
    await scroller.locator('[data-page="7"]').evaluate((el) => { el.parentElement.scrollTop = el.offsetTop + el.offsetHeight / 3 })
    await expect(scroller.locator('[data-page="7"] img')).toBeVisible()
    await page.waitForTimeout(100)
    const place = () => scroller.evaluate((el) => { const p = el.querySelector('[data-page="7"]'); return (el.scrollTop - p.offsetTop) / p.offsetHeight })
    const before = await place()
    for (const name of [/^(größer|larger|zoom in)$/i, /^(größer|larger|zoom in)$/i, /^(kleiner|smaller|zoom out)$/i]) {
      await page.getByRole('button', { name }).click()
      expect(Math.abs(await place() - before)).toBeLessThan(0.02)
    }
  })

  // Audit round 59: the place was kept in pixels, so it was another page once the zoom had changed.
  test('the place in a document survives a zoom change made elsewhere', async ({ page }) => {
    await installBridge(page, { pageCount: 60, pageCounts: { B: 3 } })
    await page.goto('/')
    const scroller = page.locator('.win-preview')
    await page.getByText('alpha').click()
    await expect(scroller.locator('.win-page')).toHaveCount(60)
    await scroller.locator('[data-page="30"]').evaluate((el) => { el.parentElement.scrollTop = el.offsetTop })
    await expect(scroller.locator('[data-page="30"] img')).toBeVisible()
    await page.getByText('beta').click()
    await expect(scroller.locator('.win-page')).toHaveCount(3)
    for (let i = 0; i < 4; i += 1) await page.getByRole('button', { name: /^(größer|larger|zoom in)$/i }).click()
    await page.getByText('alpha').click()
    await expect(scroller.locator('.win-page')).toHaveCount(60)
    await expect(page.locator('.page-info')).toContainText('31 / 60')
  })
})
