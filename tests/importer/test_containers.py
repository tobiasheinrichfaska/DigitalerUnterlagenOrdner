# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Archives and mails: every member arrives with its name and structure, or is named with the reason."""
import base64
import io
import tarfile
import zipfile
from email.message import EmailMessage

import pytest
from PIL import Image

from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from formats import pdf_storage
from helpers import create_valid_pdf
from pdf_support import import_one, leaf_texts, write_eml


# --- import audit 2 (2026-12-13)
# a spacer column with more padding than width: xhtml2pdf raises a LayoutError on it
_UNRENDERABLE = ("<table width='600' cellpadding='10'><tr><td width='15'>&nbsp;</td>"
                 "<td>{}</td></tr></table>")


# --- 2: failed HTML conversion ---------------------------------------------------
def test_failed_mail_html_keeps_text_and_warns(tmp_path):
    html = ("<html><head><style>p{color:red}</style></head><body>"
            + _UNRENDERABLE.format("Rechnung 4711 über 1.234,56 EUR") + "</body></html>")
    resp, doc = import_one(write_eml(tmp_path, html.encode("utf-8"), "utf-8"))
    assert resp["ok"]
    text = leaf_texts(doc)
    assert "Rechnung 4711 über 1.234,56 EUR" in text
    assert "color:red" not in text
    assert "HTML konnte nicht dargestellt werden" in resp.get("warning", "")


def test_failed_html_file_keeps_text_and_warns(tmp_path):
    path = tmp_path / "Rechnung.html"
    path.write_bytes(_UNRENDERABLE.format("Rechnung 4711").encode("utf-8"))
    resp, doc = import_one(path)
    assert resp["ok"]
    assert "Rechnung 4711" in leaf_texts(doc)
    assert "Rechnung.html: HTML konnte nicht dargestellt werden (" in resp.get("warning", "")


def test_failed_html_without_text_is_refused_not_replaced(tmp_path):
    path = tmp_path / "leer.html"
    path.write_bytes(_UNRENDERABLE.format("").replace("&nbsp;", "").encode("utf-8"))
    resp, _ = import_one(path)
    assert not resp["ok"]
    assert "HTML konnte nicht dargestellt werden" in resp["error"]


def test_failed_html_attachment_without_text_warns(tmp_path):
    html = _UNRENDERABLE.format("").replace("&nbsp;", "").encode("utf-8")
    resp, doc = import_one(write_eml(tmp_path, b"", "utf-8", ("leer.html", html)))
    assert resp["ok"]
    assert any(n.name.startswith("leer.html – nicht importierbar") for n in doc.root.iter())
    assert "leer.html" in resp.get("warning", "")


# --- 3: .belegtool inside a container ----------------------------------------------
def _belegtool(tmp_path) -> bytes:
    doc = Document(Node(name="root", is_folder=True, children=(
        Node(name="Bank", is_folder=True, children=(
            Node(name="Auszug", original_data=create_valid_pdf(pages=1), pdf_length=1,
                 status="erfasst", tags=("x",)),)),
        Node(name="Spende", original_data=create_valid_pdf(pages=2), pdf_length=2))))
    path = tmp_path / "src.belegtool"
    save_belegtool(doc, path)
    return path.read_bytes()


def _zip(tmp_path, *members):
    path = tmp_path / "paket.zip"
    with zipfile.ZipFile(path, "w") as z:
        for name, data in members:
            z.writestr(name, data)
    return path


def _assert_structured(doc):
    by_name = {n.name: n for n in doc.root.iter()}
    assert {"Bank", "Auszug", "Spende"} <= set(by_name)
    assert by_name["Bank"].is_folder
    assert [c.name for c in by_name["Bank"].children] == ["Auszug"]
    assert by_name["Auszug"].status == "erfasst"
    assert by_name["Auszug"].tags == ("x",)
    assert by_name["Spende"].pdf_length == 2


def test_belegtool_in_zip_keeps_structure(tmp_path):
    resp, doc = import_one(_zip(tmp_path, ("Mappe.belegtool", _belegtool(tmp_path))))
    assert resp["ok"]
    _assert_structured(doc)


