Fix rules (repo /home/user/DigitalerUnterlagenOrdner, Linux container):
- Python: S=/tmp/claude-0/-home-user-DigitalerUnterlagenOrdner/7bd9704f-a007-57c0-a0ed-192ce8c47740/scratchpad ; use $S/venv/bin/python -m pytest -q -p no:cacheprovider --continue-on-collection-errors  (Windows-only failures/collection errors are known baseline, see $S/audit/baseline.md).
- Frontend: cd webui && npm run lint && npm test (vitest; NO vi.mock, see CLAUDE.md).
- For each CONFIRMED finding in your verdict file(s): write the failing regression test FIRST, see it fail, then minimal fix, see it pass. Skip REFUTED/UNCERTAIN. Do not widen scope, no refactors.
- Only edit files in your owned area (below). Other agents edit other files in parallel in the same tree. Do NOT git commit/push/stash/checkout.
- New user-visible strings: de literal in t() + en.js entry + bump key-count in i18n.test.js + add to PENDING_TRANSLATIONS (CLAUDE.md i18n policy).
- Finish by running the tests of your area (full pytest or vitest for your layer) and report ONE paragraph max 6 lines: fixed ids, skipped ids with reason, test counts vs baseline. Write detail to $S/audit/fixlog_<area>.md.
