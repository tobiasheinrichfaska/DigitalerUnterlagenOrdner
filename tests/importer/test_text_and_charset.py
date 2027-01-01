# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Text of plain text, HTML and mail: character sets, signs the fonts do not have, line breaks, cut files."""
import io
import sys
import time
import types
import unicodedata

import pypdf
import pytest
from pypdf import PdfReader

from core.api import CoreApi
from helpers import pdfium_page_texts
from pdf_support import import_one, leaf_texts, visible_text, words_of, write_eml
from universal_importer import converters, converters as C
from universal_importer.converters import txt_to_pdf
from universal_importer.importer import UniversalImporter


# --- audit m3 (Y-1 ... Y-5)
def _converted_text(conv):
    return "".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(conv.data.getvalue())).pages)


def test_y4_tabs_expanded_and_unsupported_chars_not_boxes():
    t = _converted_text(converters.txt_to_pdf("a\tb\nПривет Łódź"))
    assert "■" not in t and "\t" not in t
    assert "a" in t and "b" in t


def test_y4_html_unsupported_chars_not_boxes():
    t = _converted_text(converters.html_to_pdf("<p>Привет Łódź</p>"))
    assert "■" not in t


# --- audit v3 (F)
def _text_of(conv):
    import pypdf
    return "".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(conv.data.getvalue())).pages)


@pytest.mark.parametrize("raw,expect", [
    ("Grüße".encode("cp1252"), "Grüße"),
    (b"\xef\xbb\xbfAb", "Ab"),
    ("Grüße".encode("utf-16"), "Grüße"),
])
def test_f3_text_decoding(raw, expect):
    assert converters._decode_text(raw) == expect
    assert expect in _text_of(converters.txt_to_pdf(raw)) or expect == "Grüße"


def test_f3_html_meta_charset():
    raw = '<meta charset="windows-1252">Grüße'.encode("cp1252")
    assert "Grüße" in converters._decode_text(raw, html=True)


def test_f4_text_may_start_with_mz_or_shebang_but_pdf_not():
    UniversalImporter.verify_content_matches_extension(b"MZ-Bank Kontoauszug", ".txt", "a.txt")
    UniversalImporter.verify_content_matches_extension(b"#! heading", ".md", "a.md")
    with pytest.raises(ValueError):
        UniversalImporter.verify_content_matches_extension(b"MZ\x90\x00", ".pdf", "a.pdf")
    with pytest.raises(ValueError):
        UniversalImporter.verify_content_matches_extension(b"\x7fELF....", ".txt", "a.txt")


@pytest.mark.parametrize("ext", [".txt", ".html", ".md", ".rtf"])
def test_r12_binary_mz_or_shebang_renamed_as_text_is_refused(ext):
    # R-12: the F-4 relaxation must not let a real PE (NULs in the header) through.
    with pytest.raises(ValueError):
        UniversalImporter.verify_content_matches_extension(b"MZ\x90\x00\x03\x00\x00\x00" + b"\x00" * 60, ext, "a" + ext)


# --- audit R3
def _pdf_text(pdf_bytes):
    return "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf_bytes)).pages)


# ---- R3-04 text / HTML decoding --------------------------------------------
@pytest.mark.parametrize("raw", [
    "Müller Straße €".encode("cp1252"),
    b"\xef\xbb\xbf" + "Müller Straße €".encode("utf-8"),
    "Müller Straße €".encode("utf-16"),
    "Müller Straße €".encode("utf-8"),
])
def test_text_decoding(raw):
    out = converters.txt_to_pdf(raw).data.getvalue()
    assert "Müller Straße" in _pdf_text(out)
    assert "�" not in _pdf_text(out) and "■" not in _pdf_text(out)


def test_text_tab_is_expanded():
    out = converters.txt_to_pdf(b"a\tb").data.getvalue()
    assert "■" not in _pdf_text(out) and "\t" not in _pdf_text(out)


def test_html_cp1252_and_meta_charset():
    html = '<html><head><meta charset="windows-1252"></head><body>Müller Straße</body></html>'
    out = converters.html_to_pdf(html.encode("cp1252")).data.getvalue()
    assert "Müller Straße" in _pdf_text(out)


def test_html_bom_utf8():
    out = converters.html_to_pdf(b"\xef\xbb\xbf<html><body>M\xc3\xbcller</body></html>").data.getvalue()
    assert "Müller" in _pdf_text(out)


# ---- R3-07 extensions -------------------------------------------------------
def test_htm_extension(tmp_path):
    p = tmp_path / "a.htm"
    p.write_bytes(b"<html><body>Hallo</body></html>")
    assert UniversalImporter.convert(str(p)).data.getvalue().startswith(b"%PDF")


