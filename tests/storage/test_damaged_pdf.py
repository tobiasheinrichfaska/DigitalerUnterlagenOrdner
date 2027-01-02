# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""A damaged PDF is repaired or refused with a reason: lost pages are always named, the preview shows what will be saved, the
damaged original is never replaced silently, one bad file never blocks the whole document."""
import email.message
import io
import random
import re
import tarfile
import zipfile
from email.message import EmailMessage

import pikepdf
import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from core import sniff
from core.api import CoreApi
from core.engine import RealEngine
from helpers import create_valid_pdf, pdfium_page_texts
from infra import tools
from infra.tools import sanitize_pdf
from pdf_support import (
    blank_pages, changed_pdf, counted_leaf, first_entry, form_with_looks, import_bytes, import_files, layered_pdf,
    numbered_pdf, pages_pdf, pdf_file, pdf_in_a_zip, saved_bytes, saved_with_variants, without_page, write_file,
    zip_bytes,
)
from services.render import render_pdf_to_images
from tests.export.test_form_fields_survive_copies import form


# --- audit round 42
def test_a_repaired_cut_off_pdf_says_that_pages_may_be_missing(tmp_path):
    data = create_valid_pdf()
    cut = tmp_path / "Auszug.pdf"
    cut.write_bytes(data[:data.rindex(b"%%EOF")])
    api = CoreApi()
    repair = api.open(None, str(cut))["repair"][0]
    fixed = api.repair(repair["token"])
    assert fixed["ok"], fixed
    assert "Seiten können fehlen" in api.open(None, fixed["path"])["warning"]


# --- audit round 44
def _locked(user="geheim"):
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(create_valid_pdf())) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(user=user, owner="chef", R=6))
    return out.getvalue()


def _mail(members):
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = "a@example.com", "b@example.com", "Post"
    msg.set_content("Text")
    for name, data in members.items():
        msg.add_attachment(data, maintype="application", subtype="octet-stream", filename=name)
    return "post.eml", msg.as_bytes()


@pytest.mark.parametrize("pack", [zip_bytes, _mail])
def test_a_password_pdf_in_a_container_is_refused_and_does_not_block_saving(tmp_path, pack):
    api, sid, _resp, names = import_bytes(tmp_path, *pack({"lohn.pdf": _locked(), "gut.pdf": create_valid_pdf()}))
    assert any(n.startswith("lohn.pdf") and "Datei ist passwortgeschützt" in n for n in names), names
    saved = api.save(sid, str(tmp_path / "m.belegtool"))
    assert saved["ok"], saved


def test_a_pdf_with_owner_restrictions_only_is_still_imported(tmp_path):
    api, sid, resp, names = import_bytes(tmp_path, *zip_bytes({"info.pdf": _locked(user="")}))
    assert "verschlüsseltes PDF" in resp["notice"]
    assert not any("nicht importierbar" in n for n in names), names
    assert api.save(sid, str(tmp_path / "m.belegtool"))["ok"]


# --- audit round 45
def _no_startxref():
    data = pages_pdf()
    return data[:data.rindex(b"startxref")] + b"%%EOF\n"


def _no_endstream():
    return pages_pdf().replace(b"endstream", b"", 1)


def _leaves(node):
    return [node] if not node["is_folder"] else [x for c in node["children"] for x in _leaves(c)]


def _names(node):
    return [node["name"]] + [x for c in node["children"] for x in _names(c)]


@pytest.mark.parametrize("pack", [pdf_file, pdf_in_a_zip])
@pytest.mark.parametrize("damage", [_no_startxref, _no_endstream])
def test_a_repairable_pdf_keeps_every_page_through_save_export_and_datev(tmp_path, pack, damage):
    good = tmp_path / "gut.pdf"
    good.write_bytes(create_valid_pdf())
    api, sid, resp = import_files(pack(tmp_path, damage()), good)
    assert resp["ok"], resp
    saved = api.save(sid, str(tmp_path / "m.belegtool"))
    assert saved["ok"], saved
    exported = api.export(sid, str(tmp_path / "e.pdf"), None, {"toc": False})
    assert exported["ok"] and not exported.get("warning"), exported
    for data in ((tmp_path / "m.belegtool").read_bytes(), (tmp_path / "e.pdf").read_bytes(),
                 api._datev_effective_bytes(sid)):
        text = " ".join(pdfium_page_texts(data))
        assert re.findall(r"SEITE \d", text) == ["SEITE 1", "SEITE 2", "SEITE 3"]


def test_a_page_level_split_export_keeps_the_pages_of_a_damaged_pdf(tmp_path):
    api, sid, _resp = import_files(pdf_file(tmp_path, _no_endstream()))
    resp = api.export(sid, str(tmp_path / "e.pdf"), None, {"split_pages": 1, "split_level": "page"})
    assert resp["ok"] and not resp.get("warning"), resp
    text = " ".join(t for p in sorted(tmp_path.glob("e*.pdf")) for t in pdfium_page_texts(p.read_bytes()))
    assert {"SEITE 1", "SEITE 2", "SEITE 3"} <= set(re.findall(r"SEITE \d", text))


def test_a_member_without_pages_is_named_and_does_not_block_saving(tmp_path):
    api, sid, resp = import_files(pdf_in_a_zip(tmp_path, b"%PDF-1.4\nkaputt\n%%EOF"))
    names = _names(resp["tree"])
    assert any("nicht importierbar (Datei enthält keine lesbaren Seiten)" in n for n in names), names
    assert api.save(sid, str(tmp_path / "m.belegtool"))["ok"]


def test_a_failed_copy_leaves_nothing_behind_in_the_writer():
    from pypdf import PdfWriter
    from infra.pdf_pages import append_document
    writer = PdfWriter()
    append_document(writer, pages_pdf(1))
    before = len(writer._objects)
    with pytest.raises(Exception):
        append_document(writer, b"%PDF-1.4\nkaputt\n%%EOF")
    append_document(writer, _no_endstream())
    clean = PdfWriter()
    append_document(clean, pages_pdf(1))
    append_document(clean, pages_pdf(3))
    assert len(writer.pages) == 4 and before < len(writer._objects) <= len(clean._objects)


@pytest.mark.parametrize("pack", [pdf_file, pdf_in_a_zip])
def test_a_page_missing_in_the_source_is_announced(tmp_path, pack):
    data, n = re.subn(rb"(/Kids \[ \d+ 0 R )(\d+)( 0 R)", lambda m: m[1] + b"9" * len(m[2]) + m[3], pages_pdf())
    assert n == 1  # the second page is an object the file does not have
    api, sid, resp = import_files(pack(tmp_path, data))
    assert "In der Datei beschädigte Seiten fehlen (Anzahl: 1)" in (resp.get("warning") or ""), resp
    assert api.save(sid, str(tmp_path / "m.belegtool"))["ok"]


@pytest.mark.parametrize("block", range(3))
@pytest.mark.parametrize("pack", [pdf_file, pdf_in_a_zip])
def test_whatever_is_imported_can_be_saved(tmp_path, pack, block):
    """Random damage: refused, or imported and then saved with every page the entry shows."""
    source = pages_pdf()
    problems = []
    for seed in range(block * 50, (block + 1) * 50):
        rnd = random.Random(seed)
        data = bytearray(source)
        for _ in range(rnd.randint(1, 4)):
            at = rnd.randrange(len(data) - 20)
            if rnd.random() < 0.5:
                data[at:at + rnd.randint(1, 12)] = b""
            else:
                data[at] = rnd.randrange(256)
        api, sid, resp = import_files(pack(tmp_path, bytes(data)))
        if not resp["ok"] or not _leaves(resp["tree"]):  # refused; in an archive as an entry without pages
            continue
        saved = api.save(sid, str(tmp_path / "m.belegtool"))
        shown = sum(n["pdf_length"] for n in _leaves(resp["tree"]))
        if not saved["ok"] or len(pdfium_page_texts((tmp_path / "m.belegtool").read_bytes())) != shown:
            problems.append((seed, shown, saved.get("error")))
    assert not problems


# --- audit round 46
LOST = "In der Datei beschädigte Seiten fehlen (Anzahl: 1)"


def _table_too(data):
    """The cross-reference table is broken as well: qpdf rebuilds it and tidies the page tree."""
    return data.replace(b"startxref\n", b"startxref\n9")


@pytest.mark.parametrize("pack", [pdf_file, pdf_in_a_zip])
@pytest.mark.parametrize("more", [bytes, _table_too])
def test_a_lost_page_is_named_on_import(tmp_path, pack, more):
    _api, _sid, resp = import_files(pack(tmp_path, more(without_page(pages_pdf(), 2))))
    assert resp["ok"] and LOST in (resp.get("warning") or ""), resp.get("warning")


@pytest.mark.parametrize("pages", [2, 3])
def test_a_lost_page_is_named_on_open_and_the_file_is_not_overwritten(tmp_path, pages):
    path = pdf_file(tmp_path, without_page(pages_pdf(pages), 2))
    api = CoreApi()
    resp = api.open(None, str(path))
    assert resp["ok"] and LOST in (resp.get("warning") or ""), resp.get("warning")
    assert api.document_path(resp["session"]) is None


def test_a_lost_page_is_named_after_a_repair(tmp_path):
    path = pdf_file(tmp_path, b"GARBAGEGARBAGE\n" + without_page(pages_pdf(), 2))
    api = CoreApi()
    refused = api.open(None, str(path))
    repaired = api.repair(refused["repair"][0]["token"])
    assert repaired["ok"], repaired
    resp = api.open(None, repaired["path"])
    assert LOST in (resp.get("warning") or ""), resp.get("warning")


@pytest.mark.parametrize("pack", [pdf_file, pdf_in_a_zip])
def test_the_preview_shows_the_pages_that_are_saved(tmp_path, pack):
    api, sid, _resp = import_files(pack(tmp_path, without_page(pages_pdf(), 1)))
    entry = first_entry(api, sid)
    shown = [t.strip() for t in pdfium_page_texts(entry.original_data)]
    assert shown == ["SEITE 2", "SEITE 3"] and entry.pdf_length == 2


def test_healthy_and_harmlessly_damaged_files_keep_their_bytes(tmp_path):
    for data in (pages_pdf(), pages_pdf() + b"\n\n"):
        api, sid, resp = import_files(pdf_file(tmp_path, data))
        assert not resp.get("warning") and first_entry(api, sid).original_data == data


@pytest.mark.parametrize("block", range(3))
def test_random_damage_is_never_silent_about_lost_pages(tmp_path, block):
    source, problems = pages_pdf(4), []
    for seed in range(1000 + block * 50, 1050 + block * 50):
        rnd = random.Random(seed)
        data = bytearray(source)
        for _ in range(rnd.randint(1, 4)):
            at = rnd.randrange(len(data) - 20)
            if rnd.random() < 0.5:
                data[at:at + rnd.randint(1, 12)] = b""
            else:
                data[at] = rnd.randrange(256)
        api, sid, resp = import_files(pdf_file(tmp_path, bytes(data)))
        if not resp["ok"]:
            continue
        entry = first_entry(api, sid)
        if len(pdfium_page_texts(entry.original_data)) != entry.pdf_length:
            problems.append((seed, "preview"))
        if sum(n["pdf_length"] for n in _leaves(resp["tree"])) < 4 and not resp.get("warning"):
            problems.append((seed, "silent"))
    assert not problems


def test_the_damaged_original_is_replaced_only_after_asking(tmp_path):
    data = without_page(pages_pdf(2), 2)
    path = pdf_file(tmp_path, data)
    api = CoreApi()
    sid = api.open(None, str(path))["session"]
    resp = api.save(sid, str(path))
    assert not resp["ok"] and path.read_bytes() == data, resp


# --- audit round 47
@pytest.mark.parametrize("count", [b"1", b"2", b"9"])
def test_a_wrong_page_count_does_not_hide_pages_from_the_preview(tmp_path, count):
    data = pages_pdf().replace(b"/Count 3", b"/Count " + count)
    api, sid, resp = import_files(pdf_file(tmp_path, data))
    entry = first_entry(api, sid)
    assert not resp.get("warning") and entry.pdf_length == 3
    assert len(render_pdf_to_images(entry.original_data, 30)) == 3


# --- audit round 49
def _scan(seed):
    out = io.BytesIO()
    Image.effect_noise((60, 80), 60).save(out, "PDF")
    return out.getvalue()


@pytest.mark.parametrize("special", [lambda: form(False, "Wert"), lambda: layered_pdf(1)], ids=["form", "layers"])
def test_a_cut_off_file_can_still_be_repaired(tmp_path, special):
    data = saved_bytes(tmp_path / "m.belegtool", counted_leaf("F", special()), *[counted_leaf(f"b{i}", _scan(i)) for i in range(60)])
    for cut in (60, len(data) // 10):
        broken = tmp_path / "ab.belegtool"
        broken.write_bytes(data[:-cut])
        api = CoreApi()
        refused = api.open(None, str(broken))
        assert not refused["ok"]
        repaired = api.repair(refused["repair"][0]["token"])
        assert repaired["ok"], repaired
        sid = api.open(None, repaired["path"])["session"]
        assert sum(n.pdf_length for n in api.session_token(sid).document.root.iter() if not n.is_folder) == 61


# --- audit round 50
def _pixels(data):
    return [im.convert("L").tobytes() for im in render_pdf_to_images(data, 72)]


def test_a_broken_field_list_does_not_stop_a_tolerant_copy():
    from formats.pdf_forms import concat_pages
    broken = changed_pdf(form_with_looks(False), lambda pdf, _f: pdf.Root.AcroForm.__setitem__("/Fields", 5))
    out = concat_pages([(broken, None), (form_with_looks(True), None)], on_error=lambda *_a: None)
    with pikepdf.open(io.BytesIO(out)) as pdf:
        assert len(pdf.pages) == 2


def test_a_cut_off_file_with_saved_variants_is_repaired(tmp_path):
    target = saved_with_variants(tmp_path)
    target.write_bytes(target.read_bytes()[:-60])
    api = CoreApi()
    fixed = api.repair(api.open(None, str(target))["repair"][0]["token"])
    assert fixed["ok"], fixed
    assert len(api.open(None, fixed["path"])["tree"]["children"]) == 3


def test_the_preview_of_a_damaged_pdf_shows_what_will_be_saved():
    """The cross-reference table points one page's content into nowhere: pdfium and pikepdf differ."""
    from infra.tools import prepare_import
    pdf = pikepdf.new()
    for i in range(3):
        pdf.add_blank_page(page_size=(200, 200))
        pdf.pages[i].Contents = pdf.make_stream(b"0 0 100 100 re f")
    out = io.BytesIO()
    pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.disable)
    data = out.getvalue().replace(b"\nstartxref\n", b"\nstartxref\n9")
    ready = prepare_import(data)
    assert ready.lost_pages == 0
    saved = RealEngine().merge([ready.data])
    assert _pixels(ready.data) == _pixels(saved)
    with pikepdf.open(io.BytesIO(ready.data)) as fixed:
        assert not fixed.get_warnings()  # both libraries read a sound file from here on


