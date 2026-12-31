# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Office (Word/Excel/PowerPoint) → PDF conversion logic.

Real Office automation can't run in a unit test (needs Office + COM + a desktop),
so win32com/pythoncom are mocked. The SaveAs/ExportAsFixedFormat mock writes a real
%PDF to the out path so office_via_com's read-back + %PDF check pass. These tests lock:
  • the per-format COM app + PDF format code (Word 17, Excel 0, PowerPoint 32),
  • the security hardening (macros off, ReadOnly, no external-link auto-update),
  • the unsupported-type guard,
so the pywin32 bump (and future edits) can't silently regress them.
"""
import sys
import types
from unittest.mock import MagicMock, patch

import pytest


def _import_converters():
    """Import the converters; without pywin32 (non-Windows) stub the COM modules just for the
    import and restore sys.modules afterwards (nothing leaks into other tests)."""
    saved = {}
    names = ("pythoncom", "pywintypes", "win32com", "win32com.client")
    try:
        import universal_importer.converters as mod
        return mod
    except ImportError:
        pass
    try:
        for n in names:
            saved[n] = sys.modules.get(n)
            sys.modules[n] = types.ModuleType(n)
        sys.modules["win32com"].client = sys.modules["win32com.client"]
        sys.modules.pop("universal_importer.converters", None)
        sys.modules.pop("universal_importer", None)
        import universal_importer.converters as mod
        return mod
    finally:
        for n, old in saved.items():
            if old is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = old


_conv = _import_converters()
office_via_com = _conv.office_via_com


@pytest.fixture(autouse=True)
def _stub_com_modules(monkeypatch):
    """The tests patch pythoncom/win32com.client by dotted name; make those resolve to the very
    module objects converters bound (stubs on machines without pywin32). monkeypatch restores."""
    for n in ("pythoncom", "pywintypes", "win32com", "win32com.client"):
        obj = {"pythoncom": getattr(_conv, "pythoncom", None),
               "win32com": getattr(_conv, "win32com", None)}.get(n)
        if n == "win32com.client":
            obj = getattr(_conv.win32com, "client", None)
        if obj is None and n == "pywintypes":
            obj = sys.modules.get(n) or types.ModuleType(n)
        if obj is not None:
            monkeypatch.setitem(sys.modules, n, obj)
    for fn in ("CoInitialize", "CoUninitialize"):
        if not hasattr(sys.modules["pythoncom"], fn):
            monkeypatch.setattr(sys.modules["pythoncom"], fn, lambda *a, **k: None, raising=False)
    if not hasattr(sys.modules["win32com.client"], "Dispatch"):
        monkeypatch.setattr(sys.modules["win32com.client"], "Dispatch", lambda *a, **k: None, raising=False)


_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n"


def _no_com():
    """Patch COM init/uninit to no-ops (real CoInitialize would touch the thread)."""
    return patch("pythoncom.CoInitialize"), patch("pythoncom.CoUninitialize")


def test_word_docx_readonly_no_linkupdate_pdf(tmp_path):
    src = tmp_path / "Rechnung.docx"
    src.write_bytes(b"stub")
    word = MagicMock()
    word.Documents.Count = 0                                   # holds no other file -> may quit
    doc = word.Documents.Open.return_value
    doc.SaveAs.side_effect = lambda out, *a, **k: open(out, "wb").write(_PDF)

    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx", return_value=word) as disp:
        result = office_via_com(str(src), ".docx")

    disp.assert_called_once_with("Word.Application")
    assert word.AutomationSecurity == 3                       # macros/DDE disabled
    assert word.Options.UpdateLinksAtOpen is False            # no external-link refresh
    _, open_kw = word.Documents.Open.call_args
    assert open_kw.get("ReadOnly") is True
    assert open_kw.get("AddToRecentFiles") is False
    _, save_kw = doc.SaveAs.call_args
    assert save_kw.get("FileFormat") == 17                    # 17 = PDF
    assert doc.Close.called and word.Quit.called
    assert result.name == "Rechnung.pdf"
    assert result.data.getvalue().startswith(b"%PDF")


def test_excel_xlsx_readonly_no_linkupdate_pdf(tmp_path):
    src = tmp_path / "Tabelle.xlsx"
    src.write_bytes(b"stub")
    excel = MagicMock()
    wb = excel.Workbooks.Open.return_value
    wb.ExportAsFixedFormat.side_effect = lambda fmt, out, *a, **k: open(out, "wb").write(_PDF)

    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx", return_value=excel) as disp:
        result = office_via_com(str(src), ".xlsx")

    disp.assert_called_once_with("Excel.Application")
    assert excel.AutomationSecurity == 3
    assert excel.AskToUpdateLinks is False
    _, open_kw = excel.Workbooks.Open.call_args
    assert open_kw.get("UpdateLinks") == 0                    # don't update external links
    assert open_kw.get("ReadOnly") is True
    fmt_arg = wb.ExportAsFixedFormat.call_args[0][0]
    assert fmt_arg == 0                                       # 0 = PDF
    assert result.data.getvalue().startswith(b"%PDF")


def test_powerpoint_pptx_readonly_pdf(tmp_path):
    src = tmp_path / "Folien.pptx"
    src.write_bytes(b"stub")
    pp = MagicMock()
    ppt = pp.Presentations.Open.return_value
    ppt.SaveAs.side_effect = lambda out, fmt, *a, **k: open(out, "wb").write(_PDF)

    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx", return_value=pp) as disp:
        result = office_via_com(str(src), ".pptx")

    disp.assert_called_once_with("PowerPoint.Application")
    assert pp.AutomationSecurity == 3
    _, open_kw = pp.Presentations.Open.call_args
    assert open_kw.get("ReadOnly") is True
    assert open_kw.get("WithWindow") is False
    fmt_arg = ppt.SaveAs.call_args[0][1]
    assert fmt_arg == 32                                      # 32 = PDF
    assert result.data.getvalue().startswith(b"%PDF")


def test_unsupported_office_type_raises(tmp_path):
    # .rtf is not in the Office allowlist (.doc/.docx/.odt/.xls/.xlsx/.ods/.ppt/.pptx/.odp).
    src = tmp_path / "x.rtf"
    src.write_bytes(b"stub")
    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx") as disp:
        with pytest.raises(ValueError, match="Nicht unterstützter"):
            office_via_com(str(src), ".rtf")
    disp.assert_not_called()                                  # bails before any COM app


def test_odf_types_route_to_office_app(tmp_path):
    """.odt/.ods/.odp are advertised in the file dialog and must route to the matching
    COM app (Word/Excel/PowerPoint) instead of being rejected as 'Nicht unterstützter'.
    The .rels external-target pre-scan is a no-op for ODF (a ZIP without .rels), so the
    stub bytes pass the scan and we reach Dispatch."""
    for ext, app in ((".odt", "Word.Application"),
                     (".ods", "Excel.Application"),
                     (".odp", "PowerPoint.Application")):
        src = tmp_path / f"doc{ext}"
        src.write_bytes(b"stub")  # not a real ODF, but the scan only refuses on a real .rels
        word = MagicMock()
        # make the SaveAs/ExportAsFixedFormat write a valid-looking PDF so we get past the check
        word.Documents.Open.return_value.SaveAs.side_effect = \
            lambda out, *a, **k: open(out, "wb").write(b"%PDF-1.7\n")
        word.Workbooks.Open.return_value.ExportAsFixedFormat.side_effect = \
            lambda fmt, out, *a, **k: open(out, "wb").write(b"%PDF-1.7\n")
        word.Presentations.Open.return_value.SaveAs.side_effect = \
            lambda out, *a, **k: open(out, "wb").write(b"%PDF-1.7\n")
        ci, cu = _no_com()
        with ci, cu, patch("win32com.client.DispatchEx", return_value=word) as disp:
            result = office_via_com(str(src), ext)
        disp.assert_called_once_with(app)
        assert result.data.getvalue().startswith(b"%PDF")


def test_nonpdf_output_rejected(tmp_path):
    """If SaveAs produces something that isn't a PDF, office_via_com must reject it."""
    src = tmp_path / "Rechnung.docx"
    src.write_bytes(b"stub")
    word = MagicMock()
    word.Documents.Count = 0                                   # holds no other file -> may quit
    doc = word.Documents.Open.return_value
    doc.SaveAs.side_effect = lambda out, *a, **k: open(out, "wb").write(b"not a pdf")

    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx", return_value=word):
        with pytest.raises(ValueError, match="kein gültiges PDF"):
            office_via_com(str(src), ".docx")


