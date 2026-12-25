// Security review 2026-11-25 (H-3): a file/link dropped on a window must never NAVIGATE it
// (pywebview would re-inject the JS bridge into the hostile page). src/lib/dropGuard.js is
// installed by both entries; this proves a cancelable dragover/drop with Files ends up
// defaultPrevented on the real page, for the PDF-Tool surface and the organizer.
import { fileURLToPath } from 'node:url'
import { test, expect } from '@playwright/test'
import { installBridge } from './bridge.js'

// Fire a cancelable event carrying dataTransfer.types=['Files'] on window; report defaultPrevented.
async function fire(page, type) {
  return page.evaluate((type) => {
    const e = new Event(type, { bubbles: true, cancelable: true })
    Object.defineProperty(e, 'dataTransfer', { value: { types: ['Files'], files: [] } })
    window.dispatchEvent(e)
    return e.defaultPrevented
  }, type)
}

test.describe('drop guard (no drag-and-drop navigation)', () => {
  test('PDF-Tool window cancels dragover and drop', async ({ page }) => {
    await page.goto('/pdf-tool.html?file=/spike-link.pdf')
    // The guard is installed at module load, independent of PDF rendering.
    await page.waitForLoadState('load')
    expect(await fire(page, 'dragover')).toBe(true)
    expect(await fire(page, 'drop')).toBe(true)
  })

  test('organizer window cancels dragover and drop', async ({ page }) => {
    await installBridge(page)
    await page.goto('/')
    await expect(page.locator('body')).toBeVisible()
    expect(await fire(page, 'dragover')).toBe(true)
    expect(await fire(page, 'drop')).toBe(true)
  })

  test('a real file dropped on the row of a running import neither navigates nor imports', async ({ page, context }) => {
    await installBridge(page)
    await page.addInitScript(() => {
      const { api } = window.pywebview
      window.pywebview = { api: new Proxy({}, { get: (_t, p) => (p === 'import_bytes'
        ? () => new Promise(() => {}) : api[p]) }) } // an import that takes long
    })
    await page.goto('/')
    await expect(page.getByText('beta')).toBeVisible()
    await page.evaluate(() => {
      const dataTransfer = new DataTransfer()
      dataTransfer.items.add(new File(['x'], 'gross.docx'))
      window.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer }))
    })
    const box = await page.locator('.row.pending').boundingBox()
    const opened = []
    context.on('page', (p) => opened.push(p.url()))
    const url = page.url()
    const cdp = await context.newCDPSession(page)
    const data = { items: [], files: [fileURLToPath(import.meta.url)], dragOperationsMask: 1 }
    for (const type of ['dragEnter', 'dragOver', 'dragOver', 'drop']) {
      await cdp.send('Input.dispatchDragEvent', { type, x: box.x + 60, y: box.y + box.height / 2, data })
      await page.waitForTimeout(100)
    }
    await page.waitForTimeout(500)
    expect(opened).toEqual([])
    expect(page.url()).toBe(url)
    await expect(page.locator('.row.pending')).toHaveCount(1)
  })
})