@pytest.mark.parametrize("key, first, second", [
    ("/MediaBox", [0, 0, 200, 300], [0, 0, 300, 200]), ("/CropBox", None, [0, 0, 90, 50]), ("/Rotate", None, 90),
    # the other way round nothing may be inherited from the list either (audit round 86)
    ("/MediaBox", [0, 0, 200, 300], None), ("/CropBox", [0, 0, 90, 50], None), ("/Rotate", 90, None)])
def test_a_page_with_another_parent_keeps_its_look(key, first, second):
    """Audit rounds 84, 85: pdfium takes the size from the parent the page names, the page copy from the one listing it."""
    from infra.tools import prepare_import
    pdf = pikepdf.new()
    branches = [pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Pages, Count=1, Parent=pdf.Root.Pages,
                                                     MediaBox=[-50, -50, 200, 300])) for _ in range(2)]
    for branch, value in zip(branches, (first, second)):
        if value is not None:
            branch[key] = value
        elif key in branch:
            del branch[key]
        branch.Kids = pikepdf.Array([pdf.make_indirect(pikepdf.Dictionary(
            Type=pikepdf.Name.Page, Parent=branch, Contents=pdf.make_stream(b"0 0 100 50 re f")))])
    pdf.Root.Pages.Kids, pdf.Root.Pages.Count = pikepdf.Array(branches), 2
    for crossed in (False, True):
        if crossed:
            branches[0].Kids[0].Parent = branches[1]
        out = io.BytesIO()
        pdf.save(out)
        ready = prepare_import(out.getvalue())
        assert ready.lost_pages == 0 and (ready.data == out.getvalue()) is not crossed
        assert _pixels(ready.data) == _pixels(out.getvalue())  # as every viewer shows it
        with pikepdf.open(io.BytesIO(ready.data), inherit_page_attributes=False) as done:
            assert all(kid.Parent.objgen == branch.objgen for branch in done.Root.Pages.Kids for kid in branch.Kids)
        assert _pixels(ready.data) == _pixels(RealEngine().merge([ready.data]))