# --- OOXML external-reference pre-scan (attached template / linked content) ----
import zipfile as _zipfile  # noqa: E402

from universal_importer.converters import scan_ooxml_external_targets  # noqa: E402

_RELS_TPL = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '{rels}</Relationships>')


def _docx_with_rels(tmp_path, rels_xml, member="word/_rels/settings.xml.rels"):
    path = tmp_path / "doc.docx"
    with _zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
        z.writestr(member, _RELS_TPL.format(rels=rels_xml))
    return str(path)


def test_scan_flags_remote_attached_template(tmp_path):
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships/attachedTemplate" Target="https://evil.example/t.dotm" '
        'TargetMode="External"/>')
    assert scan_ooxml_external_targets(p) == "https://evil.example/t.dotm"


def test_scan_flags_unc_target(tmp_path):
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type=".../attachedTemplate" '
        r'Target="\\evil-host\share\t.dotm" TargetMode="External"/>')
    assert scan_ooxml_external_targets(p) == r"\\evil-host\share\t.dotm"


def test_scan_allows_hyperlinks_and_internal_rels(tmp_path):
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
        '2006/relationships/hyperlink" Target="https://example.org" TargetMode="External"/>'
        '<Relationship Id="rId2" Type=".../styles" Target="styles.xml"/>')
    assert scan_ooxml_external_targets(p) is None  # hyperlinks are not fetched on open


