// Component tests for the export-options dialog: the tag-index branch (offered
// only when the document has tags), the TOC→TOC-links dependency, and the
// option object handed back on confirm. Renders without a LanguageProvider →
// German source strings.
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import { ExportDialog } from './ExportDialog'

afterEach(cleanup)

const renderDialog = (props = {}) => {
  const onChoose = vi.fn()
  const onCancel = vi.fn()
  render(<ExportDialog hasTags={false} onChoose={onChoose} onCancel={onCancel} {...props} />)
  return { onChoose, onCancel }
}

describe('ExportDialog — tag index gating', () => {
  it('disables and unchecks the tag index when the document has no tags', () => {
    renderDialog({ hasTags: false })
    const idx = screen.getByLabelText('Stichwortverzeichnis (nach Tags)')
    expect(idx).toBeDisabled()
    expect(idx).not.toBeChecked()
  })

  it('enables and pre-checks the tag index when the document has tags', () => {
    renderDialog({ hasTags: true })
    const idx = screen.getByLabelText('Stichwortverzeichnis (nach Tags)')
    expect(idx).toBeEnabled()
    expect(idx).toBeChecked()
  })

  it('never reports index:true when there are no tags, even if the box could be ticked', () => {
    const { onChoose } = renderDialog({ hasTags: false })
    fireEvent.click(screen.getByText('Exportieren'))
    expect(onChoose).toHaveBeenCalledWith(expect.objectContaining({ index: false }))
  })
})

describe('ExportDialog — TOC ⇒ TOC-links dependency', () => {
  it('disables the TOC-links sub-option when TOC is turned off, and zeroes toc_links', () => {
    const { onChoose } = renderDialog()
    // two checkboxes share this label (TOC links + index links); the first is TOC's
    const tocLinks = screen.getAllByLabelText('mit anklickbaren Links')[0]

    // turn TOC off → the links sub-checkbox becomes disabled
    fireEvent.click(screen.getByLabelText('Inhaltsverzeichnis'))
    expect(tocLinks).toBeDisabled()

    fireEvent.click(screen.getByText('Exportieren'))
    expect(onChoose).toHaveBeenCalledWith(
      expect.objectContaining({ toc: false, toc_links: false }),
    )
  })
})

describe('ExportDialog — confirm / cancel', () => {
  it('returns the full default option set on Exportieren', () => {
    const { onChoose } = renderDialog({ hasTags: true })
    fireEvent.click(screen.getByText('Exportieren'))
    expect(onChoose).toHaveBeenCalledWith({
      toc: true, toc_links: true, index: true, index_links: true, bookmarks: true,
      split_pages: null, split_level: 'top', to_datev: false,
    })
  })

  it('returns the split threshold + level when splitting is enabled (#13)', () => {
    const { onChoose } = renderDialog()
    fireEvent.click(screen.getByLabelText('In mehrere Dateien aufteilen'))
    const num = document.querySelector('.exp-num')
    fireEvent.change(num, { target: { value: '50' } })
    fireEvent.change(document.querySelector('.exp-level'), { target: { value: 'folder' } })
    fireEvent.click(screen.getByText('Exportieren'))
    expect(onChoose).toHaveBeenCalledWith(
      expect.objectContaining({ split_pages: 50, split_level: 'folder' }),
    )
  })

  it('greys out index + bookmarks while splitting but still sends them: they count if it stays one file', () => {
    const { onChoose } = renderDialog({ hasTags: true })  // index + bookmarks on by default
    fireEvent.click(screen.getByLabelText('In mehrere Dateien aufteilen'))
    expect(screen.getByLabelText('Stichwortverzeichnis (nach Tags)')).toBeDisabled()
    expect(screen.getByLabelText('PDF-Lesezeichen (Seitenleiste)')).toBeDisabled()
    fireEvent.click(screen.getByText('Exportieren'))
    expect(onChoose).toHaveBeenCalledWith(expect.objectContaining({ index: true, index_links: true, bookmarks: true }))
  })

  it('never sends a part size below one page (audit round 76)', () => {
    const { onChoose } = renderDialog()
    fireEvent.click(screen.getByLabelText('In mehrere Dateien aufteilen'))
    fireEvent.change(document.querySelector('.exp-num'), { target: { value: '-5' } })
    fireEvent.click(screen.getByText('Exportieren'))
    expect(onChoose).toHaveBeenCalledWith(expect.objectContaining({ split_pages: 1 }))
  })

  it('keeps split_pages null while splitting is off', () => {
    const { onChoose } = renderDialog()
    fireEvent.click(screen.getByText('Exportieren'))
    expect(onChoose).toHaveBeenCalledWith(expect.objectContaining({ split_pages: null }))
  })

  it('an emptied part size counts as the 100 pages it began with (audit round 90)', () => {
    const { onChoose } = renderDialog()
    fireEvent.click(screen.getByLabelText('In mehrere Dateien aufteilen'))
    fireEvent.change(document.querySelector('.exp-num'), { target: { value: '' } })
    fireEvent.click(screen.getByText('Exportieren'))
    expect(onChoose).toHaveBeenCalledWith(expect.objectContaining({ split_pages: 100 }))
  })

  it('cancels via the button, the backdrop, and Esc, each once', () => {
    const { onCancel } = renderDialog()
    fireEvent.click(screen.getByText('Abbrechen'))
    expect(onCancel).toHaveBeenCalledTimes(1)
    fireEvent.click(document.querySelector('.modal-backdrop'))
    expect(onCancel).toHaveBeenCalledTimes(2)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onCancel).toHaveBeenCalledTimes(3)
  })

  it('selecting text and letting go beside the dialog does not close it (audit round 90)', () => {
    const { onCancel } = renderDialog()
    const backdrop = document.querySelector('.modal-backdrop')
    fireEvent.mouseDown(document.querySelector('.exp-num'))
    fireEvent.click(backdrop) // the browser reports the click on what both ends have in common
    expect(onCancel).not.toHaveBeenCalled()
    fireEvent.mouseDown(backdrop)
    fireEvent.click(backdrop)
    expect(onCancel).toHaveBeenCalledTimes(1)
  })

  describe('DATEV export option (#export-to-DATEV, same client)', () => {
    it('is hidden unless datevAvailable', () => {
      renderDialog({ datevAvailable: false })
      expect(screen.queryByLabelText('Nach DATEV ablegen (gleicher Mandant)')).toBeNull()
    })

    it('defaults off → to_datev false on confirm', () => {
      const { onChoose } = renderDialog({ datevAvailable: true })
      expect(screen.getByLabelText('Nach DATEV ablegen (gleicher Mandant)')).not.toBeChecked()
      fireEvent.click(screen.getByText('Exportieren'))
      expect(onChoose).toHaveBeenCalledWith(expect.objectContaining({ to_datev: false }))
    })

    it('checking it sets to_datev true (and still carries split options)', () => {
      const { onChoose } = renderDialog({ datevAvailable: true })
      fireEvent.click(screen.getByLabelText('Nach DATEV ablegen (gleicher Mandant)'))
      fireEvent.click(screen.getByLabelText('In mehrere Dateien aufteilen'))
      fireEvent.click(screen.getByText('Exportieren'))
      expect(onChoose).toHaveBeenCalledWith(
        expect.objectContaining({ to_datev: true, split_pages: 100 }))
    })
  })
})
