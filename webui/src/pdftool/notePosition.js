// Where an opened note begins. PDF.js (6.5) places its editor by `textPosition`, the smallest x and y of the
// text in the rectangle of the note. That is the LAST line where the lines run down or to the left, so a note
// of several lines moved by the others at every edit; and on a sheet turned by 270° the edge that /CropBox cuts
// off was counted the wrong way (audit round 97). Pure: changes only `textPosition` of the notes it is given.

const LINE = 1.35 // PDF.js writes the lines of a note this many letter sizes apart

/** `data`: what `getAnnotations` answers for one note; `bottom`: the lower edge of the visible page. */
export function correctNotePosition(data, bottom = 0) {
  const { textPosition, textContent, rect, hasAppearance } = data
  if (data.subtype !== 'FreeText' || !textPosition || !textContent?.length) return data
  const size = data.defaultAppearanceData?.fontSize || 10
  const last = Math.max(0, textContent.findLastIndex((line) => line)) // empty lines at the end have no place
  // without an appearance of its own the note already comes with the place of its first line
  const back = hasAppearance ? last * LINE * size : 0
  // other programs set the lines closer: the first one is never above the upper edge of the note
  const first = (place, room) => (back ? Math.max(place, Math.min(place + back, room - size)) : place)
  const [x, y] = textPosition
  const width = rect[2] - rect[0], height = rect[3] - rect[1]
  if (!data.rotation) data.textPosition = [x, first(y, height)]
  // PDF.js adds this y where it has to take it off: mirrored about the height and the edge cut off
  if (data.rotation === 270) data.textPosition = [first(x, width), 2 * (height + bottom) - y]
  return data
}
