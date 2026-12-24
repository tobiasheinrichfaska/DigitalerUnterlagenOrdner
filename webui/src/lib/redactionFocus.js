// Where focus goes when the opener (a panel button) is disabled or gone after the dialog closed: the
// redaction panel while it is still open, otherwise the selected tree row (the copy was selected).
export function redactionFocusTarget() {
  return document.querySelector('[data-testid="redact-panel"]')
    ?? document.querySelector('[role="tree"] [role="treeitem"][aria-selected="true"]')
}