def test_belegtool_as_mail_attachment_keeps_structure(tmp_path):
    path = write_eml(tmp_path, b"", "utf-8", ("Mappe.belegtool", _belegtool(tmp_path)))
    resp, doc = import_one(path)
    assert resp["ok"]
    _assert_structured(doc)


def test_belegtool_in_nested_zip_keeps_structure(tmp_path):
    inner = _zip(tmp_path, ("Mappe.belegtool", _belegtool(tmp_path))).read_bytes()
    resp, doc = import_one(_zip(tmp_path, ("innen.zip", inner)))
    assert resp["ok"]
    _assert_structured(doc)


@pytest.mark.parametrize("limit", ["_ARCHIVE_MAX_MEMBERS", "_ARCHIVE_MAX_UNCOMPRESSED_BYTES",
                                   "_MAX_TOTAL_FOLDER_DEPTH"])
def test_belegtool_over_a_container_limit_stays_one_leaf_with_a_warning(tmp_path, monkeypatch, limit):
    import belegtool_archives.archives as impl
    data = _belegtool(tmp_path)
    path = _zip(tmp_path, ("Mappe.belegtool", data))
    value = {"_ARCHIVE_MAX_MEMBERS": 2, "_ARCHIVE_MAX_UNCOMPRESSED_BYTES": len(data) + 10,
             "_MAX_TOTAL_FOLDER_DEPTH": 1}[limit]
    monkeypatch.setattr(impl, limit, value)
    resp, doc = import_one(path)
    assert resp["ok"]
    assert [n.name for n in doc.root.iter() if not n.is_folder] == ["Mappe.belegtool"]
    assert "Mappe.belegtool: Struktur nicht übernommen" in resp.get("warning", "")


@pytest.mark.parametrize("name", ["Belege MÜLLER 2024.ZIP", "Belege MÜLLER 2024.TAR", "Mail Frau Müller.EML"])
def test_a_container_keeps_the_spelling_of_its_file_name(tmp_path, name):
    """Audit round 31: the folder got the lower-case copy meant for comparing the extension."""
    import tarfile
    pdf = create_valid_pdf()
    path = tmp_path / name
    if name.endswith("ZIP"):
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("a.pdf", pdf)
    elif name.endswith("TAR"):
        with tarfile.open(path, "w") as t:
            info = tarfile.TarInfo("a.pdf")
            info.size = len(pdf)
            t.addfile(info, io.BytesIO(pdf))
    else:
        msg = EmailMessage()
        msg["Subject"] = "x"
        msg.set_content("Hallo")
        path.write_bytes(msg.as_bytes())
    _resp, doc = import_one(path)
    assert [c.name for c in doc.root.children] == [name]


def test_the_import_dialog_offers_tar_gz():
    import host
    from webview.util import parse_file_type
    label = host._import_file_types()[0]
    assert "*.tar.gz" in parse_file_type(label)[1].split(";")


# --- audit round 42
def _sample_file(path):
    path.write_bytes(create_valid_pdf())
    return str(path)


def _document(tmp_path, name="Mappe.belegtool"):
    """A saved document: folder "Bank" with one sheet, one sheet beside it."""
    api = CoreApi()
    sid = api.open()["session"]
    tree = api.import_paths(sid, [_sample_file(tmp_path / "eins.pdf"), _sample_file(tmp_path / "zwei.pdf")])["tree"]
    api.dispatch(sid, {"type": "GroupIntoFolder", "node_ids": [tree["children"][0]["id"]],
                       "parent_id": tree["id"], "name": "Bank"})
    path = str(tmp_path / name)
    assert api.save(sid, path)["ok"]
    return api, sid, path


def _names(node):
    return [(c["name"], _names(c)) if c["is_folder"] else c["name"] for c in node["children"]]


