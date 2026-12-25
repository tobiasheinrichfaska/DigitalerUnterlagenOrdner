# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The human-tester kit (scripts/testkit + scripts/build_testkit.py): the Markdown subset,
the test-case model, the real manual_tests sources and the sample-file catalog.

The sample tests run each file through the app's own code, because a manual test is only
as good as its sample: a "compressible scan" the app cannot shrink, or a "too deep" archive
the importer happily opens, would send a tester looking for a bug that is not there.
"""

import io
import json
import re

import pytest

from formats.compress_pdf_bytes import compress_all_methods
from scripts import build_testkit
from scripts.testkit import cases, page
from scripts.testkit.markdown import inline, to_html
from scripts.testkit.samples import SAMPLES, TOO_DEEP_LEVELS
from universal_importer import extract_email_to_structure, extract_zip_to_structure
from universal_importer.archives import _ARCHIVE_MAX_DEPTH

CASE = """## MT-07: Zwei Dokumente zusammenführen

Kurze Einleitung.

**Ab Version:** 3.10.0

**Beispieldateien:** `a.pdf`, `b.zip`

**Voraussetzungen:** Beide Dateien sind importiert.

**Schritte (A – Auswahl):**
1. Ersten Eintrag anklicken.
2. Zweiten mit **Strg+Klick** markieren.

**Erwartet (A):**
- Beide sind markiert.