def test_scan_ignores_non_zip_legacy_files(tmp_path):
    legacy = tmp_path / "old.doc"
    legacy.write_bytes(b"\xd0\xcf\x11\xe0 legacy OLE stub")
    assert scan_ooxml_external_targets(str(legacy)) is None


def test_scan_flags_ftp_target(tmp_path):
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type=".../attachedTemplate" '
        'Target="ftp://evil.example/t.dotm" TargetMode="External"/>')
    assert scan_ooxml_external_targets(p) == "ftp://evil.example/t.dotm"


def _corrupt_rels_local_header(path, member="word/_rels/settings.xml.rels"):
    """Smash the .rels member's LOCAL file header signature: is_zipfile (EOCD) and
    namelist() (central directory) still work, but z.open(member) raises — the
    shape of a zip Python can't read while Word's lenient OPC parser might."""
    data = bytearray(open(path, "rb").read())
    idx = data.find(member.encode())  # first hit = the local header's name field
    assert idx >= 30
    data[idx - 30:idx - 26] = b"XXXX"
    open(path, "wb").write(bytes(data))


def test_scan_fails_closed_on_unreadable_rels_member(tmp_path):
    from universal_importer.converters import SCAN_UNREADABLE
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type=".../attachedTemplate" '
        'Target="https://evil.example/t.dotm" TargetMode="External"/>')
    _corrupt_rels_local_header(p)
    assert _zipfile.is_zipfile(p)  # still a zip as far as is_zipfile is concerned
    assert scan_ooxml_external_targets(p) == SCAN_UNREADABLE  # fail CLOSED, not None


def test_office_via_com_refuses_unscannable_zip(tmp_path):
    """A zip whose .rels can't be parsed must be REFUSED before any COM open —
    a parse error must not fail open (Word might still resolve the template)."""
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type=".../attachedTemplate" '
        'Target="https://evil.example/t.dotm" TargetMode="External"/>')
    _corrupt_rels_local_header(p)
    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx") as disp:
        with pytest.raises(ValueError, match="externe Vorlage/Quelle"):
            office_via_com(p, ".docx")
    disp.assert_not_called()


def test_scan_fails_closed_on_entry_bomb(tmp_path, monkeypatch):
    import universal_importer.converters as conv
    monkeypatch.setattr(conv, "_RELS_MAX_ENTRIES", 3)
    p = _docx_with_rels(tmp_path, "")  # 3 members
    with _zipfile.ZipFile(p, "a") as z:
        z.writestr("word/extra.xml", "<x/>")  # 4th member → over the (patched) cap
    assert scan_ooxml_external_targets(p) == conv.SCAN_UNREADABLE


def test_scan_fails_closed_on_oversized_rels(tmp_path):
    """A .rels padded past the 4 MB read cap (entry COUNT stays tiny, so the entry
    cap doesn't fire) hides a malicious External attachedTemplate BEYOND the cap from
    the regex → must fail CLOSED on the truncated read, not fail open."""
    import universal_importer.converters as conv
    pad = "A" * (conv._RELS_MAX_BYTES + 1024)  # push the malicious tag past the read cap
    rels = ('<!-- ' + pad + ' -->'
            '<Relationship Id="rId1" Type=".../attachedTemplate" '
            'Target="https://evil.example/t.dotm" TargetMode="External"/>')
    p = _docx_with_rels(tmp_path, rels)
    assert scan_ooxml_external_targets(p) == conv.SCAN_UNREADABLE  # fail CLOSED


