// Real-Chromium test for HTML5 drag-and-drop in the tree. jsdom carries no drag
// geometry (clientY / bounding rects are 0), so the dropZone math and the
// dragstart→dragover→drop handshake can only be exercised in a real engine.
// We dispatch the native DragEvents with a shared DataTransfer (Playwright's mouse
// API does NOT trigger HTML5 dnd), with a clientY inside the target row.
import { test, expect } from '@playwright/test'
import { installBridge } from './bridge.js'

const row = (page, name) => page.getByRole('treeitem').filter({ hasText: name })

const movesDispatched = (page) =>
  page.evaluate(() =>
    window.__beleg.calls.filter((c) => ['Move', 'MoveMany'].includes(c.args?.[1]?.type)).map((c) => c.args[1]))

test.describe('tree drag-and-drop', () => {
  test('dragging a row onto another dispatches a Move', async ({ page }) => {
    await installBridge(page)
    await page.goto('/')
    await expect(row(page, 'alpha')).toBeVisible()

    const src = row(page, 'alpha')
    const dst = row(page, 'gamma')
    const box = await dst.boundingBox()
    const opts = { clientX: box.x + box.width / 2, clientY: box.y + 4 } // near the top → "before"

    const dt = await page.evaluateHandle(() => new DataTransfer())
    await src.dispatchEvent('dragstart', { dataTransfer: dt })
    await dst.dispatchEvent('dragover', { dataTransfer: dt, ...opts })
    await dst.dispatchEvent('drop', { dataTransfer: dt, ...opts })

    await expect.poll(async () => (await movesDispatched(page)).length).toBeGreaterThan(0)
    const move = (await movesDispatched(page))[0]
    expect(move.node_id ?? move.node_ids).toBeTruthy() // a single Move (node_id) here
  })

  for (const [collapsed, to] of [[true, { new_parent_id: 'root', index: 1 }], [false, { new_parent_id: 'F', index: 0 }]]) {
    test(`letting go below ${collapsed ? 'a closed' : 'an open'} folder puts the entry ${collapsed ? 'behind' : 'into'} it (audit round 92)`, async ({ page }) => {
      await installBridge(page)
      await page.addInitScript((collapsed) => {
        const api = window.pywebview.api
        const leaf = (id, name) => ({ id, name, is_folder: false, pdf_length: 1, children: [] })
        const tree = { id: 'root', name: 'D', is_folder: true, children: [
          { id: 'F', name: 'mappe', is_folder: true, collapsed, children: [leaf('X', 'innen')] }, leaf('B', 'beta'), leaf('C', 'gamma')] }
        const open = async () => ({ ok: true, session: 's', tree, can_undo: false, can_redo: false })
        window.pywebview = { api: new Proxy({}, { get: (_t, p) => (p === 'open' ? open : api[p]) }) }
      }, collapsed)
      await page.goto('/')
      await expect(row(page, 'gamma')).toBeVisible()
      const box = await row(page, 'mappe').boundingBox()
      const opts = { clientX: box.x + 60, clientY: box.y + box.height - 3 }
      const dt = await page.evaluateHandle(() => new DataTransfer())
      await row(page, 'gamma').dispatchEvent('dragstart', { dataTransfer: dt })
      await row(page, 'mappe').dispatchEvent('dragover', { dataTransfer: dt, ...opts })
      await row(page, 'mappe').dispatchEvent('drop', { dataTransfer: dt, ...opts })
      await expect.poll(() => movesDispatched(page)).toHaveLength(1)
      expect((await movesDispatched(page))[0]).toMatchObject({ node_id: 'C', ...to })
    })
  }

  // Audit round 55: the marker below the last row made the list longer; the browser scrolled, the
  // row slid away under the pointer and letting go did nothing.
  test('the marker below the last row does not change the length of the list', async ({ page }) => {
    await installBridge(page)
    await page.goto('/')
    await expect(row(page, 'gamma')).toBeVisible()
    const length = () => page.locator('.tree-pane').evaluate((pane) => {
      pane.style.maxHeight = '60px'
      return pane.scrollHeight
    })
    const before = await length()
    await row(page, 'gamma').scrollIntoViewIfNeeded()
    const box = await row(page, 'gamma').boundingBox()
    const dt = await page.evaluateHandle(() => new DataTransfer())
    await row(page, 'alpha').dispatchEvent('dragstart', { dataTransfer: dt })
    await row(page, 'gamma').dispatchEvent('dragover', { dataTransfer: dt, clientX: box.x + 60, clientY: box.y + box.height - 2 })
    await expect(page.locator('.drop-ghost')).toBeVisible()
    expect(await length()).toBe(before)
  })
})

// Audit round 57: the second click of a double click hit the backdrop of the dialog the first one opened.
test('a double click on a button leaves the dialog it opens on the screen', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await installBridge(page)
  await page.goto('/')
  await row(page, 'alpha').click()
  await page.getByRole('button', { name: /export/i }).first().dblclick({ delay: 60 })
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.waitForTimeout(200)
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.mouse.click(5, 700) // a click of its own still closes it
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

// Audit round 59: an entry carried with the keyboard left the visible part of a long list.
test('an entry carried with the keyboard stays in view', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 600 })
  await installBridge(page, { more: 60 })
  await page.goto('/')
  await row(page, 'alpha').click()
  const inView = () => page.locator('.tree-pane').evaluate((pane) => {
    const [r, p] = [pane.querySelector('.row.grabbed').getBoundingClientRect(), pane.getBoundingClientRect()]
    return r.top >= p.top && r.bottom <= p.bottom
  })
  await page.keyboard.press('Insert')
  for (let i = 0; i < 40; i += 1) await page.keyboard.press('ArrowDown')
  expect(await inView()).toBe(true)
  for (let i = 0; i < 39; i += 1) await page.keyboard.press('ArrowUp')
  expect(await inView()).toBe(true)
})
