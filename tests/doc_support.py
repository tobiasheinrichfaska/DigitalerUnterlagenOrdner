# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Documents and sessions for the tests: small trees, a CoreApi that already shows one, files with a given structure."""
import json

import pikepdf

from core.api import CoreApi
from core.bridge import save_belegtool
from core.model import Document, Node
from core.session import DocumentSession
from tests.helpers import create_valid_pdf


def api_with_children(children, root_id="r"):
    api = CoreApi()
    sid = api.open()["session"]
    doc = Document(Node(name="root", id=root_id, is_folder=True, children=tuple(children)))
    api._sessions[sid] = DocumentSession(doc, engine=api._engine)
    return api, sid


def leaf_with_id(i, pages=1):
    return Node(name=i, id=i, pdf_length=pages, original_data=create_valid_pdf(pages=pages))


def api_with_doc(doc):
    api = CoreApi()
    sid = api.open()["session"]
    api._sessions[sid] = DocumentSession(doc, engine=api._engine)
    return api, sid


class TokenEngine:
    """Pages are '|'-separated tokens."""

    def page_count(self, b):
        return (b.count(b"|") + 1) if b else 0

    def split(self, b):
        return list(b.split(b"|"))

    def split_chunks(self, b, size):
        pages = b.split(b"|") if b else []
        return [(b"|".join(pages[i:i + size]), len(pages[i:i + size]))
                for i in range(0, len(pages), size)]

    def merge(self, parts):
        return b"|".join(parts)

    def compress(self, b, dpi, method=None):
        return b"C" + b


TOKENS = TokenEngine()


def doc_of(*leaves):
    return Document(Node(name="root", id="root", is_folder=True, children=tuple(leaves)))


def doc_abf():
    a = Node(name="a", id="a", original_data=b"X" * 20, current_data=b"X" * 20, pdf_length=1)
    b = Node(name="b", id="b", original_data=b"Y" * 20, current_data=b"Y" * 20, pdf_length=1)
    f = Node(name="f", id="f", is_folder=True)
    return Document(Node(name="root", id="root", is_folder=True, children=(a, b, f)))


def api_with_named_entry():
    api = CoreApi()
    leaf = Node(name="Rechnung 7", original_data=create_valid_pdf(), pdf_length=1)
    empty = Node(name="Leer; B", pdf_length=0)
    return api, api._new_locked(Document(Node(name="Mappe", is_folder=True, children=(leaf, empty)))), leaf


def doc_of_two_sheets():
    return Document(Node(name="root", is_folder=True, children=(
        Node(name="a", pdf_length=1, original_data=create_valid_pdf(pages=1)),
        Node(name="b", pdf_length=1, original_data=create_valid_pdf(pages=1)),
    )))


# --- R5-F3 + open() ----------------------------------------------------------
def file_with_structure(tmp_path, mutate):
    p = tmp_path / "a.belegtool"
    save_belegtool(doc_of_two_sheets(), p)
    with pikepdf.open(p, allow_overwriting_input=True) as pdf:
        s = json.loads(str(pdf.docinfo["/JSONStructure"]))
        s = mutate(s) or s
        pdf.docinfo["/JSONStructure"] = json.dumps(s) if not isinstance(s, str) else s
        out = tmp_path / "bad.belegtool"
        pdf.save(out)
    return out


def structured_file(tmp_path, name):
    doc = Document(Node(name="root", id="r", is_folder=True, children=(leaf_with_id("a"), leaf_with_id("b", 2))))
    p = tmp_path / name
    save_belegtool(doc, p)
    return p


def api_with_data(data: bytes):
    from core.model import Document, Node
    api = CoreApi()
    sid = api.open()["session"]
    leaf = Node(name="t", pdf_length=1, original_data=data)
    with api._lock:
        api._sessions[sid]._doc = Document(
            Document.empty("x").root.__class__(name="root", is_folder=True, children=(leaf,),
                                               id=api._sessions[sid].document.root.id))
    return api, sid, leaf.id


def api_with_sheets(tmp_path, pages):
    """Sheets with the given page counts, then an empty folder."""
    api = CoreApi()
    sid = api.open()["session"]
    paths = []
    for i, n in enumerate(pages):
        path = tmp_path / f"beleg{i}.pdf"
        path.write_bytes(create_valid_pdf(pages=n))
        paths.append(str(path))
    tree = api.import_paths(sid, paths)["tree"]
    assert api.dispatch(sid, {"type": "AddFolder", "parent_id": tree["id"], "name": "Leer"})["ok"]
    return api, sid
