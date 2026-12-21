> **Status 2026-12-20: historisch.** Paket-PRs gemerged bzw. geschlossen, Pakete getaggt (datev-dokab v0.2.0, belegtool-compress v0.2.0, belegtool-archives v0.2.1), Pins und Host-TODOs erledigt, namenlose Anhänge umgesetzt. Noch offen aus §6: Übersetzungsbatch, Windows-ACL beim atomaren Ersetzen, FreeText-Appearance-Streams (PT-3), Windows-Prüfungen. Aktueller Stand: `CLAUDE.md`.

# Übergabe für den nächsten Chat — Stand 2026-11-29 (Audit-Schleife der drei Grundlagen-Repos)

> Erster Schritt im neuen Chat: diese Datei lesen, dann `CLAUDE.md` (Abschnitt „The three separable libraries …").
> Alle Agenten dieser Sitzung wurden gestoppt. **Nichts läuft mehr.** Auf GitHub liegt nur CI-grüner Stand (alle Pushes waren additiv).

## 1. Was ist der Auftrag?

Die drei Grundlagen-Repos (`datev-dokab`, `belegtool-archives`, `belegtool-compress`) wurden in Audit-Runden gehärtet,
bis ein **komplettes Audit ohne Beanstandung** lief (Definition des Eigentümers, siehe CLAUDE.md). Danach: Eigentümer merged +
tagt, Host bumpt die Pins, Host-TODOs, Abschluss-Audit des Hauptrepos.

**Ablauf je Paket (bewährt):** voller Audit (read-only, reproduziert jeden Befund, frische Mutationen in einer Kopie) →
unabhängiger Widerleger (CONFIRMED/REFUTED/ACCEPTED-RISK + minimaler Fix) → Fixer (test-first, nur additive Commits, kein
Rebase/Amend/Force-Push/Tag/Merge/Versionsbump, CI abwarten, PR-Body per `mcp__github__update_pull_request`, EIN PR-Kommentar mit
Footer, nicht „sauber" behaupten) → nächster VOLLER Audit. Regeln im Detail: `docs/audit-2026-11-package-rounds/FIXRULES.md`.
Gotchas: ein einfaches `git fetch origin` aktualisiert in den Klonen nur `main` → Branches mit Refspec holen; `gh pr view` geht
nicht (GraphQL 403) → MCP-Tools; Tests mit `-B -X dev -W error -W error::ResourceWarning` auf kaltem Cache (ein ungültiges Escape in
einem Test-String fiel nur so auf).

## 2. Stand der Pull Requests (alle offen, nichts gemerged, nichts getaggt)

| Repo / PR | Head (CI grün) | Commits | Tests | letzter voller Audit | Ergebnis |
|---|---|---|---|---|---|
| [datev-dokab#1](https://github.com/tobiasheinrichfaska/datev-dokab/pull/1) | `19d943c` | 2 | 101 | — | in #2 enthalten (Merge `9bc31c5`) → **zuerst mergen** |
| [datev-dokab#2](https://github.com/tobiasheinrichfaska/datev-dokab/pull/2) | `5ffd65b` | 71 | 1691 | Runde 18 | **nicht sauber** (R18-1…5 offen, Bericht liegt hier) |
| [belegtool-archives#1](https://github.com/tobiasheinrichfaska/belegtool-archives/pull/1) | `3827fbd` | 2 | 155 | Runde 1 (kleiner PR) | Zip-Ratio-Guard; mit #2 konfliktfrei |
| [belegtool-archives#2](https://github.com/tobiasheinrichfaska/belegtool-archives/pull/2) | `d7dcb9b` | 56 | 840 | Runde 12 | Runde-12-Fixes sind drin; **Runde 13 wurde abgebrochen** (kein Ergebnis) |
| [belegtool-compress#1](https://github.com/tobiasheinrichfaska/belegtool-compress/pull/1) | `5fdaa97` | 36 | 508 | Runde 13 | **nicht sauber** (R13-1…6 offen, Fix war in Arbeit und ist **verloren**) |
| Host [#12](https://github.com/tobiasheinrichfaska/DigitalerUnterlagenOrdner/pull/12) | Branch `claude/nice-pascal-8zay7u` | | | — | CI grün auf `ff03e74`, diese Übergabe kommt obendrauf |

**Kein Paket ist als sauber freigegeben.** Berichte aller Runden: `docs/audit-2026-11-package-rounds/` (datev r1–r18, compress
r1–r13, archives r1–r12, jeweils mit Widerlegungen).

## 3. Offene Befunde, die der nächste Chat zuerst bearbeitet

### datev-dokab#2 (Runde 18, `datev_full_r18.md`)
- R18-1 (niedrig): feindlicher `Location`-Header (`http://[`) → urllib-Transport wirft rohen `ValueError`; Fix: `http_error_30x` in `_NoRedirect` auf `None`; auch andere feindliche Antworten nach dem Senden dürfen nie roh entweichen (maybe-sent-Familie).
- R18-2: curl-Transport `AttributeError` bei Nicht-String-Methode → wie urllib `_Refused`.
- R18-3: README: urllib liest `ALL_PROXY` nicht (Aussage „wie curl" falsch).
- R18-4: `http:///p`, `http://:80/p` dürfen nicht `DatevMaybeCreated` werden (Pre-flight); Meldung „ungültiger Adresse" → „ungültige Adresse" (Host-Pins prüfen: `webui/src/lib/messages.js`, `core/api.py`).
- R18-5 Testlücken G1–G4 + kleine (u. a. `_safe_host` `all`→`any`, `resolve_client_guid("")`, fehlerhafte Zeilen in `pick_connection_user`/`list_clients`).

### belegtool-compress#1 (Runde 13, `compress_full_r13.md`)
Der PriorityLock/Finalizer in `raster.py` hat in 4 Runden in Folge Befunde produziert (jeder Fix verschob ein Fenster). Der abgebrochene
Fixer wollte **das Design vereinfachen** (kein `__del__` in der Lock-Buchhaltung, `close()` finalizer-sicher mit Warteschlange,
Zustandsänderung unter einem Lock mit Timeouts, Registrierung async-exception-fest). Das ist weiter die richtige Richtung.
- R13-1: `with`-Session in verwaistem Generator im Referenzzyklus → GC-`close()` nimmt blockierendes Lock → Selbst-Deadlock.
- R13-2: async Exception nach `foreground_enter`-Zählung → `fg_waiting`=1 dauerhaft (Aushungern).
- R13-3: `FPDFBitmap_Destroy` nach Lock-Freigabe (Docstring widerspricht).
- R13-4 (Info): `__del__` nimmt das zum Finalisierungszeitpunkt gebundene Lock (Tests rebinden).
- R13-5: Testlücken (Drain-Epoch-Check, Doppel-Leave, `notify` vs `notify_all`, Konstanten …; Kill-Tests: `compress_r13_gaps.py` im Bericht beschrieben).
- R13-6 (Info): toter Docstring, fehlende `docs/pdfium-spike.md`, CONTRIBUTING-Wortlaut.

### belegtool-archives#2 (Runde 13 steht aus)
Voller Audit auf `d7dcb9b` mit neuer Kollisionssuche für das Namensregister (Unicode-Case-Folding, NFC/NFD, Host-`_clean_names`).

## 4. Beschlossen, aber NICHT umgesetzt (Eigentümerentscheidung 2026-11-29)

**Namenlose Mail-Anhänge:** Statt `Anhang.<ext>` / `Bild_<cid>.<ext>` heißen alle namenlosen Anhänge
**„namenloser Anhang <Zeit>.<ext>"**; Zeit = `Date`-Header der Mail, sonst Systemzeit beim Import (Format ohne Doppelpunkt, z. B.
`2026-11-29 07-15-42`). Zwei namenlose in derselben Mail haben dieselbe Zeit → das **Namensregister bleibt** als Absicherung (` 2`).
Umzusetzen test-first in `belegtool-archives` (README, Tests, Host-Prüfung: lange Namen mit Leerzeichen/Bindestrichen müssen durch
`_clean_names` und das Endungs-/Magic-Gate des Hosts). Danach neuer voller Audit. Echte Namen bleiben unverändert (Echt-gegen-Echt-
Duplikate sind bewusst Duplikate; ggf. später ` (2)`, Eigentümer entscheidet).

## 5. Danach (Eigentümer-/Host-Schritte)

1. Merge-Reihenfolge: datev#1, datev#2; archives#1, #2; compress#1. Eigentümer tagt (`v0.2.0` o. ä.).
2. Pins in `requirements.txt` und CI-Job `raster-parity` anheben; Gate: pytest, `npm run lint`, `npm run test:all`, `npm run build`.
3. Host-TODOs (CLAUDE.md, Abschnitt „Open package PRs"): `_zip_ratio_guard` + Konstanten löschen (S-5-Tests umhängen); `engine._all_methods` mit `strict=True`, kein Memoise bei Fehler; `compress_options` → `ok:false` ohne `_mark_no_gain`; App.jsx-Sweep darf bei `ok:false` nicht loopen; Test `test_pdf_nonraster_parity[rot45-rounds]` anpassen (pdfium schneidet ab, kein MuPDF-Snapping); Mail-Import liefert mehr Einträge (neue Namen!); Host-Strings zu geänderten DATEV-Fehlermeldungen prüfen.
4. Abschluss: kompletter Audit des Hauptrepos nach den Pin-Bumps.

## 6. Hauptrepo (dieser Branch)

Gepusht bis `ff03e74` + diese Übergabe: Terminologie, PDF-Tool/Dialog-Lokalisierung, Zoom, `NotImplementedError`-Catch im
Zip-Guard (R5-5), Probe-GUI `connect()` fängt eine kaputte Basis-URL (F3). Offen aus CLAUDE.md: Terminologie-Umbenennung in
`manual_tests/` + Kit-Neubau auf Windows, Übersetzungsbatch (~120+ neue i18n-Keys), Windows-ACL beim atomaren Ersetzen, FreeText-
Appearance-Streams (PT-3), SHA-Pinning der Actions; nur auf Windows prüfbar: WebView2, Office/COM, echte DATEV-Umgebung (id-0-
Policy ohne Belege), echte Outlook-Mails, HEIC.

## 7. Empfehlung zur Konvergenz

Jede volle Runde mit frischen Mutationen findet neue Testlücken („noch eine Mutante überlebt"), auch wenn der Produktcode seit
Runden identisch ist. Mit der strikten Definition endet die Schleife praktisch nie. Vorschlag zur Entscheidung des Eigentümers:
**Testlücken ohne Folgen für Daten, Sicherheit oder falsche Erfolgsmeldung zählen nicht als Beanstandung**; „sauber" = keine
Produktfunde in einer vollen Runde. Produktfunde gab es zuletzt: datev r18 (1 niedrig), compress r13 (Lock-Design),
archives r12 (Namenskollisionen, README-Zusage falsch).
