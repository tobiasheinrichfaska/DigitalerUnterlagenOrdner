// Re-entrancy guard for an async action (audit r7 D2): while a call is pending, further
// calls are ignored (resolve undefined) — e.g. a double-click on „Nach DATEV ablegen" must
// not start a second filing (DokAb has no rollback → duplicate documents).
export function exclusive(fn) {
  let running = false
  return (...args) => {
    if (running) return Promise.resolve(undefined)
    running = true
    let r
    try { r = fn(...args) } catch (e) { running = false; throw e }
    return Promise.resolve(r).finally(() => { running = false })
  }
}