def test_office_via_com_refuses_oversized_rels(tmp_path):
    """The oversized-.rels case must be refused before any COM Dispatch."""
    import universal_importer.converters as conv
    pad = "A" * (conv._RELS_MAX_BYTES + 1024)
    rels = ('<!-- ' + pad + ' -->'
            '<Relationship Id="rId1" Type=".../attachedTemplate" '
            'Target="https://evil.example/t.dotm" TargetMode="External"/>')
    p = _docx_with_rels(tmp_path, rels)
    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx") as disp:
        with pytest.raises(ValueError, match="externe Vorlage/Quelle"):
            office_via_com(p, ".docx")
    disp.assert_not_called()


def test_office_via_com_refuses_external_template_before_any_com(tmp_path):
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type=".../attachedTemplate" '
        'Target="https://evil.example/t.dotm" TargetMode="External"/>')
    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx") as disp:
        with pytest.raises(ValueError, match="externe Vorlage/Quelle"):
            office_via_com(p, ".docx")
    disp.assert_not_called()  # refused BEFORE Word could resolve the template


def test_word_quit_runs_even_when_conversion_fails(tmp_path):
    # a failed SaveAs must not leak a hidden WINWORD process — Quit always runs
    src = tmp_path / "Rechnung.docx"
    src.write_bytes(b"stub")
    word = MagicMock()
    word.Documents.Count = 0                                   # holds no other file -> may quit
    doc = word.Documents.Open.return_value
    doc.SaveAs.side_effect = RuntimeError("COM exploded")

    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx", return_value=word):
        with pytest.raises(RuntimeError, match="COM exploded"):
            office_via_com(str(src), ".docx")
    assert doc.Close.called and word.Quit.called


# --- M5 (audit 2026-11-03): the regex-based .rels scan was bypassable. These three
# shapes are valid XML that Word parses, but the old _REL_ATTR_RE missed them.

def test_scan_flags_single_quoted_attributes(tmp_path):
    p = _docx_with_rels(tmp_path,
        "<Relationship Id='rId1' Type='.../attachedTemplate' "
        "Target='https://evil.example/t.dotm' TargetMode='External'/>")
    assert scan_ooxml_external_targets(p) == "https://evil.example/t.dotm"


def test_scan_flags_character_reference_target(tmp_path):
    # &#92; = backslash: the decoded target is the UNC path \\evil-host\share\t.dotm
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type=".../attachedTemplate" '
        'Target="&#92;&#92;evil-host&#92;share&#92;t.dotm" TargetMode="&#69;xternal"/>')
    assert scan_ooxml_external_targets(p) == "\\\\evil-host\\share\\t.dotm"


def test_scan_flags_prefixed_relationship_element(tmp_path):
    rels = ('<?xml version="1.0"?>'
            '<r:Relationships xmlns:r="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<r:Relationship Id="rId1" Type=".../attachedTemplate" '
            'Target="https://evil.example/t.dotm" TargetMode="External"/>'
            '</r:Relationships>')
    path = tmp_path / "doc.docx"
    with _zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
        z.writestr("word/_rels/settings.xml.rels", rels)
    assert scan_ooxml_external_targets(str(path)) == "https://evil.example/t.dotm"


def test_scan_fails_closed_on_unparseable_rels_xml(tmp_path):
    from universal_importer.converters import SCAN_UNREADABLE
    p = _docx_with_rels(tmp_path, "<Relationship unclosed")
    assert scan_ooxml_external_targets(p) == SCAN_UNREADABLE


# --- M-1 (QS-Gegenprüfung 2026-11-04): folding attribute names to their LOCAL name let
# a namespaced/case-variant duplicate (x:TargetMode, targetMode) override the real OPC
# attribute in the scan while Word only reads the exact unqualified spelling. Any such
# look-alike must fail CLOSED.

def test_scan_not_fooled_by_namespaced_targetmode_duplicate(tmp_path):
    from universal_importer.converters import SCAN_UNREADABLE
    p = _docx_with_rels(tmp_path,
        '<Relationship xmlns:x="urn:x" Id="rId1" Type=".../attachedTemplate" '
        'Target="https://evil.example/t.dotm" TargetMode="External" x:TargetMode="Internal"/>')
    assert scan_ooxml_external_targets(p) == SCAN_UNREADABLE