# --- import audit 2 (2026-12-13)
# --- 1: stale <meta charset> in a mail body ------------------------------------
def _meta_html(charset: str, body: str) -> str:
    return (f'<html><head><meta http-equiv="Content-Type" content="text/html; charset={charset}">'
            f"</head><body><p>{body}</p></body></html>")


@pytest.mark.parametrize("charset", ["iso-8859-1", "windows-1252"])
def test_mail_body_with_meta_charset_keeps_umlauts(tmp_path, charset):
    html = _meta_html(charset, "Müller Überweisung").encode(charset)
    resp, doc = import_one(write_eml(tmp_path, html, charset))
    assert resp["ok"]
    assert "Müller Überweisung" in leaf_texts(doc)


@pytest.mark.parametrize("charset", ["iso-8859-1", "windows-1252"])
def test_html_file_in_its_declared_charset_still_decodes(tmp_path, charset):
    path = tmp_path / "brief.html"
    path.write_bytes(_meta_html(charset, "Müller Überweisung").encode(charset))
    _, doc = import_one(path)
    assert "Müller Überweisung" in leaf_texts(doc)


# --- 4: decomposed umlauts ----------------------------------------------------------
_NFD = unicodedata.normalize("NFD", "Müller Grüße")


def test_text_import_renders_nfd_umlauts():
    out = UniversalImporter.convert(_NFD.encode("utf-8"), name="notiz.txt")
    assert "Müller Grüße" in words_of(out.data.getvalue())


@pytest.mark.parametrize("declared", ["iso-8859-1", "latin1", "us-ascii", "ISO_8859-1"])
def test_latin1_label_means_windows_1252_like_in_browsers(tmp_path, declared):
    """Audit round 32: euro sign, quotes and dashes became „?“ (C1 controls in real Latin-1)."""
    path = tmp_path / "brief.html"
    path.write_bytes(_meta_html(declared, "Betrag: 100 € „Miete“ – Müller").encode("cp1252"))
    _, doc = import_one(path)
    assert "Betrag: 100 € „Miete“ – Müller" in leaf_texts(doc)


@pytest.mark.parametrize("pad", ["", "x"])
def test_a_readable_utf16_label_cannot_be_true(tmp_path, pad):
    path = tmp_path / "brief.html"
    path.write_bytes(_meta_html("utf-16", "Rechnung 4711" + pad).encode("ascii"))
    _, doc = import_one(path)
    assert "Rechnung 4711" in leaf_texts(doc)


# --- audit round 37
# --- characters the built-in fonts do not have ------------------------------------
def _both(text):
    return [C.txt_to_pdf(text), C.html_to_pdf(f"<p>{text}</p>")]


def _spelled(seen):
    """A page shows these signs themselves, a text file their stand-ins."""
    for sign, stand_in in (("\u2212", "-"), ("\u2264", "<="), ("\u2460", "(1)"), ("\u2713", "[x]")):
        seen = seen.replace(sign, stand_in)
    return seen


def test_minus_and_accented_names_stay_readable():
    for result in _both("Yıldırım Şahin, Łódź: \u221250,00 € \u2264 5"):
        assert _spelled(visible_text(result.data.getvalue())) == "YildirimSahin,Lódz:-50,00€<=5"
        assert result.warning is None


def test_characters_given_as_html_entities_are_treated_alike():
    result = C.html_to_pdf("<p>&minus;50,00 &#8364; &#x130;zmir &#1040; &lt;b&gt; &amp;minus;</p>")
    assert _spelled(visible_text(result.data.getvalue())) == "-50,00€Izmir?<b>&minus;"
    assert result.warning == C._LOST_CHARS_NOTE


def test_a_stand_in_never_becomes_markup():
    result = C.html_to_pdf("<p>a \u2264b\uff1e \uff1cb\uff1e &amp;lt;</p>")
    assert _spelled(visible_text(result.data.getvalue())) == "a<=b><b>&lt;"


def test_a_lost_letter_nobody_sees_is_not_announced():
    html = "<html><head><title>Иван</title><style>/* Иван */</style></head><body><p>Hallo</p></body></html>"
    assert C.html_to_pdf(html).warning is None


