import { expect } from './fixture.js'

export const row = (page, name) => page.getByRole('treeitem').filter({ hasText: name })
export const title = (page) => page.getByRole('heading', { level: 1 })
export const save = (page) => page.getByRole('button', { name: 'Speichern', exact: true })

// first window, empty document
export async function start(host) {
  const page = await host.open('w1')
  await expect(page.getByRole('button', { name: 'Importieren' })).toBeVisible()
  return page
}

// „📂 Öffnen“ with a generated sample from the manual-test kit
export async function openSample(host, page, name) {
  await host.sample(name)
  await host.chooseFiles([name])
  await page.getByRole('button', { name: 'Öffnen', exact: true }).click()
  await expect(title(page)).toContainText(name.replace(/\.\w+$/, ''))
}

export async function importSamples(host, page, names) {
  for (const name of names) await host.sample(name)
  await host.chooseFiles(names)
  await page.getByRole('button', { name: 'Importieren' }).click()
  for (const name of names) await expect(row(page, name.replace(/\.\w+$/, ''))).toBeVisible()
}

export async function rename(page, from, to) {
  await row(page, from).click({ button: 'right' })
  page.once('dialog', (d) => d.accept(to)) // window.prompt
  await page.getByRole('menuitem', { name: 'Umbenennen' }).click()
  await expect(row(page, to)).toBeVisible()
  await expect(title(page)).toContainText('•')
}

export async function openInPdfTool(host, page, name) {
  await row(page, name).click({ button: 'right' })
  await page.getByRole('menuitem', { name: 'Im PDF-Tool öffnen' }).click()
  const tool = await host.openNewWindow()
  // poll the reason too: a failed load then shows up in the report, not only a disabled button
  await expect.poll(() => tool.page.evaluate(() => (window.__viewerDocReady ? 'ready'
    : window.__viewerError || document.getElementById('pdf-status').textContent || 'loading'))).toBe('ready')
  await expect(tool.page.locator('#btn-save')).toBeEnabled()
  return tool
}

export async function saveInPdfTool(host, tool) {
  // the host then tells the organizer to re-read its document; that arrives later and
  // clears its notice, so it must be through before the test goes on
  const refreshed = host.opened.get('w1').waitForResponse((r) => r.url().endsWith('/api/doc_state'))
  await tool.page.locator('#btn-save').click()
  await expect(tool.page.locator('#pdf-status')).toHaveText('Gespeichert ✓')
  await expect.poll(async () => (await host.window(tool.uid)).dirty).toBe(false)
  await (await refreshed).finished()
}

// depth-first leaves of the /JSONStructure tree, each with the pages it owns
export function leaves(file) {
  const out = []
  let next = 0
  const walk = (node) => {
    if (!node.is_folder) {
      out.push({ ...node, pages: file.pages.slice(next, next + node.pdf_length) })
      next += node.pdf_length
    }
    node.children.forEach(walk)
  }
  walk(file.tree)
  expect(next, 'pages in the file match the structure').toBe(file.pages.length)
  return out
}
