// Manual cases 09 MT-51, MT-52, MT-53: PDF-Tool save-back against the real Python API,
// checked in the .belegtool the organizer then writes.
import { test, expect } from './fixture.js'
import { importSamples, leaves, openInPdfTool, openSample, save, saveInPdfTool, start, title } from './helpers.js'

const MAPPE = 'Beispielmappe.belegtool'
const DOC = 'Telefon_2025-01.pdf'
const NOTE = 'Geprüft 27.06.'
const CHANGED = 'Erfasst 28.06.'

const doc = (file) => leaves(file).find((l) => l.name === DOC)
const notes = (file) => leaves(file).flatMap((l) =>
  l.pages.flatMap((p) => p.annotations.map((a) => [l.name, a.type, a.contents.trim()])))

async function addNote(tool) {
  await tool.page.locator('#btn-text').click()
  await expect(tool.page.locator('#btn-text')).toHaveClass(/on/)
  const layer = tool.page.locator('.annotationEditorLayer').first()
  await layer.click({ position: { x: 200, y: 500 } })
  const editor = tool.page.locator('.freeTextEditor [contenteditable="true"]')
  await expect(editor).toBeFocused()
  await tool.page.keyboard.type(NOTE)
}

async function saveOrganizer(page) {
  await save(page).click()
  await expect(page.locator('.notice')).toContainText('Gespeichert')
}

test('09 MT-51: added text is saved into the entry', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  const before = await host.inspect(MAPPE)
  expect(notes(before)).toEqual([])

  const tool = await openInPdfTool(host, page, DOC)
  await addNote(tool)
  await saveInPdfTool(host, tool)
  expect(await host.close(tool.uid)).toBe(true)

  // the organizer shows unsaved changes; the file is only written by its own 💾
  await expect(title(page)).toContainText('•')
  expect((await host.inspect(MAPPE)).sha256).toBe(before.sha256)
  await saveOrganizer(page)
  const saved = await host.inspect(MAPPE)
  expect(notes(saved)).toEqual([[DOC, 'FreeText', NOTE]])
  expect(doc(saved).pages[0].text).toContain('Belegnummer')
})

test('09 MT-52: the added text stays editable after reopening', async ({ host }) => {
  const page = await start(host)
  await openSample(host, page, MAPPE)
  let tool = await openInPdfTool(host, page, DOC)
  await addNote(tool)
  await saveInPdfTool(host, tool)
  expect(await host.close(tool.uid)).toBe(true)
  await saveOrganizer(page)

  // change the same note (not a second one)
  tool = await openInPdfTool(host, page, DOC)
  await tool.page.locator('#btn-text').click()
  const old = tool.page.locator('.freeTextEditor').filter({ hasText: NOTE })
  await expect(old).toBeVisible()
  await old.dblclick()
  await expect(old.locator('[contenteditable="true"]')).toBeFocused()
  await tool.page.keyboard.press('Control+a')
  await tool.page.keyboard.type(CHANGED)
  await expect(tool.page.locator('.freeTextEditor')).toHaveText([CHANGED])

  // KNOWN DEFECT: editing an existing text does not mark the PDF-Tool dirty, so 💾 answers
  // „Keine Änderungen zu speichern.“ and the window closes without asking: the edit is lost.
  // Set only here, so that a failure in the steps above still fails the run. Once fixed this
  // test reports "expected to fail, but passed": remove the next line.
  test.fail(true, 'PDF-Tool: an edited existing text is not saved')
  await tool.page.locator('#btn-save').click()
  await expect(tool.page.locator('#pdf-status')).toHaveText('Gespeichert ✓', { timeout: 5000 })
  expect(await host.close(tool.uid)).toBe(true)
  await saveOrganizer(page)
  expect(notes(await host.inspect(MAPPE))).toEqual([[DOC, 'FreeText', CHANGED]])
})

test('09 MT-53: filled form fields survive saving and reopening', async ({ host }) => {
  const page = await start(host)
  await importSamples(host, page, ['Formular_Antrag.pdf'])

  let tool = await openInPdfTool(host, page, 'Formular_Antrag')
  const name = (p) => p.locator('.annotationLayer input[name="Name"]')
  const box = (p) => p.locator('.annotationLayer input[type="checkbox"]')
  await name(tool.page).fill('Erika Mustermann')
  await box(tool.page).check()
  await saveInPdfTool(host, tool)
  expect(await host.close(tool.uid)).toBe(true)

  tool = await openInPdfTool(host, page, 'Formular_Antrag')
  await expect(name(tool.page)).toHaveValue('Erika Mustermann')
  await expect(box(tool.page)).toBeChecked()
  await name(tool.page).fill('Max Muster') // still editable
  await saveInPdfTool(host, tool)
  expect(await host.close(tool.uid)).toBe(true)

  await host.chooseFiles(['out.belegtool'])
  await saveOrganizer(page)
  const [form] = leaves(await host.inspect('out.belegtool'))
  expect(form.pages[0].fields.Name).toBe('Max Muster')
  expect(form.pages[0].fields.Belege_liegen_bei).toBe('Yes')
  expect(form.pages[0].fields.Strasse).toBe('')
})