def test_a_page_of_fields_only_is_no_emptied_page():
    """Audit round 52: such a page has no content stream, but it shows the same as before."""
    from infra.tools import prepare_import
    data = changed_pdf(form_with_looks(False), lambda pdf, _f: pdf.pages[0].obj.__delitem__("/Contents"))
    start = data.rindex(b"startxref")
    ready = prepare_import(data[:start] + b"startxref\n9999999\n%%EOF\n")
    assert ready.lost_pages == 0
    assert _pixels(ready.data) == _pixels(data)


def test_a_page_dropped_for_its_errors_is_counted():
    """Audit round 53: the second page object lost its text; qpdf leaves the page out while opening."""
    from infra.pdf_pages import dropped_pages
    page = b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Resources<<>>>>"
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Count 3/Kids[3 0 R 4 0 R 5 0 R]>>",
               page, b"<</Rotate 0>>", page]
    data = b"%PDF-1.4\n" + b"".join(b"%d 0 obj\n%s\nendobj\n" % (i, o) for i, o in enumerate(objects, 1))
    data += b"trailer<</Size 6/Root 1 0 R>>\nstartxref\n9\n%%EOF\n"
    with pikepdf.open(io.BytesIO(data), suppress_warnings=True, inherit_page_attributes=False) as pdf:
        assert len(pdf.pages) == 2
        assert dropped_pages(pdf.get_warnings()) == 1


