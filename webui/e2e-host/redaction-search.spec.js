// Manual case MT-S10 against the real HostApi/CoreApi: pattern search on a real PDF, proposals,
// the confirmation dialog, and a second search that finds nothing because the page is an image now.
import { test, expect } from './fixture.js'
import { row, start } from './helpers.js'

test.use({ locale: 'de-DE' })

const TEXT = [
  'IBAN DE89 3704 0044 0532 0130 00',
  'Telefon (0721) 1234-0 / (0721) 1234-99',
  'geb. 12.03.1980',
].join('\n')

test('MT-S10: search, untick one hit, redact the rest after the confirmation', async ({ host }) => {
  const page = await start(host)
  const transfer = await page.evaluateHandle((text) => {
    const data = new DataTransfer()
    data.items.add(new File([text], 'Kontakt.txt', { type: 'text/plain' }))
    return data
  }, TEXT)
  const header = page.getByRole('heading', { level: 1 })
  await header.dispatchEvent('dragover', { dataTransfer: transfer })
  await header.dispatchEvent('drop', { dataTransfer: transfer })
  await row(page, 'Kontakt').click()
  await page.getByRole('button', { name: 'Schwärzen', exact: true }).click()
  await page.getByRole('button', { name: 'Treffer suchen' }).click()

  const hits = page.getByTestId('search-hit')
  await expect(hits).toHaveCount(3) // two phone numbers in one line are one hit over both
  await expect(page.getByTestId('redact-bar')).toHaveCount(3)
  await expect(hits.nth(1)).toContainText('0721) 1234-99')
  await hits.filter({ hasText: 'Geburtsdatum' }).getByRole('checkbox').uncheck()
  await expect(page.getByTestId('redact-bar')).toHaveCount(2)

  await page.getByRole('button', { name: 'Auf Original anwenden…' }).click()
  await page.getByRole('button', { name: 'Unwiderruflich schwärzen' }).click()
  await page.getByRole('dialog', { name: 'Geschwärzt' }).getByRole('button', { name: 'Schließen' }).click()

  await page.getByRole('button', { name: 'Treffer suchen' }).click()
  await expect(page.getByTestId('search-status')).toContainText('Keine Treffer gefunden.')
  await expect(page.getByTestId('search-warnings')).toContainText('keine Texterkennung (OCR)')
})
