import { readFileSync } from 'node:fs'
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

// An edit, undo or save is still on its way while the app is marked busy. A save clicked
// then can reach the host before it, and the old title and notice look like the result.
export const idle = (page) => expect(page.locator('.app.busy')).toHaveCount(0)

// 💾 and, if the document has computed alternatives, „Wie geplant speichern“. Returns only
// after this save's own response: a clean title or an older „Gespeichert“ proves nothing.
export async function saveDocument(page) {
  await idle(page)
  let written = false
  const onResponse = (r) => { if (r.url().endsWith('/api/save_file')) written = true }
  page.on('response', onResponse)
  await save(page).click()
  const planned = page.getByRole('button', { name: 'Wie geplant speichern' })
  await expect.poll(async () => {
    if (await planned.isVisible()) await planned.click()
    return written
  }).toBe(true)
  page.off('response', onResponse)
  await idle(page)
  await expect(title(page)).not.toContainText('•')
  await expect(page.locator('.notice')).toContainText('Gespeichert')
}

// the saved tree as pre-order paths; folders end in "/"
export function paths(file) {
  const walk = (node, prefix) => node.children.flatMap((c) => (c.is_folder
    ? [`${prefix}${c.name}/`, ...walk(c, `${prefix}${c.name}/`)]
    : [prefix + c.name]))
  return walk(file.tree, '')
}

export const undo = (page) => page.getByRole('button', { name: 'Rückgängig' })
export const selected = (page) => page.locator('[role="treeitem"][aria-selected="true"]')

export async function select(page, ...names) {
  await row(page, names[0]).click()
  for (const name of names.slice(1)) await row(page, name).click({ modifiers: ['Control'] })
  await expect(selected(page)).toHaveCount(names.length)
}

export async function menu(page, name, item) {
  await row(page, name).click({ button: 'right' })
  await page.getByRole('menuitem', { name: item, exact: true }).click()
}

// --- HTML5 drag and drop (the mouse API does not start one) ---------------------
const Y = { before: () => 2, into: (h) => h / 2, after: (h) => h - 2 }
const INDENT = 18

export async function point(page, name, zone, level = null) {
  const box = await row(page, name).boundingBox()
  const tree = await page.locator('ul.tree').boundingBox()
  return {
    clientX: level === null ? box.x + box.width / 2 : tree.x + level * INDENT + 4,
    clientY: box.y + Y[zone](box.height),
  }
}

export async function startDrag(page, name) {
  const dataTransfer = await page.evaluateHandle(() => new DataTransfer())
  await row(page, name).dispatchEvent('dragstart', { dataTransfer })
  return dataTransfer
}

// an OS file drag carrying generated samples (read from the shim's work directory)
export async function fileDrag(host, page, names) {
  const files = []
  for (const name of names) files.push({ name, b64: readFileSync(await host.sample(name)).toString('base64') })
  return page.evaluateHandle((list) => {
    const transfer = new DataTransfer()
    for (const { name, b64 } of list) {
      transfer.items.add(new File([Uint8Array.from(atob(b64), (c) => c.charCodeAt(0))], name))
    }
    return transfer
  }, files)
}

export const over = (page, name, dataTransfer, at) => row(page, name).dispatchEvent('dragover', { dataTransfer, ...at })
export async function drop(page, name, dataTransfer, at) {
  await row(page, name).dispatchEvent('drop', { dataTransfer, ...at })
  // a row that looks moved may have looked so before: the next step needs the new tree
  await idle(page)
}

export async function dragTo(page, from, to, zone, level = null) {
  const transfer = await startDrag(page, from)
  const at = await point(page, to, zone, level)
  await over(page, to, transfer, at)
  await drop(page, to, transfer, at)
}

// „Speichern unter…“ (the title only follows the file name for an untitled document)
export async function saveAs(host, page, name) {
  await idle(page)
  await host.chooseFiles([name])
  await page.getByRole('button', { name: 'Weitere Speicheroptionen' }).click()
  await page.getByRole('menuitem', { name: 'Speichern unter…' }).click()
  const planned = page.getByRole('button', { name: 'Wie geplant speichern' })
  await expect.poll(async () => {
    if (await planned.isVisible()) await planned.click()
    return (await host.files()).includes(name)
  }).toBe(true)
  await idle(page)
  await expect(title(page)).not.toContainText('•')
  await expect(page.locator('.notice')).toContainText('Gespeichert')
  await expect.poll(async () => (await host.window('w1')).dirty).toBe(false)
}
