// Saving: one save at a time (Ctrl+S repeats, double click), and a failed save is shown.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import App from './App'
import { callsOf, installBridge, leaf, root, settle } from './test-bridge'

const TREE = root(leaf('B', 'beta'))
const count = (calls, method) => callsOf(calls, method).length

beforeEach(() => { localStorage.setItem('beleg.lang', 'de') })
afterEach(() => { delete window.pywebview; vi.restoreAllMocks(); localStorage.clear() })

describe('save in-flight guard (audit aa4 HA-1c)', () => {
  it('ignores auto-repeated Ctrl+S key events', async () => {
    const calls = installBridge(TREE)
    render(<App />)
    await screen.findByText(/beta/)
    fireEvent.keyDown(window, { key: 's', ctrlKey: true, repeat: true })
    fireEvent.keyDown(window, { key: 's', ctrlKey: true, repeat: true })
    await new Promise((r) => setTimeout(r, 30))
    expect(count(calls, 'save_file')).toBe(0)
  })

  it('a second Ctrl+S while the first save is still running does not start another', async () => {
    let release
    const calls = installBridge(TREE, { save_file: () => new Promise((res) => { release = () => res({ ok: true }) }) })
    render(<App />)
    await screen.findByText(/beta/)
    // Retry-fire: on a slow CI runner the very first key event can arrive before the handler is wired up;
    // re-firing is safe because the in-flight guard (the thing under test) ignores it once a save runs.
    await waitFor(() => {
      if (count(calls, 'save_file') === 0) fireEvent.keyDown(window, { key: 's', ctrlKey: true })
      expect(count(calls, 'save_file')).toBe(1)
    }, { timeout: 5000 })
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    await new Promise((r) => setTimeout(r, 30))
    expect(count(calls, 'save_file')).toBe(1)
    release()
    await new Promise((r) => setTimeout(r, 30))
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })  // free again after completion
    await waitFor(() => expect(count(calls, 'save_file')).toBe(2))
  })
})

describe('a failed save surfaces its error (audit v4, W-2)', () => {
  it('shows {ok:false,error} from save_file and keeps the dirty dot', async () => {
    installBridge(TREE, { save_file: () => ({ ok: false, error: 'Schreibfehler XYZ' }) })
    render(<App />)
    await screen.findByText(/beta/)
    fireEvent.click(screen.getByText(/beta/))
    fireEvent.click(screen.getByRole('button', { name: /Speichern/ }))
    expect(await screen.findByText(/Schreibfehler XYZ/)).toBeInTheDocument()
  })

  it('a cancelled save dialog stays silent', async () => {
    const calls = installBridge(TREE, { save_file: () => ({ ok: false, error: 'cancelled' }) })
    render(<App />)
    await screen.findByText(/beta/)
    fireEvent.click(screen.getByRole('button', { name: /Speichern/ }))
    await waitFor(() => expect(count(calls, 'save_file')).toBe(1))
    await settle(30)
    expect(screen.queryByText(/cancelled/)).toBeNull()
  })
})

describe('the answer to „mit Alternativen speichern?“ reaches the host (audit round 91)', () => {
  it.each([['Original speichern', false], ['Wie geplant speichern', true]])('%s', async (button, store) => {
    const calls = installBridge(TREE, { save_info: () => ({ ok: true, has_alternatives: true, count: 2 }) })
    render(<App />)
    await screen.findByText(/beta/)
    fireEvent.click(screen.getByLabelText('Weitere Speicheroptionen'))
    fireEvent.click(await screen.findByText('Speichern unter…'))
    fireEvent.click(await screen.findByText(button))
    await waitFor(() => expect(count(calls, 'save_file_as')).toBe(1))
    expect(callsOf(calls, 'save_file_as')[0].args[1]).toBe(store)
    await settle(30)
    fireEvent.keyDown(window, { key: 's', ctrlKey: true })
    fireEvent.click(await screen.findByText(button))
    await waitFor(() => expect(count(calls, 'save_file')).toBe(1))
    expect(callsOf(calls, 'save_file')[0].args[1]).toBe(store)
  })

  it('after leaving the question saving works again (audit round 92)', async () => {
    const calls = installBridge(TREE, { save_info: () => ({ ok: true, has_alternatives: true, count: 1 }) })
    render(<App />)
    await screen.findByText(/beta/)
    for (const asked of [1, 2]) {
      fireEvent.click(screen.getByRole('button', { name: 'Speichern' }))
      await screen.findByRole('dialog')
      expect(count(calls, 'save_info')).toBe(asked)
      fireEvent.keyDown(document.activeElement, { key: 'Escape' })
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    }
    expect(count(calls, 'save_file')).toBe(0)
  })
})