def test_two_versions_of_a_document_in_one_archive_are_both_imported(tmp_path):
    _api, _sid, path = _document(tmp_path)
    archive = str(tmp_path / "post.zip")
    with zipfile.ZipFile(archive, "w") as z:
        z.write(path, "Jan.belegtool")
        z.write(path, "Feb.belegtool")
        z.write(str(tmp_path / "eins.pdf"), "Rechnung.pdf")
    api = CoreApi()
    resp = api.import_paths(api.open()["session"], [archive])
    assert resp["ok"], resp
    assert not resp.get("warning")
    members = dict(n for n in _names(resp["tree"]["children"][0]) if isinstance(n, tuple))
    assert len(members) == 2 and all(any(isinstance(c, tuple) and c[0] == "Bank" for c in kids)
                                     for kids in members.values())
    ids = []

    def walk(node):
        ids.append(node["id"])
        for child in node["children"]:
            walk(child)
    walk(resp["tree"])
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("name, mode", [("a.tar", "w"), ("a.tgz", "w:gz")])
def test_opening_a_tar_points_to_the_import(tmp_path, name, mode):
    path = tmp_path / name
    data = create_valid_pdf()
    with tarfile.open(path, mode) as t:
        info = tarfile.TarInfo("eins.pdf")
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    resp = CoreApi().open(None, str(path))
    assert resp["ok"] is False and "Importieren" in resp["error"]


# --- security audit R20
# S-5 ------------------------------------------------------------------------
def _zip_bomb():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.pdf", b"%PDF-1.4\n" + b"\0" * (3 * 1024 * 1024))
    return b.getvalue()


def _lower_ratio_threshold(monkeypatch):
    # the guard lives in the package; the host must not carry a copy of it
    from belegtool_archives import archives as pkg
    monkeypatch.setattr(pkg, "ZIP_SUSPECT_MEMBER_BYTES", 1024 * 1024)


def _all_nodes(nodes):
    for n in nodes:
        yield n["name"], n
        yield from _all_nodes(n.get("children") or [])


def test_s5_host_carries_no_own_ratio_guard():
    from universal_importer import archives
    for name in ("_zip_ratio_guard", "ZIP_SUSPECT_MEMBER_BYTES", "ZIP_SUSPECT_RATIO"):
        assert not hasattr(archives, name), name


def test_s5_absurd_ratio_member_degraded_sibling_kept(monkeypatch):
    from universal_importer import archives
    _lower_ratio_threshold(monkeypatch)
    b = io.BytesIO(_zip_bomb())
    with zipfile.ZipFile(b, "a", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("ok.pdf", create_valid_pdf())
    nodes = dict(_all_nodes(archives.extract_zip_to_structure(b.getvalue())))
    bad = [(k, v) for k, v in nodes.items() if k.startswith("big.pdf")]
    assert len(bad) == 1 and "Kompressionsrate" in bad[0][0] and "content" not in bad[0][1]
    assert "content" in nodes["ok.pdf"]


def test_s5_nested_zip_covered(monkeypatch):
    from universal_importer import archives
    _lower_ratio_threshold(monkeypatch)
    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("in.zip", _zip_bomb())
    nodes = dict(_all_nodes(archives.extract_zip_to_structure(outer.getvalue())))
    assert "big.pdf" not in nodes
    assert any(k.startswith("big.pdf") and "Kompressionsrate" in k for k in nodes)


def test_s5_real_thresholds_come_from_the_pinned_package():
    """Unpatched: a member just above the shipped 100 MiB / ratio 200 limits is never inflated into a node."""
    from universal_importer import archives
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as zf:
        with zf.open("big.pdf", "w") as f:
            f.write(b"%PDF-1.4\n")
            for _ in range(101):
                f.write(bytes(1024 * 1024))
    nodes = dict(_all_nodes(archives.extract_zip_to_structure(b.getvalue())))
    assert [k for k in nodes] and all("content" not in v for v in nodes.values())
    assert any("Kompressionsrate" in k for k in nodes)


def test_s5_unsupported_zip_version_is_a_clean_error():
    """R5-5: a "version needed to extract" above 6.3 must not leak zipfile's raw NotImplementedError."""
    from universal_importer import archives
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as zf:
        zf.writestr("a.pdf", b"%PDF-1.4 x")
    raw = bytearray(b.getvalue())
    raw[raw.index(b"PK\x01\x02") + 6] = 255
    with pytest.raises(NotImplementedError):                                  # precondition: zipfile really raises it
        zipfile.ZipFile(io.BytesIO(bytes(raw)))
    with pytest.raises(ValueError, match="Ungültiges ZIP-Archiv"):
        archives.extract_zip_to_structure(bytes(raw))


# --- audit u3 (IM)
def test_im5_archive_leaf_names_sanitized():
    from universal_importer.archives import extract_email_to_structure
    from tests.helpers import create_valid_pdf
    from email.message import EmailMessage
    m = EmailMessage()
    m["Subject"] = "S" * 5000
    m.set_content("hi")
    m.add_attachment(create_valid_pdf(pages=1), maintype="application", subtype="pdf", filename="../../x\u202e.pdf")
    st = extract_email_to_structure(m.as_bytes())
    def names(ns):
        for n in ns:
            yield n["name"]
            yield from names(n.get("children", []))
    for n in names(st):
        assert "/" not in n and "\u202e" not in n and len(n) <= 200


# --- dependency updates 2026-12
fitz = pytest.importorskip("fitz")


def _page_text(data: bytes) -> str:
    with fitz.open(stream=data, filetype="pdf") as d:
        return "\n".join(p.get_text() for p in d)


# --- HTML / mail import with inline images ----------------------------------------------------
def _png(w: int, h: int, color) -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "PNG")
    return b.getvalue()