def test_raised_digits_and_fractions_do_not_become_another_number():
    text = "10\u2076 Euro, 10\u207b\u00b3 und 2\u2153 Anteile, \u2153 allein, Schritt 1\u2460, CO\u2082, 5\u00b2\u2074"
    for result in _both(text):
        seen = " ".join(pdfium_page_texts(result.data.getvalue())[0].split())
        assert _spelled(seen) == "10^6 Euro, 10^-\u00b3 und 2 1/3 Anteile, 1/3 allein, Schritt 1(1), CO2, 5\u00b2^4"
    entity = C.html_to_pdf("<p>10&#8310; 2&#8531;</p>").data.getvalue()
    assert visible_text(entity) == "10^621/3"


def test_a_struck_out_sign_never_becomes_its_opposite():
    text, html = _both("Soll \u2260 Haben, a \u226f b")
    assert visible_text(text.data.getvalue()) == "Soll!=Haben,a?b"
    assert visible_text(html.data.getvalue()) == "Soll\u2260Haben,a?b"
    assert [r.warning for r in (text, html)] == [C._LOST_CHARS_NOTE] * 2


def test_a_page_keeps_the_signs_of_the_symbol_fonts():
    result = C.html_to_pdf("<p>&alpha;&pi;&sum;&infin;&asymp;&radic;2 &rarr; &le; &hearts; 5 \u2212 3 \u2713</p>")
    assert visible_text(result.data.getvalue()) == "\u03b1\u03c0\u2211\u221e\u2248\u221a2\u2192\u2264\u26655\u22123\u2713"
    assert result.warning is None


def test_tick_boxes_keep_their_meaning():
    for result in _both("\u2611 Ja \u2610 Nein \u2612 Post \u2713 fertig"):
        assert _spelled(visible_text(result.data.getvalue())) == "[x]Ja[]Nein[x]Post[x]fertig"
        assert result.warning is None


def test_a_replaced_letter_is_announced_an_emoji_is_not():
    assert [r.warning for r in _both("Иван")] == [C._LOST_CHARS_NOTE] * 2
    assert [r.warning for r in _both("Danke \U0001F600")] == [None] * 2


# --- a cut text file ----------------------------------------------------------------
def test_a_cut_text_file_is_announced(monkeypatch, tmp_path):
    monkeypatch.setattr(converters, "_TXT_MAX_CHARS", 50)
    path = tmp_path / "Protokoll.txt"
    path.write_text("Buchung " * 20, encoding="utf-8")
    api = CoreApi()
    resp = api.import_paths(api.open()["session"], [str(path)])
    assert resp["ok"]
    assert resp["warning"] == f"Protokoll.txt: {C._CUT_NOTE}"


# --- audit round 67
def _lines(text):
    import pypdf
    return pypdf.PdfReader(txt_to_pdf(text).data).pages[0].extract_text().splitlines()


def test_plain_text_is_broken_between_words():
    text = "Sehr geehrte Damen und Herren, nach unserer Berechnung sind 12.345,67 Euro offen. " * 6
    lines = _lines(text)
    assert len(lines) > 3
    assert " ".join(line.strip() for line in lines) == text.strip()


def test_a_word_longer_than_the_line_is_still_broken_and_an_indent_stays():
    lines = _lines("Link: " + "x" * 400 + " Ende\n    " + "y" * 200)
    assert "".join(lines).count("x") == 400 and "".join(lines).count("y") == 200
    assert any("Ende" in line for line in lines) and all(line.strip() for line in lines)


# --- audit round 42
@pytest.mark.parametrize("separator", ["\x0b", "\x0c", "\x85", "\u2028", "\u2029"])
def test_a_line_or_page_break_character_still_separates(separator):
    for result in (C.txt_to_pdf(f"Seite1{separator}Seite2"), C.html_to_pdf(f"<p>Seite1{separator}Seite2</p>")):
        assert pdfium_page_texts(result.data.getvalue())[0].split() == ["Seite1", "Seite2"]
        assert result.warning is None


# --- audit round 58
def test_a_soft_hyphen_in_a_text_file_is_not_shown():
    """Audit round 60: it marks where a word MAY be divided; the page showed "Rechts-schutz"."""
    from pypdf import PdfReader
    from universal_importer.converters import txt_to_pdf
    pdf = txt_to_pdf("Rechts\u00adschutz, E-Mail".encode())
    text = PdfReader(pdf.data).pages[0].extract_text()
    assert "Rechtsschutz, E-Mail" in text


# --- audit u3 (IM)
def test_im3_nul_text_fast():
    t = time.thread_time()
    conv = converters.txt_to_pdf(b"\0" * 5_000_000)
    assert conv.data.getvalue().startswith(b"%PDF")
    assert time.thread_time() - t < 5


