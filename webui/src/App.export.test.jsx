// What an export is asked for and what its answer says (audit round 80).
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'
import { callsOf, folder, installBridge, leaf, root } from './test-bridge'

beforeEach(() => { localStorage.clear() })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks() })

const notice = () => document.querySelector('p.notice').textContent

async function open(answers) {
  const calls = installBridge(root(folder('F', 'Mappe', [leaf('B', 'Quittung'), leaf('C', 'Vertrag')]), leaf('D', 'Brief')), answers)
  render(<App />)
  await screen.findByText(/Quittung/)
  return calls
}

describe('App — PDF export', () => {
  it('„only the chosen entries“ leaves the folder out that was chosen with them', async () => {
    const calls = await open({ export_dialog: () => ({ ok: true, count: 1 }) })
    fireEvent.click(screen.getByText(/Mappe/))
    fireEvent.click(screen.getByText(/Quittung/), { ctrlKey: true })
    vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true) // not the whole folder, only the chosen
    fireEvent.keyDown(window, { key: 'e', ctrlKey: true })
    if (!screen.queryByText('Exportieren')) fireEvent.click(screen.getByRole('button', { name: /^Export/ }))
    fireEvent.click(await screen.findByText('Exportieren'))
    await waitFor(() => expect(callsOf(calls, 'export_dialog')).toHaveLength(1))
    expect(callsOf(calls, 'export_dialog')[0].args[1]).toEqual(['B'])
  })

  it('the button exports what is chosen, and without a choice the whole document', async () => {
    const calls = await open({ export_dialog: () => ({ ok: true, count: 1 }) })
    for (const [n, ids] of [[1, null], [2, ['D']]]) {
      if (ids) fireEvent.click(screen.getByText(/Brief/))
      fireEvent.click(screen.getByRole('button', { name: /^Export/ }))
      fireEvent.click(await screen.findByText('Exportieren'))
      await waitFor(() => expect(callsOf(calls, 'export_dialog')).toHaveLength(n))
      expect(callsOf(calls, 'export_dialog')[n - 1].args[1]).toEqual(ids)
      await waitFor(() => expect(notice()).toMatch(/PDF exportiert \(1 Eintrag\)/))
      await waitFor(() => expect(screen.getByRole('button', { name: /^Export/ })).toBeEnabled())
    }
  })

  it('leaving the file dialog is no error (audit round 92)', async () => {
    const calls = await open({ export_dialog: () => ({ ok: false, error: 'cancelled' }) })
    fireEvent.click(screen.getByRole('button', { name: /^Export/ }))
    fireEvent.click(await screen.findByText('Exportieren'))
    await waitFor(() => expect(callsOf(calls, 'export_dialog')).toHaveLength(1))
    await waitFor(() => expect(screen.getByRole('button', { name: /^Export/ })).toBeEnabled())
    expect(screen.queryByText(/cancelled/)).toBeNull()
  })

  it('what was left out of the file is said with the success', async () => {
    await open({ export_dialog: () => ({ ok: true, count: 2, warning: 'Ohne Seiten übersprungen: Brief' }) })
    fireEvent.click(screen.getByRole('button', { name: /^Export/ }))
    fireEvent.click(await screen.findByText('Exportieren'))
    await waitFor(() => expect(notice()).toMatch(/PDF exportiert \(2 Einträge\) — Ohne Seiten übersprungen: Brief/))
  })
})