**Hinweis:** Nur im selben Ordner.
"""


def _area(body=CASE, filename="02_baum.md"):
    return cases.parse_area(filename, f"# 02 — Baum bearbeiten\n\nEinleitung des Bereichs.\n\n---\n\n{body}")


# --- Markdown subset -------------------------------------------------------------------

def test_inline_markup():
    assert inline("**fett** und *kursiv* und `code`") == "<strong>fett</strong> und <em>kursiv</em> und <code>code</code>"


def test_inline_bold_may_wrap_a_code_span():
    assert inline("**Datei `x.pdf`**") == "<strong>Datei <code>x.pdf</code></strong>"


def test_inline_keeps_markers_inside_code_and_escapes_html():
    assert inline("`**a*b**` <b>") == "<code>**a*b**</code> &lt;b&gt;"


def test_inline_file_name_patterns_are_not_emphasis():
    assert inline("Typ PDF (*.pdf) oder a_b_c") == "Typ PDF (*.pdf) oder a_b_c"


def test_inline_links():
    assert inline("[Text](https://example.com/a)") == '<a href="https://example.com/a">Text</a>'
    assert inline("siehe https://example.com/a.") == 'siehe <a href="https://example.com/a">https://example.com/a</a>.'


def test_ordered_list_with_nested_bullets_and_continuation():
    html = to_html("1. Eins\n   weiter\n2. Zwei:\n   - a\n   - b\n")
    assert html == "<ol><li>Eins weiter</li><li>Zwei:<ul><li>a</li><li>b</li></ul></li></ol>"


def test_ordered_list_keeps_its_start_number():
    assert to_html("5. Fünf\n6. Sechs") == '<ol start="5"><li>Fünf</li><li>Sechs</li></ol>'


def test_list_then_table_are_separate_blocks():
    html = to_html("1. Schritt\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
    assert html == ("<ol><li>Schritt</li></ol>\n"
                    "<table><thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>1</td><td>2</td></tr></tbody></table>")


def test_blockquote_and_fenced_code():
    assert to_html("> **Achtung:** Text") == "<blockquote><p><strong>Achtung:</strong> Text</p></blockquote>"
    assert to_html("```\nwinget <x>\n```") == "<pre><code>winget &lt;x&gt;</code></pre>"


# --- test-case model ---------------------------------------------------------------------

def test_parse_area_and_case():
    area = _area()
    assert (area.number, area.slug, area.title) == ("02", "baum", "Baum bearbeiten")
    assert area.intro == "Einleitung des Bereichs."
    (case,) = area.cases
    assert (case.id, case.title, case.since) == ("MT-07", "Zwei Dokumente zusammenführen", "3.10.0")
    assert case.samples == ("a.pdf", "b.zip")
    assert case.intro == "Kurze Einleitung."
    assert [(s.kind, s.qualifier) for s in case.sections] == [
        ("voraussetzungen", ""), ("schritte", "A – Auswahl"), ("erwartet", "A"), ("hinweis", "")]
    assert case.sections[1].body == "1. Ersten Eintrag anklicken.\n2. Zweiten mit **Strg+Klick** markieren."


def test_names_are_file_system_safe_and_area_prefixed():
    case = _area().cases[0]
    assert case.folder_name == "MT-07_Zwei-Dokumente-zusammenfuehren"
    assert case.pdf_name == "02_MT-07_Zwei-Dokumente-zusammenfuehren.pdf"


def test_folder_name_drops_a_parenthetical_from_the_title():
    case = _area(CASE.replace("Zwei Dokumente zusammenführen", "Bild importieren (JPG / PNG)")).cases[0]
    assert case.folder_name == "MT-07_Bild-importieren"


def test_slugify_cuts_at_a_word_boundary():
    assert cases.slugify("Größe – ändern/prüfen") == "Groesse-aendern-pruefen"
    assert cases.slugify("eins zwei drei vier", limit=12) == "eins-zwei"


def test_validate_accepts_a_complete_case():
    assert cases.validate([_area()], {"a.pdf", "b.zip"}) == []


@pytest.mark.parametrize("old, new, expected", [
    ("**Erwartet (A):**\n- Beide sind markiert.\n", "", "Abschnitt 'erwartet' fehlt"),
    ("`b.zip`", "`fehlt.zip`", "Beispieldatei 'fehlt.zip' ist nicht im Katalog"),
    ("3.10.0", "3.10", "'Ab Version' ist keine Version X.Y.Z"),
    ("Zwei Dokumente zusammenführen", "Zwei `Dokumente`", "Titel enthält Markdown-Zeichen"),
    ("- Beide sind markiert.", "", "Abschnitt 'erwartet' ist leer"),
    # audit round 10: MT-S6 used "**Vorbedingung:**", which silently became unlabelled intro text
    ("**Voraussetzungen:** Beide", "**Vorbedingung:** Beide", "unbekanntes Feld 'Vorbedingung'"),
    ("**Hinweis:** Nur", "**Hinweis:** Nur.\n\n**Achtung (neu):** Nur", "unbekanntes Feld 'Achtung'"),
    # audit round 11: a label alone on its line, the misspelt one directly below (was skipped as "first line")
    ("**Erwartet (A):**\n- Beide", "**Erwartet (A):**\n**Hinwies:** Nur so.\n- Beide", "unbekanntes Feld 'Hinwies'"),
    ("**Erwartet (A):**", "**Erwartet (Variante (b)):**", "Feld 'Erwartet' nicht lesbar"),
    # audit round 12: other near-miss spellings of a label line
    ("**Erwartet (A):**", "**Erwartet(A):**", "Feld 'Erwartet' nicht lesbar"),
    ("**Erwartet (A):**", "**Erwartet**:", "Feld 'Erwartet' nicht lesbar"),
    ("**Hinweis:** Nur", "**Hinweis:** Nur.\n\n**Hinwies**: Nur", "unbekanntes Feld 'Hinwies'"),
    # audit round 13: any line that STARTS like a known label but was not read as one
    ("**Erwartet (A):**", "**Erwartet** (A):", "Feld 'Erwartet' nicht lesbar"),
    ("**Erwartet (A):**", "   **Erwartet (A):**", "Feld 'Erwartet' nicht lesbar"),
    ("**Erwartet (A):**", "**Erwartet.**", "Feld 'Erwartet' nicht lesbar"),
    # audit round 17: a paragraph after "---" between two cases was appended to the previous case's last section
    ("**Hinweis:** Nur", "**Hinweis:** Nur.\n\n---\n\nEin Absatz zwischen zwei Fällen.\n\n**Hinweis:** Nur",
     "Text nach einer Trennlinie"),
])

def test_validate_reports(old, new, expected):
    problems = cases.validate([_area(CASE.replace(old, new))], {"a.pdf", "b.zip"})
    assert any(expected in problem for problem in problems), problems


def test_a_rule_followed_only_by_the_next_case_is_fine():
    assert cases.validate([_area(CASE + "\n---\n\n" + CASE.replace("MT-07", "MT-08"))], {"a.pdf", "b.zip"}) == []
    assert cases.validate([_area(CASE + "\n---\n")], {"a.pdf", "b.zip"}) == []


def test_validate_reports_a_duplicate_id_within_an_area():
    problems = cases.validate([_area(CASE + "\n---\n\n" + CASE)], {"a.pdf", "b.zip"})
    assert any("doppelt" in problem for problem in problems)


def test_unused_samples():
    assert cases.unused_samples([_area()], {"a.pdf", "b.zip", "c.png"}) == ["c.png"]


# --- the real sources --------------------------------------------------------------------

@pytest.fixture(scope="module")
def areas():
    return cases.load_areas(build_testkit.MANUAL)


def test_real_sources_are_valid_and_use_every_sample(areas):
    assert cases.validate(areas, SAMPLES) == []
    assert cases.unused_samples(areas, SAMPLES) == []


_OPENS_RESULT = ("**Als Kopie schwärzen**", "**Unwiderruflich schwärzen**", "im Original schwärzen", "Hinweisliste")
_STAYS_IN_RESULT = ("Schließen", "Ergebnisdialog", "Hinweisliste")


def _steps_left_behind_an_open_result_dialog(area):
    """Steps that follow a click opening the redaction result dialog without closing it first: the
    dialog's backdrop covers the window, so the step's click only closes the dialog (audit round 18)."""
    bad = []
    for case in area.cases:
        for section in case.sections:
            if section.kind != "schritte":
                continue
            steps = re.findall(r"^\d+\.\s.*$", section.body, flags=re.M)
            for step, following in zip(steps, steps[1:]):
                # round 19: reading the result's notice list also means the dialog is still open
                if (any(k in step for k in _OPENS_RESULT) and "Schließen" not in step
                        and not any(k in following for k in _STAYS_IN_RESULT)):
                    bad.append(f"{case.id}: {following[:50]}")
            # round 20: the LAST step leaves the dialog open while "Erwartet" sends the tester to the PDF tool
            expected = " ".join(s.body for s in case.sections if s.kind == "erwartet")
            if (steps and any(k in steps[-1] for k in _OPENS_RESULT) and "Schließen" not in steps[-1]
                    and "PDF-Tool" in expected):
                bad.append(f"{case.id}: letzter Schritt, Prüfung im PDF-Tool hinter dem Dialog")
    return bad


def test_no_step_clicks_past_an_open_redaction_result(areas):
    (area,) = [a for a in areas if a.slug == "schwaerzen"]
    assert _steps_left_behind_an_open_result_dialog(area) == []


def test_the_open_result_check_catches_a_step_behind_the_dialog():
    text = ("# 11 — Schwärzen\n\n## MT-S9: X\n\n**Schritte:**\n1. **Als Kopie schwärzen** klicken.\n"
            "2. Auf **↶ Rückgängig** klicken.\n\n**Erwartet:** Y\n")
    assert _steps_left_behind_an_open_result_dialog(cases.parse_area("11_schwaerzen.md", text)) == [
        "MT-S9: 2. Auf **↶ Rückgängig** klicken."]


def test_the_open_result_check_catches_a_pdf_tool_check_behind_the_dialog():
    text = ("# 11 — Schwärzen\n\n## MT-S5: X\n\n**Schritte:**\n1. **Unwiderruflich schwärzen** klicken.\n\n"
            "**Erwartet:** Im PDF-Tool ist kein Text markierbar.\n")
    assert _steps_left_behind_an_open_result_dialog(cases.parse_area("11_schwaerzen.md", text)) == [
        "MT-S5: letzter Schritt, Prüfung im PDF-Tool hinter dem Dialog"]


def test_the_open_result_check_catches_a_step_after_reading_the_notice_list():
    text = ("# 11 — Schwärzen\n\n## MT-S9: X\n\n**Schritte:**\n1. Einen Balken ziehen und im Original schwärzen.\n"
            "2. Die Hinweisliste lesen.\n3. **💾 Speichern** wählen.\n\n**Erwartet:** Y\n")
    assert _steps_left_behind_an_open_result_dialog(cases.parse_area("11_schwaerzen.md", text)) == [
        "MT-S9: 3. **💾 Speichern** wählen."]


_SIZE_CLAIM = re.compile(r"Datei (?:ist|wird) (?:deutlich |etwas )?(?:größer|kleiner) als", re.I)


def _size_claims_without_a_measurement(area):
    """An "Erwartet" that compares a file size the steps never let the tester read (audit round 21:
    MT-S5 claimed a bigger file than a version it never produced)."""
    bad = []
    for case in area.cases:
        expected = " ".join(s.body for s in case.sections if s.kind == "erwartet")
        steps = " ".join(s.body for s in case.sections if s.kind == "schritte")
        if _SIZE_CLAIM.search(expected) and "Größe" not in steps:
            bad.append(case.id)
    return bad


def test_no_case_expects_a_file_size_it_never_measures(areas):
    assert [c for a in areas for c in _size_claims_without_a_measurement(a)] == []


def test_the_size_check_catches_a_comparison_without_a_measurement():
    text = ("# 11 — Schwärzen\n\n## MT-S5: X\n\n**Schritte:**\n1. **Unwiderruflich schwärzen** klicken.\n\n"
            "**Erwartet:** Die Datei ist größer als bei der Schwärzung nur der betroffenen Seite.\n")
    assert _size_claims_without_a_measurement(cases.parse_area("11_schwaerzen.md", text)) == ["MT-S5"]
    measured = text.replace("klicken.\n", "klicken, dann die Größe im Explorer ablesen.\n", 1)
    assert _size_claims_without_a_measurement(cases.parse_area("11_schwaerzen.md", measured)) == []


def test_every_case_gets_its_own_pdf(areas):
    names = [case.pdf_name for area in areas for case in area.cases]
    assert len(names) == len(set(names))  # test ids repeat across areas — PDF names must not


def test_rendered_pages_have_no_leftover_markup(areas):
    for doc in build_testkit.documents(areas):
        body = doc.html.split("</style>", 1)[1]
        assert "**" not in body, doc.name
        assert "`" not in body, doc.name


def test_case_page_shows_samples_version_and_sections(areas):
    area = next(a for a in areas if a.number == "01")
    case = next(c for c in area.cases if c.id == "MT-06")
    html = page.case_page(area, case, SAMPLES, "9.9.9")
    assert "Zu_tief_verschachtelt.zip" in html and SAMPLES["Zu_tief_verschachtelt.zip"].description in html
    assert "erst ab Version 3.10.0 testbar" in html and "Beschreibt BelegTool 9.9.9" in html
    assert "Erwartetes Ergebnis" in html and "Testprotokoll" in html


def test_kit_on_disk_matches_the_sources(areas):
    """Editing a test without regenerating the kit leaves a tester with an outdated PDF."""
    assert build_testkit.MANIFEST.is_file(), "Testpaket-Manifest fehlt: python scripts/build_testkit.py"
    docs = build_testkit.documents(areas)
    recorded = json.loads(build_testkit.MANIFEST.read_text(encoding="utf-8"))
    assert recorded == build_testkit.manifest(docs), "Testpaket veraltet: python scripts/build_testkit.py"
    for doc in docs:
        assert doc.pdf.is_file(), doc.pdf
    for area in areas:
        for case in area.cases:
            folder = build_testkit.case_folder(area, case) / build_testkit.SAMPLE_DIR
            on_disk = {p.name for p in folder.iterdir()} if folder.is_dir() else set()
            assert on_disk == set(case.samples), folder
    # a renamed or deleted test must not leave its old instruction behind
    known = {doc.pdf for doc in docs} | {build_testkit.KIT / build_testkit.GUIDE_NAME}
    assert {p for p in build_testkit.KIT.rglob("*.pdf")
            if p.parent.name != build_testkit.SAMPLE_DIR} <= known


def test_an_aborted_print_is_printed_again(tmp_path, monkeypatch):
    """Audit round 23: a run that dies while printing left a broken PDF the next run took for current."""
    doc = build_testkit.Doc("a", "html", tmp_path / "a.pdf", "a")
    keep = build_testkit.Doc("b", "html b", tmp_path / "b.pdf", "b")
    keep.pdf.write_bytes(b"%PDF-1.4 ok")
    manifest_file = tmp_path / "m.json"
    manifest_file.write_text(json.dumps(build_testkit.manifest([doc, keep], tmp_path)), encoding="utf-8")
    monkeypatch.setattr(build_testkit, "MANIFEST", manifest_file)

    def dies(jobs, _scratch):
        doc.pdf.write_bytes(b"%PDF-1.4 cut off")
        raise RuntimeError("Edge")
    monkeypatch.setattr(build_testkit.pdf, "print_all", dies)
    with pytest.raises(RuntimeError):
        build_testkit.print_outdated([doc, keep], tmp_path / "scratch", root=tmp_path)
    recorded = json.loads(manifest_file.read_text(encoding="utf-8"))
    assert build_testkit.outdated([doc, keep], recorded, tmp_path) == [doc]


def test_only_pdfs_with_a_changed_source_are_printed_again(tmp_path):
    """Edge prints some pages differently from run to run; a PDF whose source did not change must stay as it is."""
    def doc(name, html, content=b"%PDF-1.4 x"):
        path = tmp_path / f"{name}.pdf"
        if content is not None:
            path.write_bytes(content)
        return build_testkit.Doc(name, html, path, name)
    same, changed, new = doc("same", "a"), doc("changed", "b"), doc("new", "c")
    missing, pointer = doc("missing", "d", None), doc("pointer", "e", b"version https://git-lfs.github.com/spec/v1\n")
    docs = [same, changed, new, missing, pointer]
    recorded = build_testkit.manifest(docs, tmp_path)
    recorded["changed.pdf"] = "old"
    del recorded["new.pdf"]
    assert build_testkit.outdated(docs, recorded, tmp_path) == [changed, new, missing, pointer]


# --- sample files behave in the app as the tests describe ------------------------------------

@pytest.fixture(scope="module")
def built():
    return {name: sample.build() for name, sample in SAMPLES.items()}


def test_samples_are_reproducible(built):
    for name, sample in SAMPLES.items():
        assert built[name], name
        assert sample.build() == built[name], f"{name} ändert sich von Lauf zu Lauf"


def test_text_pdf_offers_nothing_smaller(built):
    assert compress_all_methods(built["Rechnung_5_Seiten.pdf"]) == {}


def test_colour_scan_offers_smaller_variants(built):
    variants = compress_all_methods(built["Farbscan_Rechnung_3_Seiten.pdf"])
    assert {"jpg", "jpg_color"} <= set(variants)


def _names(structure):
    for entry in structure:
        yield entry["name"]
        yield from _names(entry.get("children", []))


def test_disguised_exe_is_refused_inside_a_mail(built):
    names = list(_names(extract_email_to_structure(built["Mail_mit_getarnter_EXE.eml"])))
    assert any("rechnung.pdf – nicht importierbar" in n and "Windows-Programm" in n for n in names)
    assert "echte_Rechnung.pdf" in names


def test_unsupported_attachment_shows_its_reason(built):
    names = list(_names(extract_email_to_structure(built["Mail_mit_Anhaengen.eml"])))
    assert "Messwerte.xyz – nicht importierbar (Nicht unterstützter Dateityp: .xyz)" in names


def test_archive_subfolders_and_same_named_files(built):
    (rechnungen, vertraege) = extract_zip_to_structure(built["Belege_mit_Unterordnern.zip"])
    assert [(f["name"], [c["name"] for c in f["children"]]) for f in rechnungen["children"]] == [
        ("2024", ["beleg.pdf", "kassenbon.jpg"]), ("2023", ["beleg.pdf"])]
    assert vertraege["name"] == "vertraege"


def test_nesting_stops_exactly_one_level_past_the_limit(built):
    deepest = TOO_DEEP_LEVELS
    names = list(_names(extract_zip_to_structure(built["Zu_tief_verschachtelt.zip"])))
    assert f"ebene_{deepest - 1}.zip" in names and f"beleg_ebene_{deepest - 1}.pdf" in names
    assert f"ebene_{deepest}.zip – nicht importierbar (zu tief verschachtelt)" in names
    assert "beleg_ganz_innen.pdf" not in names


def test_manual_nesting_case_names_the_real_limit():
    # MT-06 tells the tester the limit and the refused level; it must follow the constant.
    text = (build_testkit.MANUAL / "01_import.md").read_text(encoding="utf-8")
    assert f"auf **{_ARCHIVE_MAX_DEPTH} Ebenen** begrenzt" in text
    assert f"`ebene_{TOO_DEEP_LEVELS}.zip – nicht importierbar (zu tief verschachtelt)`" in text


def test_belegtool_samples_carry_their_status_and_tags(built, tmp_path):
    from core.bridge import load_belegtool

    def leaves(name):
        path = tmp_path / name
        path.write_bytes(built[name])
        return {n.name: n for n in load_belegtool(path).root.iter() if not n.is_folder}

    status = leaves("Beispielmappe_mit_Status.belegtool")
    assert (status["Telefon_2025-01.pdf"].status, status["Beleg_rot.pdf"].status,
            status["Beleg_ohne_Status.pdf"].status) == ("erfasst", "vorjahreswert", "")
    assert status["Sammelrechnung_Wartung.pdf"].pdf_length == 4
    tags = leaves("Beispielmappe_mit_Tags.belegtool")
    assert tags["Telefon_2025-01.pdf"].tags == ("Telefon", "Betriebsausgabe")
    many = leaves("Viele_kleine_Belege.belegtool")
    assert len(many) == 26
    # after the round trip the text receipts must still be "nothing smaller", the scans not
    assert compress_all_methods(many["Beleg_01.pdf"].original_data) == {}
    assert compress_all_methods(many["Scan_Kassenbon_A.pdf"].original_data)


def test_corrupt_sample_reliably_degrades(built, tmp_path):
    """MT-15d's shipped sample must TRIGGER the degraded-load path on every build —
    hand-made random corruption only sometimes hits a vital byte (QS 2026-11-04)."""
    from formats.pdf_storage import PDFStorage
    path = tmp_path / "Defekte_Mappe.belegtool"
    path.write_bytes(built["Defekte_Mappe.belegtool"])
    storage = PDFStorage(str(path))
    warnings = list(storage.load_warnings)
    assert any("gekürzt" in w or "übersprungen" in w for w in warnings), warnings


def test_edge_print_retries_after_a_crash(tmp_path, monkeypatch):
    """2026-12-23: headless Edge crashed once (exit 0xC0000005) and the whole kit build stopped; only a
    hang was retried. A crash now gets the same fresh-profile retry."""
    import subprocess
    from scripts.testkit import pdf
    calls = []

    def run(args, **kw):
        calls.append(args)
        if len(calls) == 1:
            raise subprocess.CalledProcessError(3221225477, args)
        out = next(a for a in args if a.startswith("--print-to-pdf=")).split("=", 1)[1]
        open(out, "wb").write(b"%PDF-1.4\n")

    monkeypatch.setattr(pdf.subprocess, "run", run)
    target = tmp_path / "out" / "x.pdf"
    pdf._print(tmp_path / "edge.exe", tmp_path / "x.html", target, tmp_path / "profile")
    assert len(calls) == 2 and target.is_file()
    assert any("profile-retry2" in a for a in calls[1])


# --- redaction samples (audit round 5: the MT-S cases had no sample files) ----------------------------
def _search(built, name, ids=None):
    from formats.redact_find import find_matches
    return find_matches(built[name], ids)


def _found(result):
    return {(m["pattern"], m["text"]) for m in result["matches"]}


def test_pattern_sample_gives_what_mt_s10_expects(built):
    r = _search(built, "Schwaerzen_Mustersuche.pdf")
    patterns = sorted(m["pattern"] for m in {m["match"]: m for m in r["matches"]}.values())
    assert patterns == ["email", "geburtsdatum", "iban", "telefon"]          # nothing for invoice number/date
    phone = [m["text"] for m in r["matches"] if m["pattern"] == "telefon"]
    assert len(phone) == 1 and phone[0].endswith("1234-99")                  # ONE hit over both numbers
    assert {m["pattern"] for m in _search(built, "Schwaerzen_Mustersuche.pdf", ["iban"])["matches"]} == {"iban"}


def test_redaction_example_redacts_page_one_and_keeps_page_two(built):
    from core.redaction import Region
    from formats.redact_pdf import redact_pdf
    from pypdf import PdfReader
    out = redact_pdf(built["Schwaerzen_Beispiel_3_Seiten.pdf"], [Region(0, 0.05, 0.12, 0.95, 0.5)])
    reader = PdfReader(io.BytesIO(out))
    assert len(reader.pages) == 3
    assert "Abfindung" not in reader.pages[0].extract_text()
    assert "Seitenzwei-Merktext" in reader.pages[1].extract_text()


@pytest.mark.parametrize("name", ["Schwaerzen_gedreht.pdf", "Schwaerzen_beschnitten.pdf"])
def test_rotated_and_cropped_samples_find_the_iban(built, name):
    r = _search(built, name)
    assert ("iban", "DE89 3704 0044 0532 0130 00") in _found(r)
    assert all(0 <= m["region"][k] <= 1 for m in r["matches"] for k in ("x0", "y0", "x1", "y1"))


def test_wrapped_iban_is_one_hit_with_two_bars(built):
    r = _search(built, "Schwaerzen_umbrochen.pdf")
    iban = [m for m in r["matches"] if m["pattern"] == "iban"]
    assert len({m["match"] for m in iban}) == 1 and len(iban) == 2


def test_scan_samples_are_reported_not_searched(built):
    r = _search(built, "Schwaerzen_Text_und_Scan.pdf")
    assert {m["page"] for m in r["matches"]} == {0} and r["pages_without_text"] == [1]
    assert _search(built, "Schwaerzen_Scan_mit_Seitenzahl.pdf")["image_pages"] == [0]
    stamp = _search(built, "Schwaerzen_Stempel.pdf")
    assert stamp["unsearched_annotations"] == [0] and not stamp["matches"]


def test_iban_variants_give_what_mt_s14_expects(built):
    r = _search(built, "Schwaerzen_IBAN_Varianten.pdf")
    ibans = [t for p, t in _found(r) if p == "iban"]
    assert sorted(ibans) == sorted(["DE89-3704-0044-0532-0130-00", "de89 3704 0044 0532 0130 00",
                                    "DE89 3704 0044 0532 0130 00"])                # (c) with its typo is not offered
    phones = [m for m in {m["match"]: m for m in r["matches"]}.values() if m["pattern"] == "telefon"]
    assert [m["text"] for m in phones] == ["0721 1234567", "0721 1234567"]   # (c) and (d), no IBAN digits


def test_crop_samples_give_what_mt_s15_expects(built):
    outside = _search(built, "Schwaerzen_IBAN_ausserhalb.pdf")
    assert not outside["matches"] and outside["outside_pages"] == [0]
    half = _search(built, "Schwaerzen_IBAN_halb_sichtbar.pdf")
    assert [m["pattern"] for m in half["matches"]] == ["iban"]
    assert half["matches"][0]["region"]["x1"] <= 1


def test_form_samples_give_what_mt_s17_and_s19_expect(built):
    assert ("iban", "DE89 3704 0044 0532 0130 00") in _found(_search(built, "Schwaerzen_Formular_IBAN.pdf"))
    r = _search(built, "Schwaerzen_Formular_Geburtsdatum.pdf")
    assert ("geburtsdatum", "12.03.1980") in _found(r) and r["context_unsure_pages"] == [0]


def test_duplicate_page_tree_sample_is_refused_with_the_mt_s7_reason(built):
    from core.redaction import Region, RedactionError
    from formats.redact_pdf import redact_pdf
    with pytest.raises(RedactionError, match="Seitenbaum des PDFs ist fehlerhaft.*Es wurde nichts geschwärzt"):
        redact_pdf(built["Schwaerzen_Seitenbaum_defekt.pdf"], [Region(0, 0.1, 0.1, 0.5, 0.2)])