def test_scan_not_fooled_by_namespaced_type_duplicate(tmp_path):
    from universal_importer.converters import SCAN_UNREADABLE
    p = _docx_with_rels(tmp_path,
        '<Relationship xmlns:x="urn:x" Id="rId1" Type=".../attachedTemplate" '
        'x:Type=".../hyperlink" Target="https://evil.example/t.dotm" TargetMode="External"/>')
    assert scan_ooxml_external_targets(p) == SCAN_UNREADABLE


def test_scan_fails_closed_on_case_variant_targetmode(tmp_path):
    # Only `targetMode` (wrong case, no exact TargetMode): the scan must not guess
    # what Word does with it — refuse the document.
    from universal_importer.converters import SCAN_UNREADABLE
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type=".../attachedTemplate" '
        'Target="https://evil.example/t.dotm" targetMode="External"/>')
    assert scan_ooxml_external_targets(p) == SCAN_UNREADABLE


# --- A-1/A-2/A-3 (QS-Delta-Review 2026-11-04): further fail-open gaps in the scan ----

def test_scan_fails_closed_on_duplicate_zip_entry_names(tmp_path):
    """Two ZIP entries with the SAME name: CPython's zipfile reads the LAST one, Word's
    own OPC reader may read the first — the scan must never bet on which. Refuse."""
    from universal_importer.converters import SCAN_UNREADABLE
    evil = _RELS_TPL.format(rels=(
        '<Relationship Id="rId1" Type=".../attachedTemplate" '
        'Target="https://evil.example/t.dotm" TargetMode="External"/>'))
    harmless = _RELS_TPL.format(rels='')
    path = tmp_path / "dup.docx"
    with _zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", "<w:document/>")
        z.writestr("word/_rels/settings.xml.rels", evil)      # first: evil
        z.writestr("word/_rels/settings.xml.rels", harmless)  # last: what zipfile reads
    assert scan_ooxml_external_targets(str(path)) == SCAN_UNREADABLE


def test_scan_fails_closed_on_nonstandard_targetmode_value(tmp_path):
    """' External' / 'External ' are not the exact OPC enum value — whether Word trims
    them is unknowable here, so the scan must refuse instead of treating them as
    internal (the old fail-OPEN)."""
    from universal_importer.converters import SCAN_UNREADABLE
    for value in (" External", "External ", "External\t"):
        p = _docx_with_rels(tmp_path,
            f'<Relationship Id="rId1" Type=".../attachedTemplate" '
            f'Target="https://evil.example/t.dotm" TargetMode="{value}"/>')
        assert scan_ooxml_external_targets(p) == SCAN_UNREADABLE, value


def test_scan_fails_closed_on_case_variant_relationship_element(tmp_path):
    """<relationship> (wrong case) — same 'never guess what Word accepts' rule as for
    attribute look-alikes: refuse rather than skip."""
    from universal_importer.converters import SCAN_UNREADABLE
    p = _docx_with_rels(tmp_path,
        '<relationship Id="rId1" Type=".../attachedTemplate" '
        'Target="https://evil.example/t.dotm" TargetMode="External"/>')
    assert scan_ooxml_external_targets(p) == SCAN_UNREADABLE


def test_scan_accepts_exact_internal_and_absent_targetmode(tmp_path):
    """The exact enum values stay accepted: Internal (and absent = Internal default)
    never flags, exact External still returns the target."""
    p = _docx_with_rels(tmp_path,
        '<Relationship Id="rId1" Type=".../attachedTemplate" '
        'Target="styles.xml" TargetMode="Internal"/>'
        '<Relationship Id="rId2" Type=".../styles" Target="styles.xml"/>')
    assert scan_ooxml_external_targets(p) is None


def test_office_uses_private_dispatchex_instance_not_running_app(tmp_path):
    """R1-03: Dispatch() attaches to the user's running Word and our finally-Quit()
    would close their session; DispatchEx starts a private instance."""
    src = tmp_path / "x.docx"
    src.write_bytes(b"stub")
    word = MagicMock()
    word.Documents.Open.return_value.SaveAs.side_effect = (
        lambda out, *a, **k: open(out, "wb").write(_PDF))
    ci, cu = _no_com()
    with ci, cu, patch("win32com.client.DispatchEx", return_value=word) as ex, \
            patch("win32com.client.Dispatch") as plain:
        office_via_com(str(src), ".docx")
    ex.assert_called_once_with("Word.Application")
    plain.assert_not_called()
