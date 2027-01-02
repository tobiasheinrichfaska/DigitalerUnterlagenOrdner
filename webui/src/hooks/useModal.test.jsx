// Tests for useModal: focus-on-open, Tab trap, Esc-closes, focus-restore.
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { createRoot } from 'react-dom/client'
import { useModal } from './useModal'

// Minimal dialog fixture that uses the hook
function TestDialog({ onClose }) {
  const ref = useModal({ onClose })
  return (
    <div ref={ref} role="dialog" aria-modal="true" data-testid="dialog">
      <button data-testid="btn1">First</button>
      <button data-testid="btn2">Second</button>
      <button data-testid="btn3">Third</button>
    </div>
  )
}

afterEach(() => { vi.restoreAllMocks() })

describe('useModal — focus on open', () => {
  it('focuses the first focusable element when mounted', () => {
    const onClose = vi.fn()
    render(<TestDialog onClose={onClose} />)
    expect(document.activeElement).toBe(screen.getByTestId('btn1'))
  })
})

describe('useModal — Esc closes', () => {
  it('calls onClose when Escape is pressed', () => {
    const onClose = vi.fn()
    render(<TestDialog onClose={onClose} />)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

describe('useModal — Tab trap', () => {
  it('Tab on the last button wraps to the first', () => {
    const onClose = vi.fn()
    render(<TestDialog onClose={onClose} />)
    screen.getByTestId('btn3').focus()
    expect(document.activeElement).toBe(screen.getByTestId('btn3'))
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: false })
    expect(document.activeElement).toBe(screen.getByTestId('btn1'))
  })

  it('Shift+Tab on the first button wraps to the last', () => {
    const onClose = vi.fn()
    render(<TestDialog onClose={onClose} />)
    screen.getByTestId('btn1').focus()
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true })
    expect(document.activeElement).toBe(screen.getByTestId('btn3'))
  })

  // Audit round 96: without the input in the list the boxes of the export dialog were out of reach for the keyboard.
  it.each([
    ['a box', <input type="checkbox" data-testid="field" />],
    ['a choice', <select data-testid="field" />],
    ['a text', <textarea data-testid="field" />],
    ['a link', <a href="#x" data-testid="field">x</a>],
    ['an area', <div tabIndex={0} data-testid="field" />],
  ])('%s at the beginning is part of the round', (_name, field) => {
    function Dialog() {
      return <div ref={useModal({ onClose: () => {} })} role="dialog">{field}<button data-testid="last">OK</button></div>
    }
    render(<Dialog />)
    expect(document.activeElement).toBe(screen.getByTestId('field'))
    fireEvent.keyDown(window, { key: 'Tab', shiftKey: true })
    expect(document.activeElement).toBe(screen.getByTestId('last'))
    fireEvent.keyDown(window, { key: 'Tab' })
    expect(document.activeElement).toBe(screen.getByTestId('field'))
  })

  it('a dialog that lost the focus (click on its text) takes it back (audit round 90)', () => {
    render(<TestDialog onClose={vi.fn()} />)
    for (const [shiftKey, id] of [[true, 'btn3'], [false, 'btn1']]) {
      document.activeElement.blur()
      expect(document.activeElement).toBe(document.body)
      expect(fireEvent.keyDown(window, { key: 'Tab', shiftKey })).toBe(false) // the browser does not go on itself
      expect(document.activeElement).toBe(screen.getByTestId(id))
    }
  })

  it('between two buttons inside the dialog the browser moves the focus', () => {
    render(<TestDialog onClose={vi.fn()} />)
    screen.getByTestId('btn2').focus()
    for (const shiftKey of [true, false]) expect(fireEvent.keyDown(window, { key: 'Tab', shiftKey })).toBe(true)
  })
})

// Browsers move focus to <body> when the focused button is disabled (Chromium and jsdom >= 31, not at once
// but a moment later). A dialog opened then remembered <body> as "previous focus" and never asked restoreFocus().
describe('useModal — nothing had focus before the dialog', () => {
  it('asks restoreFocus() instead of handing focus back to <body>', () => {
    const panel = document.createElement('section')
    panel.tabIndex = -1
    document.body.appendChild(panel)
    expect(document.activeElement).toBe(document.body)
    const Dialog = () => <div ref={useModal({ onClose: () => {}, restoreFocus: () => panel })}><button>OK</button></div>
    const { unmount } = render(<Dialog />)
    unmount()
    expect(document.activeElement).toBe(panel)
    panel.remove()
  })
})