def test_im3_huge_text_truncated_with_note_fast():
    import io
    import pypdf
    def cpu(chars):  # CPU time of this thread: waiting for a busy machine does not count
        start = time.thread_time()
        conv = converters.txt_to_pdf(b"x" * chars)
        return time.thread_time() - start, conv

    # Measured against a small input on the same machine instead of fixed seconds: cut at
    # 1M characters, 3M cost about 10x of 100k; without the cut they would cost about 30x.
    small, _ = cpu(100_000)
    big, conv = cpu(3_000_000)
    assert big < 18 * max(small, 0.1)
    txt = "".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(conv.data.getvalue())).pages[-1:])
    assert "gekürzt" in txt


# --- audit R10/R11, follow-up
def test_q1_path_branch_nul_gate_sees_4k(tmp_path, monkeypatch):
    for m in ("pythoncom", "win32com", "win32com.client", "pywintypes"):
        if m not in sys.modules:
            try:
                __import__(m)
            except ImportError:
                monkeypatch.setitem(sys.modules, m, types.ModuleType(m))
    from universal_importer import UniversalImporter
    p = tmp_path / "x.txt"
    p.write_bytes(b"MZ" + b"A" * 14 + b"\x00" * 200)
    try:
        UniversalImporter.convert(str(p))
    except ValueError:
        return
    raise AssertionError("binary content with MZ header accepted as .txt")


@pytest.mark.parametrize("lines, pages", [(52, 1), (53, 1), (54, 2), (106, 2), (107, 3)])
def test_a_text_that_fills_its_page_gets_no_empty_one(lines, pages):  # audit round 72
    for end in ("", "\n", "\n\n\n"):
        data = converters.txt_to_pdf("\n".join(f"Zeile {i}" for i in range(lines)) + end).data.getvalue()
        texts = [p.extract_text() for p in PdfReader(io.BytesIO(data)).pages]
        assert len(texts) == pages and all(t.strip() for t in texts)


# --- audit round 79: one damaged byte turned all umlauts of a UTF-8 file into "Ã¼"
_LETTER = "Rechnung über 100 €\nMüller & Söhne, Straße 5"


@pytest.mark.parametrize("html", [False, True])
@pytest.mark.parametrize("raw, tail", [
    (_LETTER.encode() + b"\nx\xfcy", "\nxüy"),      # one line pasted from an old program
    (_LETTER.encode() + b" Gr\xc3", " GrÃ"),         # cut in the middle of a character
])
def test_one_damaged_byte_does_not_change_the_other_characters(raw, tail, html):
    assert converters._decode_text(raw, html=html) == _LETTER + tail
    meta = b'<meta charset="utf-8">'
    assert converters._decode_text(meta + raw, html=html) == meta.decode() + _LETTER + tail


@pytest.mark.parametrize("text", ["Müller Ã¼ Söhne Straße", "Größe", "À bientôt – «été»"])
def test_windows_text_is_not_taken_for_damaged_utf8(text):
    assert converters._decode_text(text.encode("cp1252")) == text


@pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
@pytest.mark.parametrize("html", [False, True])
def test_utf16_without_a_mark_at_its_start_is_recognised(codec, html):
    """„100 €“ became „100 ¬“."""
    assert converters._decode_text(_LETTER.encode(codec), html=html) == _LETTER


def test_utf16_with_a_few_letters_of_the_second_page_is_still_recognised():
    """Audit round 81: the lower byte of „Ā“ is a zero."""
    text = "Kundin Āda Āboliņa, Betrag 12,00"
    assert all(converters._decode_text(text.encode(codec)) == text for codec in ("utf-16-le", "utf-16-be"))


@pytest.mark.parametrize("pad", ["{}" + "\0" * 200, "\0" * 200 + "{}", "{}" + "\0" * 201, "\0" * 7 + "{}" + "\0" * 90 + "{}" + "\0" * 60])
@pytest.mark.parametrize("html", [False, True])
def test_text_padded_with_zeros_stays_readable(pad, html):
    """Audit round 80: a file a crash had padded (or one with fixed fields) was read as UTF-16, all of it became „?“."""
    text = "Kontoauszug 12.03.2026\nSaldo 1.234,56 EUR"
    raw = pad.replace("{}", text).encode("ascii")
    assert converters._decode_text(raw, html=html).replace("\0", "") == pad.replace("{}", text).replace("\0", "")
    assert converters._decode_text(text.encode("utf-16-le") + b"\0" * 200, html=html).rstrip("\0") == text


def test_a_character_that_cannot_be_read_is_announced():
    """Text of an old DOS program: „M?ller“ without a word about it."""
    assert converters.txt_to_pdf("Müller".encode("cp850")).warning == C._LOST_CHARS_NOTE
