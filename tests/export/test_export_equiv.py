# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""PF-4 equivalence oracle: the export (TOC/index/links/bookmarks/split) must keep its
structure — per-page text, link destinations and outline tree — when `_assemble` is
optimised. ORACLE below was recorded with the pre-optimisation code (sha256 of the
extracted structure); a change in produced PDF semantics changes the digest."""
import hashlib
import json
import random
import time

import fitz
import pikepdf
import pytest

from formats.pdf_node import PDFNode
from formats.toc_export import export_pdf, export_pdf_split_with_toc


def _pdf(n, tag):
    d = fitz.open()
    for i in range(n):
        d.new_page(width=300, height=300).insert_text((40, 60), f"{tag} p{i}")
    b = d.tobytes()
    d.close()
    return b


def _tree(seed, n_leaves):
    rnd = random.Random(seed)
    root_children, folders = [], []
    for i in range(n_leaves):
        leaf = PDFNode(name=f"Doc{i}", pdf_data=_pdf(rnd.randint(1, 3), f"L{i}"))
        leaf.pdf_length = len(pikepdf.open(__import__("io").BytesIO(leaf.current_pdf_data)).pages)
        if rnd.random() < 0.5:
            leaf.tags = [rnd.choice(["alpha", "beta", "gamma"])]
        if folders and rnd.random() < 0.6:
            rnd.choice(folders).add_child(leaf)
        else:
            if rnd.random() < 0.3:
                f = PDFNode(name=f"Ordner{i}", is_folder=True)
                if rnd.random() < 0.5:
                    f.tags = ["beta"]
                f.add_child(leaf)
                folders.append(f)
                root_children.append(f)
            else:
                root_children.append(leaf)
    return root_children


def _structure(path):
    out = {"pages": [], "links": [], "outline": None}
    with pikepdf.open(path) as pdf:
        pages = list(pdf.pages)
        idx = {p.objgen: i for i, p in enumerate(pages)}
        import pypdf
        r = pypdf.PdfReader(path)
        for i, p in enumerate(pages):
            # words only: where pypdf puts the line breaks changed with 7.x, the written file did not
            out["pages"].append(" ".join(r.pages[i].extract_text().split()))
            for a in p.get("/Annots", []):
                d = a.get("/Dest")
                if d is not None:
                    out["links"].append((i, [round(float(x), 2) for x in a.Rect], idx[d[0].objgen], str(d[1])))

        def walk(items):
            res = []
            for it in items:
                d = it.destination
                res.append((it.title, idx[d[0].objgen] if d is not None else None, walk(it.children)))
            return res
        with pdf.open_outline() as ol:
            out["outline"] = walk(ol.root)
    return out


def _digest(s):
    return hashlib.sha256(json.dumps(s, sort_keys=True).encode()).hexdigest()


VARIANTS = [
    ("full", {}),
    ("notoc", {"toc": False}),
    ("nolinks", {"toc_links": False, "index_links": False}),
    ("nobm", {"bookmarks": False}),
    ("noindex", {"index": False}),
]
ORACLE = {
    "1-full": "ac85d87db9b83eab2dcedb308fd89624229d55665d4d072ae19b813ab8bb69ac",
    "1-notoc": "cb6182e6cc29afdadd3660f69a08cf5ad970455899ccdadf16ef0024b325c69e",
    "1-nolinks": "95f0f24eb8f5520d2b9969f8eaf033523e47130f053963c63a49b4a40e288d1d",
    "1-nobm": "1135037a3b3ae3cc56e65aba7e6392f4e094f32ea8c7044ec7d85ce673293ef9",
    "1-noindex": "de3919a2bee4ac53e77a43b81a4be0c3925dffee5a2e39317c421235d11f07dd",
    "1-split": "dd431897ffad76ba8e7c95320b5e40ced7ee76d5e92943545ee528057a262e8d",
    "2-full": "382075f51b1ffcc804fdf6a83d7b905782dc471afa0b07af5b7aaa9410a60e0e",
    "2-notoc": "40ddf2d848b2e4073fbbcc999028faf5c415e759a469d779906b56bcdbbe2319",
    "2-nolinks": "c3d60fc408e967eda716c52fafb28b5bd7879e7f9f5eca2aa5497c66d7d133cb",
    "2-nobm": "c5a7687df93a2d866088c20cee085970d08ca8e5b6f8d8c310525523875dec13",
    "2-noindex": "7ec27e26c9c84d45f259e2acce543e07b214dee133617d7cfff9f1b3d71ab607",
    "2-split": "1d4d202fb9fa65206d2412f03e6645ab5b870198da4fd535ed112c0b0eacce2b"
}


def _compute(tmp_path):
    res = {}
    for seed, n in ((1, 12), (2, 40)):
        for name, opt in VARIANTS:
            p = str(tmp_path / f"o_{seed}_{name}.pdf")
            export_pdf(_tree(seed, n), p, opt)
            res[f"{seed}-{name}"] = _digest(_structure(p))
        base = str(tmp_path / f"s_{seed}.pdf")
        paths = export_pdf_split_with_toc(_tree(seed, n), base, 10)
        res[f"{seed}-split"] = _digest([_structure(q) for q in (paths if isinstance(paths, list) else [])] or paths)
    return res


def test_export_structure_equals_oracle(tmp_path):
    assert _compute(tmp_path) == ORACLE


def test_export_scales_linearly(tmp_path):
    # Ratio-based and noise-robust: the minimum of 3 repetitions per size (interleaved, so a
    # load burst hits both sizes) filters CPU-load spikes; a ~linear algorithm gives
    # time(2n)/time(n) ~ 2, a quadratic one ~ 4.
    pdf = _pdf(1, "x")

    def run(n):
        nodes = [PDFNode(name=f"d{i}", pdf_data=pdf) for i in range(n)]
        for x in nodes:
            x.pdf_length = 1
        t = time.process_time()  # CPU time: other processes on the machine do not count
        export_pdf(nodes, str(tmp_path / f"b{n}.pdf"))
        return time.process_time() - t

    run(100)
    n = 1000
    a, b = [], []
    for _ in range(3):
        a.append(run(n))
        b.append(run(2 * n))
    t1, t2 = min(a), min(b)
    assert t2 / t1 < 3.2, f"super-linear export: t({n})={t1:.3f}s t({2 * n})={t2:.3f}s"