describe('useModal — focus restore on unmount', () => {
  it('restores focus to the element that had it before the dialog opened', () => {
    const onClose = vi.fn()
    // Create an element outside the dialog that holds focus
    const trigger = document.createElement('button')
    trigger.textContent = 'Open'
    document.body.appendChild(trigger)
    trigger.focus()
    expect(document.activeElement).toBe(trigger)

    const { unmount } = render(<TestDialog onClose={onClose} />)
    // Dialog took focus away from trigger
    expect(document.activeElement).toBe(screen.getByTestId('btn1'))

    // Unmount → focus should return to the trigger
    unmount()
    expect(document.activeElement).toBe(trigger)
    document.body.removeChild(trigger)
  })
})

describe('ExportDialog — uses useModal (smoke)', () => {
  it('Esc calls onCancel', async () => {
    const { ExportDialog } = await import('../ExportDialog')
    const onCancel = vi.fn()
    render(<ExportDialog hasTags={false} onChoose={vi.fn()} onCancel={onCancel} />)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(onCancel).toHaveBeenCalled()
  })
})

describe('useModal — parent re-render keeps focus (F2, audit r1)', () => {
  it('an inline onClose arrow (new identity every render) does not steal focus', () => {
    const Parent = ({ n }) => <TestDialog onClose={() => { void n }} />
    const { rerender } = render(<Parent n={1} />)
    screen.getByTestId('btn3').focus()
    expect(document.activeElement).toBe(screen.getByTestId('btn3'))
    rerender(<Parent n={2} />)
    expect(document.activeElement).toBe(screen.getByTestId('btn3'))
  })
})

describe('useModal — W-6 stable across onClose identity changes', () => {
  it('does not re-focus the first element when the parent re-renders with a new onClose', () => {
    const { rerender } = render(<TestDialog onClose={() => {}} />)
    screen.getByTestId('btn2').focus()
    rerender(<TestDialog onClose={() => {}} />)
    expect(document.activeElement).toBe(screen.getByTestId('btn2'))
  })

  it('Escape calls the LATEST onClose', () => {
    const a = vi.fn(); const b = vi.fn()
    const { rerender } = render(<TestDialog onClose={a} />)
    rerender(<TestDialog onClose={b} />)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(a).not.toHaveBeenCalled()
    expect(b).toHaveBeenCalledTimes(1)
  })
})

// Audit round 24: a result dialog may appear over a dialog that is already open.
describe('useModal — two dialogs at once', () => {
  function Named({ name, onClose }) {
    const ref = useModal({ onClose })
    return <div ref={ref} role="dialog" aria-label={name}><button>{name}</button></div>
  }

  it('Escape closes only the dialog on top, and focus goes back into the one below', () => {
    const closed = []
    const ui = (top) => (
      <>
        <Named name="unten" onClose={() => closed.push('unten')} />
        {top && <Named name="oben" onClose={() => closed.push('oben')} />}
      </>
    )
    const { rerender } = render(ui(false))
    rerender(ui(true))
    expect(document.activeElement.textContent).toBe('oben')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(closed).toEqual(['oben'])
    rerender(ui(false))
    expect(document.activeElement.textContent).toBe('unten')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(closed).toEqual(['oben', 'unten'])
  })

  it('a dialog that opens below another one neither takes the focus nor Escape', () => {
    const closed = []
    const ui = (below) => (
      <>
        {below && <Named key="u" name="unten" onClose={() => closed.push('unten')} />}
        <Named key="o" name="oben" onClose={() => closed.push('oben')} />
      </>
    )
    const { rerender } = render(ui(false))
    rerender(ui(true))
    expect(document.activeElement.textContent).toBe('oben')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(closed).toEqual(['oben'])
  })
})

const busy = (ms) => { const end = performance.now() + ms; while (performance.now() < end) { /* wait */ } }

describe('useModal — on a busy computer (audit round 86)', () => {
  it('the dialog hears Escape as soon as it is on the screen', async () => {
    const Slow = ({ onClose }) => {
      busy(20)  // React then lets other work in before it runs effects
      return <TestDialog onClose={onClose} />
    }
    const onClose = vi.fn()
    const box = document.body.appendChild(document.createElement('div'))
    globalThis.IS_REACT_ACT_ENVIRONMENT = false
    const root = createRoot(box)
    try {
      const shown = new Promise((resolve) => {
        new MutationObserver((_, me) => { me.disconnect(); fireEvent.keyDown(window, { key: 'Escape' }); resolve() }).observe(box, { childList: true })
      })
      root.render(<Slow onClose={onClose} />)
      await shown
      expect(onClose).toHaveBeenCalledTimes(1)
    } finally {
      root.unmount()
      globalThis.IS_REACT_ACT_ENVIRONMENT = true
      box.remove()
    }
  })
})