# --- audit round 58
def _lines_pdf(pages=4) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(595, 842), pageCompression=1)
    for i in range(pages):
        for j in range(40):
            c.drawString(50, 780 - j * 15, f"Seite {i + 1} Zeile {j} Betrag {i * 100 + j},00")
        c.showPage()
    c.save()
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(buf.getvalue())) as pdf:
        pdf.save(out, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return out.getvalue()


def _hole_over_the_end_of_a_page(data: bytes) -> bytes:
    with pikepdf.open(io.BytesIO(data)) as pdf:
        raw = pdf.pages[1].Contents.read_raw_bytes()
    at = data.index(raw) + len(raw) - 100
    return data[:at] + bytes(300) + data[at + 300:]


def test_a_page_whose_content_is_cut_by_a_hole_is_reported():
    data = _hole_over_the_end_of_a_page(_lines_pdf())
    with pikepdf.open(io.BytesIO(data)) as pdf:  # the case: the length is stated, nothing is delivered
        page = pdf.pages[1].Contents
        assert int(page.Length) > 0 and page.read_raw_bytes() == b""
    assert tools.prepare_import(data).lost_pages >= 1


@pytest.mark.parametrize("hole, lost", [(False, set()), (True, {1})])
def test_a_page_with_an_unreadable_length_counts_only_if_its_content_is_gone(hole, lost):
    """Audit round 78: qpdf finds the content without the length; the page was named as lost all the same."""
    data = _lines_pdf()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        raw = pdf.pages[1].Contents.read_raw_bytes()
        length = str(len(raw)).encode()
    at = data.index(raw)
    stated = data.rindex(b"/Length " + length, 0, at) + len(b"/Length ")
    data = data[:stated] + b"/x".ljust(len(length)) + data[stated + len(length):]
    if hole:
        end = data.index(b"endstream", at)  # with "endobj" behind it: nothing tells where the content ends
        data = data[:end] + bytes(17) + data[end + 17:]
    assert tools.cut_pages(data) == lost


def test_healthy_files_stay_byte_for_byte_and_without_notice():
    data = _lines_pdf()
    assert tools.prepare_import(data)[:3] == (data, False, 0)
    with pikepdf.open(io.BytesIO(data)) as pdf:  # pages that really are blank are no damage
        pdf.pages[0].Contents = pdf.make_stream(b"")
        del pdf.pages[1]["/Contents"]
        pdf.pages[2].Contents = pikepdf.Array([pdf.make_stream(b""), pdf.make_stream(b"q Q")])
        out = io.BytesIO()
        pdf.save(out)
    assert tools.prepare_import(out.getvalue())[:3] == (out.getvalue(), False, 0)


def test_a_blank_page_of_an_encrypted_file_is_no_damage():
    for revision, aes in ((3, False), (4, True), (6, True)):
        out = io.BytesIO()
        with pikepdf.open(io.BytesIO(_lines_pdf())) as pdf:
            pdf.pages[0].Contents = pdf.make_stream(b"")
            pdf.save(out, encryption=pikepdf.Encryption(owner="o", user="", R=revision, aes=aes, metadata=aes))
        assert tools.prepare_import(out.getvalue())[1:3] == (True, 0), revision


# --- corpus findings CP-1 ... CP-3
def test_cp2_junk_before_header_is_normalised():
    data = b"JUNK" * 375 + numbered_pdf(3)
    out = sanitize_pdf(data)
    assert len(pdfium_page_texts(out)) == 3


# --- review round 9
# --- R9-5 ---------------------------------------------------------------
def _pages_is_page_pdf():
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Page /MediaBox [0 0 200 200] >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xo = len(out)
    out += b"xref\n0 3\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size 3 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % xo


def test_r9_5_pdfium_readable_file_is_accepted_when_pikepdf_reads_zero():
    from formats.pdf_storage import PDFStorage
    st = PDFStorage(_pages_is_page_pdf())
    assert len(st.root.children) == 1


def test_r9_5_unreadable_file_still_refused():
    from formats.pdf_storage import PDFStorage
    with pytest.raises(ValueError, match="keine lesbaren Seiten"):
        PDFStorage(b"%PDF-1.4\n<< /Type /Catalog >>\n%%EOF")


# --- audit 2026-12-13
# --- 5: PDFs inside containers go through the content check ----------------------
def _zip_of(name, data):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(name, data)
    return "c.zip", out.getvalue()


def _tar_of(name, data):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as t:
        info = tarfile.TarInfo(name)
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    return "c.tar", out.getvalue()


def _eml_of(name, data):
    mail = email.message.EmailMessage()
    mail["From"] = "a@example.org"
    mail["Subject"] = "Beleg"
    mail.set_content("siehe Anhang")
    mail.add_attachment(data, maintype="application", subtype="pdf", filename=name)
    return "c.eml", bytes(mail)


def _damaged():
    good = blank_pages()
    return {
        "polyglot": (good + _zip_of("a.txt", b"x" * 50)[1], "zugleich PDF und ZIP"),
        "truncated": (good[:good.rfind(b"%%EOF")], "unvollständig"),
        "prefixed": (b"\x1b%-12345X@PJL ENTER LANGUAGE=PDF\r\n" + good, "vor dem PDF-Anfang"),
    }


def _import_names(tmp_path, container, member, data):
    name, blob = container(member, data)
    api = CoreApi()
    sid = api.open(None, None)["session"]
    res = api.import_paths(sid, [write_file(tmp_path / name, blob)])
    assert res["ok"], res
    nodes = list(api._sessions[sid].document.root.iter())
    return nodes


@pytest.mark.parametrize("container", [_zip_of, _tar_of, _eml_of])
@pytest.mark.parametrize("case", ["polyglot", "truncated", "prefixed"])
def test_damaged_pdf_in_a_container_is_refused_with_the_reason(tmp_path, container, case):
    data, reason = _damaged()[case]
    nodes = _import_names(tmp_path, container, "beleg.pdf", data)
    assert any("beleg.pdf – nicht importierbar" in n.name and reason in n.name for n in nodes)
    assert not any(not n.is_folder and n.name.startswith("beleg") for n in nodes)


def _common_pdfs():
    base = blank_pages()
    attached = pikepdf.open(io.BytesIO(base))
    attached.attachments["daten.zip"] = _zip_of("a.txt", b"y" * 50)[1]
    out = io.BytesIO()
    attached.save(out)
    return {
        "plain": base,
        "linearised": blank_pages(linearize=True),
        "object_streams": blank_pages(object_stream_mode=pikepdf.ObjectStreamMode.generate),
        "junk_after_eof": base + b"\r\n" + b"\0" * 2000,
        "bom": b"\xef\xbb\xbf\r\n" + base,
        "zip_attachment": out.getvalue(),
    }


@pytest.mark.parametrize("case", sorted(_common_pdfs()))
def test_common_real_pdfs_in_a_container_are_imported(tmp_path, case):
    nodes = _import_names(tmp_path, _zip_of, "beleg.pdf", _common_pdfs()[case])
    assert any(not n.is_folder and n.name.startswith("beleg") for n in nodes), [n.name for n in nodes]


# --- 6: .dbeleg is a PDF and is checked like one --------------------------------
def _import_one(tmp_path, name, data):
    api = CoreApi()
    sid = api.open(None, None)["session"]
    return api.import_paths(sid, [write_file(tmp_path / name, data)])


def test_damaged_dbeleg_is_refused_with_a_repair_offer(tmp_path):
    res = _import_one(tmp_path, "a.dbeleg", _damaged()["polyglot"][0])
    assert res["ok"] is False and "zugleich PDF und ZIP" in res["error"] and res["repair"]


def test_healthy_dbeleg_still_imports_without_a_notice(tmp_path):
    res = _import_one(tmp_path, "a.dbeleg", blank_pages())
    assert res["ok"] is True and "notice" not in res and "warning" not in res


# --- 8: HTTP headers in front of a PDF are not a mail ----------------------------
@pytest.mark.parametrize("ext", [".pdf", ""])
def test_pdf_behind_http_headers_is_a_damaged_pdf(ext):
    data = b"Content-Type: application/pdf\r\nDate: Sun, 13 Dec 2026 10:00:00 GMT\r\n\r\n" + blank_pages()
    found = sniff.sniff_bytes(data, ext)
    assert found.kind == sniff.PDF and found.defects == (sniff.PREFIX,)


def test_a_real_mail_named_pdf_is_still_a_mail():
    name, blob = _eml_of("beleg.pdf", blank_pages())
    assert sniff.sniff_bytes(blob, ".pdf").kind == sniff.MAIL


def test_an_entry_whose_pages_cannot_be_copied_is_refused(monkeypatch):
    """Audit round 91: unnoticed without this; such an entry would keep the whole document from being saved."""
    data = _no_startxref()
    assert tools.prepare_import(data).data
    monkeypatch.setattr(tools, "append_document", lambda *_args, **_more: 1 / 0)
    with pytest.raises(ValueError, match="beschädigte oder ungültige Datei"):
        tools.prepare_import(data)


def test_a_page_list_that_only_names_itself_has_no_page():
    """Audit round 91: pdfium counts a page there that never loads."""
    data = (b"%PDF-1.4\n1 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n"
            b"2 0 obj\n<</Type/Pages/Count 1/Kids[2 0 R]>>\nendobj\n"
            b"xref\n0 3\n0000000000 65535 f \n0000000009 00000 n \n0000000054 00000 n \n"
            b"trailer\n<</Size 3/Root 1 0 R>>\nstartxref\n107\n%%EOF\n")
    assert tools._pdfium_pages(data) == 0
    with pytest.raises(ValueError, match="keine lesbaren Seiten"):
        tools.prepare_import(data)


def test_saving_names_the_entry_that_cannot_be_written(monkeypatch):
    """Audit round 100: unnoticed without this."""
    from formats import pdf_storage
    storage = pdf_storage.PDFStorage(create_valid_pdf())
    storage.root.children[0].name = "Stromrechnung"
    monkeypatch.setattr(pdf_storage, "append_document", lambda *_args, **_more: 1 / 0)
    with pytest.raises(ValueError, match="Stromrechnung: beschädigte oder ungültige Datei"):
        storage.to_bytes()
