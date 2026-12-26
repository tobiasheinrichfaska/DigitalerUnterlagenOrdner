> **Erledigt/abgelöst** durch [`UEBERGABE_2026-12-26.md`](UEBERGABE_2026-12-26.md).

# Übergabe 2026-12-25 — BelegTool: Audit-Schleifen, Runde 21 → Claude Code im Web

> Für: die nächste Claude-Code-Sitzung im Web (claude.ai/code) zu diesem Repo.
> Vorher lesen: `CLAUDE.md` (Projekt) und die Workspace-Regeln, auf die sie verweist.

## 1. Stand

- **`test`** = `df8178d` (Merge von PR #110, Audit-Runde 20). CI auf #110 grün: 16 bestanden + 1 übersprungen
  (die manuelle PyInstaller-Prüfung; das ist normal).
- **`master`** wurde in dieser Arbeitsphase nicht angefasst. `test` → `master` **nur auf Tobias' Wort**.
- **Zweig `fix/audit-runde21`** (gepusht, **noch kein Pull Request**) mit den Fixes aus Runde 21:
  - `webui/src/help/content.js`: Die Hilfe zum Rechtsklick-Menü nannte „Drehen“ / „rotate“, das Menü hat
    aber keinen solchen Eintrag. Das Wort ist gestrichen, dazu ein Satz: Drehen geht mit ↺ / ↻ über der
    Vorschau (de + en).
    Test: `content.test.js` „the right-click help names only entries the context menu really has“. Der Test
    liest die `t('…')`-Beschriftungen aus `ContextMenu.jsx`. Am alten Text war er rot (bei „Drehen“).
  - `manual_tests/11_schwaerzen.md` MT-S5: Gestrichen ist der Halbsatz „die Datei ist größer als bei der
    Schwärzung nur der betroffenen Seite“. Es gab keine Vergleichsfassung, er war also nicht prüfbar.
    Test: `tests/test_testkit.py` `test_no_case_expects_a_file_size_it_never_measures` plus eine
    synthetische Gegenprobe. Am alten Text war er rot (MT-S5).
  - Das Testpaket ist neu gebaut: Manifest und MT-S5-PDF. Ein MT-12b-PDF hatte Edge ohne Quelländerung neu
    gedruckt; es ist zurückgesetzt.
- **Lokal gelaufen auf diesem Stand (Windows):**
  - pytest Teil `test_[a-b]*` 393 bestanden / 1 übersprungen; Teil `test_[c-f]*` 520 bestanden.
  - Die Teile `[g-o]`, `[p-r]` und `[s-z]` sowie vitest, eslint und Playwright sind **nicht** komplett
    gelaufen, weil die Arbeit hier angehalten wurde. Gezielt gelaufen: `content.test.js` und die
    Größenprüfungen von `test_testkit.py`.
  - **Das Gate ist also offen.** Es gilt die CI im Pull Request (Windows-Matrix).

## 2. Nächste Schritte (in dieser Reihenfolge)

1. **Pull Request `fix/audit-runde21` → `test`** öffnen, auf grüne CI warten (16 bestanden + 1
   übersprungen), dann mergen. Eine Cloud-Sitzung darf in `test` mergen, sobald die Prüfungen grün sind.
2. **Dependabot-Pull-Requests gegen `test` bündeln.** Auftrag von Tobias: „übernimm die Dependabot-PRs
   gebündelt“. Ein Zweig von `test`, die grünen PRs hineinmergen, ein Sammel-PR nach `test`:
   - Grün waren: #107 pypdf 7.4.2, #106 vite 8.4.5, #105 pikepdf 10.18.5, #104 user-event 14.6.15,
     #103 cryptography 51.0.1, #102 eslint 10.17.0, #100 @types/react 19.3.4.
   - **#98 und #99** (codeql-action init bzw. analyze 4.39.7): einzeln sind die analyze-Jobs rot. Beide
     müssen vermutlich **zusammen** auf dieselbe Version, also beide in den Sammelzweig und die CI prüfen.
   - **#101 pymupdf 2.3**, eigene Untersuchung nötig: `test_samples_are_reproducible` schlägt unter Windows
     fehl („Formular_Antrag.pdf ändert sich von Lauf zu Lauf“, MuPDF 1.28.7). PyMuPDF ist nur
     Dev-/Testpaket-Abhängigkeit (`requirements-dev.txt`, Fixture-Erzeuger).
   - **#108 jsdom 31.3.0**, untersuchen: ein vitest-Timeout unter Windows im Test „focus lands on the panel
     after the result of „Auf Original anwenden…“ is closed“ (5118 ms; ubuntu bestand).
3. **Audit-Schleife fortsetzen.** Auftrag von Tobias: kleine Audits → Widerlegung → Behebung → kleine
   Audits; wenn nichts mehr gefunden wird, große Audits.
   - Runde 21 brachte: Python/CI **0 Befunde**, UI/Doku 2 × Low (oben behoben).
   - Bisher hatte jede Runde Befunde (R14–R21). Als „nichts mehr gefunden“ gilt am besten: zwei Runden
     hintereinander ohne Befund. Danach ein großes Audit (`/audit`-Umfang über alles Neue gegenüber
     `master`).
   - Bewährtes Muster für kleine Audits:
     - zwei Opus-Agenten nur lesend, einer für Python/CI, einer für UI/Doku/manual_tests;
     - Bericht auf Deutsch, unter 600 Wörtern, Tabelle Schwere / Datei:Zeile / Fix / warum nicht widerlegt;
     - im Prompt die Liste der akzeptierten Punkte, siehe Known Limitations in `CLAUDE.md`;
     - jeden Befund selbst am Code nachprüfen, dann test-first beheben und zeigen, dass der Test am alten
       Stand rot war (oder eine Mutationsprobe).

## 3. Regeln, die hier besonders zählen

- Zweigregel: eigener Zweig von `test` → PR nach `test` → `test` → `master` nur durch Tobias.
- **Nie `build.ps1` im Haupt-Checkout.** Es löscht `dist` samt der echten `datev.config.json`, und die
  enthält ein Kennwort. (In der Cloud gibt es sie ohnehin nicht. Trotzdem: nichts aus `dist/` und nichts
  aus `Beta-Feedback/` ins Repo.)
- Keine echte DATEV-Umgebung, keine Zugangsdaten in Commits.
- Jeder gefundene Fehler bekommt einen Test, der am alten Code rot ist.
- Grün meldet nur, wer das ganze Gate in **dieser** Sitzung hat laufen sehen. Zahlen nie übernehmen.

## 4. Was in der Cloud nicht geht (Linux, kein Edge, kein Office)

- **Testpaket neu bauen** (`scripts/build_testkit.py`) braucht Windows + Microsoft Edge. Wird eine
  `manual_tests/*.md` geändert, wird `test_kit_on_disk_matches_the_sources` rot, bis jemand am PC das Paket
  neu baut.
  - Also manual_tests-Änderungen sammeln und Tobias um einen PC-Lauf bitten, oder sie bewusst am PC machen.
  - Bekannte Eigenheit beim PC-Lauf: Edge druckt manche PDFs ohne Quelländerung neu (MT-12b, MT-09b,
    MT-DATEV-05, MT-01, DATEV-07). Solche PDFs per `git checkout --` zurücksetzen und `test_testkit.py`
    erneut laufen lassen.
- Office-Golden-Tests, COM, Datei-Lock, WebView2: nur Windows. Unter Linux werden sie übersprungen, das ist
  kein Bestehen. Maßgeblich ist die Windows-CI.
- PDF-Fixtures liegen in Git LFS (`git lfs pull`), sonst schlägt `tests/helpers.create_valid_pdf` laut fehl.
- Hinweis: Dieses Projekt ist in der Workspace-Liste (noch) nicht als „Cloud-Projekt“ eingetragen
  (*Division of work*). Ob das jetzt so wird, entscheidet Tobias.

## 5. Offene Entscheidungen bei Tobias

- `max_pages` für belegtool-compress.
- Privates Begleit-Repo `DigitalerUnterlagenOrdner-privat` (für Dateien, die nicht öffentlich sein sollen).
- `test` → `master` nach seinen Handtests.
- Vor dem nächsten Release: Version auf 3.12.0 anheben (dann alle Testpaket-PDFs neu, am PC).
- Kleinere Reste:
  - die deutschen Office-Meldungen fehlen noch in `en.js` (akzeptiert);
  - optional `import pymupdf` statt `fitz` in den Test-/Skript-Helfern (FutureWarning).
