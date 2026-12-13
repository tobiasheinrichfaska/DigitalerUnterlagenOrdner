# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""TEST-ONLY: describe a file the app wrote, read back without the app's loader
(pikepdf + PyMuPDF; only the variant attachment format is unpacked by its owner)."""

import hashlib
import io
import json

import fitz
import pikepdf


def _tree(node: dict) -> dict:
    keys = ("uid", "name", "is_folder", "pdf_length", "status", "is_compressed", "compression_method")
    return {**{k: node.get(k) for k in keys}, "children": [_tree(c) for c in node.get("children", [])]}


def _variants(data: bytes) -> dict:
    """node id → dpi → method → size of the embedded compression variants."""
    from services.variant_blobs import unpack
    out = {}
    with pikepdf.open(io.BytesIO(data)) as pdf:
        for name, spec in pdf.attachments.items():
            if not name.startswith("variant_"):
                continue
            blob = unpack(spec.get_file().read_bytes())
            out[name[len("variant_"):]] = {
                str(dpi): {method: len(body) for method, body in methods.items()}
                for dpi, methods in blob.items()}
    return out


def inspect_file(path: str) -> dict:
    with open(path, "rb") as f:
        data = f.read()
    with pikepdf.open(path) as pdf:
        structure = pdf.docinfo.get("/JSONStructure")
        tree = _tree(json.loads(str(structure))) if structure is not None else None
    pages = []
    with fitz.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            pages.append({
                "text": page.get_text(),
                "annotations": [{"type": a.type[1], "contents": a.info.get("content", "")}
                                for a in page.annots()],
                "fields": {w.field_name: w.field_value for w in page.widgets()},
            })
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "tree": tree,
            "pages": pages, "variants": _variants(data)}