def _data_uri(raw: bytes, mime: str = "image/png") -> str:
    return f"data:{mime};base64," + base64.b64encode(raw).decode()


def _image_sizes(data: bytes) -> list:
    with fitz.open(stream=data, filetype="pdf") as d:
        return sorted((i[2], i[3]) for p in d for i in p.get_images())


def test_mail_with_cid_and_data_images_keeps_body_and_attachment(tmp_path):
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = "Test", "a@example.org", "b@example.org"
    msg.set_content("Textfassung")
    msg.add_alternative(
        f'<html><body><p>HTML-Fassung</p><img src="{_data_uri(_png(17, 3, (0, 120, 0)))}">'
        '<img src="cid:bild1@example"></body></html>', subtype="html")
    msg.get_payload()[1].add_related(_png(9, 9, (90, 0, 90)), "image", "png", cid="<bild1@example>",
                                     filename="inline.png")
    path = tmp_path / "mail.eml"
    path.write_bytes(bytes(msg))
    api = CoreApi()
    sid = api.open()["session"]
    r = api.import_paths(sid, [str(path)])
    assert r["ok"], r
    names = []

    def walk(n):
        names.append(n["name"])
        for c in n.get("children", []):
            walk(c)
    walk(r["tree"])
    assert any("inline" in n for n in names), names
    assert not any("nicht" in n for n in names), names
    out = tmp_path / "out.pdf"
    assert api.export(sid, str(out), options={"toc": False, "bookmarks": False, "index": False})["ok"]
    data = out.read_bytes()
    assert "HTML-Fassung" in _page_text(data)
    assert (17, 3) in _image_sizes(data)  # data: image rendered into the body
    assert any(9 in s for s in _image_sizes(data)) or len(_image_sizes(data)) >= 2  # inline part imported


# --- audit round 67
def test_a_document_larger_than_the_limit_of_shared_data_opens_completely(tmp_path, monkeypatch):
    """The limit is there against small files that unfold; everything a save writes must open again."""
    files = []
    for i in range(6):
        path = tmp_path / f"foto{i}.png"
        Image.effect_noise((120, 120), 80 + i).save(path)
        files.append(str(path))
    api = CoreApi()
    sid = api.open(None, None)["session"]
    api.import_paths(sid, files)
    saved = str(tmp_path / "gross.belegtool")
    assert api.save(sid, saved)["ok"]
    monkeypatch.setattr(pdf_storage, "_SLICE_BYTES_FLOOR", 20_000)
    monkeypatch.setattr(pdf_storage, "_SLICE_BYTES_CEILING", 40_000)
    again = CoreApi()
    answer = again.open(None, saved)
    assert not answer.get("warning")
    assert sum(not n.is_folder for n in again._sessions[answer["session"]].document.root.iter()) == 6
