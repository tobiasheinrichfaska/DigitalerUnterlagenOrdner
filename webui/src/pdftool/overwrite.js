// „Speichern“ of a directly opened PDF. The core decides when a confirmation is needed
// ('confirm_overwrite'); this only forwards the user's choice. `ask(info)` resolves to
// 'overwrite' | 'saveas' | null.
export async function savePdf({ bridge, session, b64, ask }) {
  let res = await bridge.save_pdf_bytes(session, b64)
  if (res?.code === 'no_path') res = await bridge.save_pdf_as(session, b64) // opened with damage
  while (res && res.code === 'confirm_overwrite') {
    const choice = await ask(res)
    if (choice === 'overwrite') return bridge.overwrite_original_pdf(session, res.path, b64)
    if (choice !== 'saveas') return { ok: false, error: 'cancelled' }
    res = await bridge.save_pdf_as(session, b64)  // picking the original again asks again
  }
  return res
}
