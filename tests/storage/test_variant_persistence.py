# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Compression variants persist in the .belegtool (embedded per-node attachments)
and are rehydrated into the engine on reopen — no recompute."""

from types import SimpleNamespace
import io
import os
import zipfile
import zlib
import fitz
import pytest

from core.api import CoreApi
from core.engine import RealEngine
from services import variant_blobs, variant_store
import pikepdf


def _make_pdf(n=2):
    doc = fitz.open()
    for i in range(n):
        p = doc.new_page(width=595, height=842)
        p.insert_text((50, 90), f"Seite {i + 1} " * 40)
    data = doc.tobytes()
    doc.close()
    return data


def test_variant_blobs_roundtrip():
    v = {150: {"jpg": b"AAA", "png": b"BBB"}, 100: {"jpg": b"CCC"}}
    assert variant_blobs.unpack(variant_blobs.pack(v)) == v
    assert variant_blobs.unpack(b"not a zip") == {}  # robust to garbage


def test_engine_seed_serves_without_recompute():
    eng = RealEngine()
    src = _make_pdf()
    eng.seed_variants(src, {150: {"jpg": b"X", "png": b"YY"}})
    assert eng.compress_methods(src, 150) == {"jpg": 1, "png": 2}  # from persisted layer
    assert eng.variants_for(src) == {150: {"jpg": b"X", "png": b"YY"}}


def test_a_version_larger_than_the_saved_original_is_not_offered(tmp_path):
    """Audit round 65: saving packs the original itself, so a variant found before can be the larger one."""
    api = CoreApi()
    pdf = tmp_path / "Rechnung.pdf"
    pdf.write_bytes(_make_pdf())
    sid = api.open(None, None)["session"]
    api.import_paths(sid, [str(pdf)])
    leaf = next(n for n in api._sessions[sid].document.root.iter() if not n.is_folder)
    larger = {150: {"pikepdf": leaf.original_data + b" " * 50_000}}
    api._engine._mcache[(api._engine._digest(leaf.original_data), 150)] = larger[150]
    saved = str(tmp_path / "a.belegtool")
    assert api.save(sid, saved)["ok"]

    again = CoreApi()
    sid = again.open(None, saved)["session"]
    leaf = next(n for n in again._sessions[sid].document.root.iter() if not n.is_folder)
    answer = again.compress_options(sid, leaf.id, 150)
    assert all(o["size"] < answer["original_size"] for o in answer["options"])


def _first_leaf(tree):
    if not tree.get("is_folder"):
        return tree
    for c in tree.get("children", []):
        r = _first_leaf(c)
        if r:
            return r
    return None


def test_save_reload_persists_variants(tmp_path):
    pdf_path = tmp_path / "src.pdf"
    pdf_path.write_bytes(_make_pdf(2))
    bel = str(tmp_path / "doc.belegtool")

    # build a document with one imported node, seed it with (fake) variants, save
    api = CoreApi()
    sid = api.open()["session"]
    resp = api.import_paths(sid, [str(pdf_path)])
    node = _first_leaf(resp["tree"])
    assert node is not None
    src = api._sessions[sid].document.find(node["id"]).original_data
    api._engine.seed_variants(src, {150: {"jpg": b"VARIANT-JPG", "pikepdf": b"VARIANT-PK"}})
    assert api.save(sid, bel)["ok"]

    # reopen in a FRESH engine → variants must be back, keyed to the reloaded source
    api2 = CoreApi()
    sid2 = api2.open(path=bel)["session"]
    reloaded = api2._sessions[sid2].document
    leaf = next(n for n in reloaded.root.iter() if not n.is_folder and n.original_data)
    got = api2._engine.variants_for(leaf.original_data)
    assert got == {150: {"jpg": b"VARIANT-JPG", "pikepdf": b"VARIANT-PK"}}


def test_no_variants_means_no_attachment(tmp_path):
    import pikepdf
    pdf_path = tmp_path / "src.pdf"
    pdf_path.write_bytes(_make_pdf(2))
    bel = str(tmp_path / "doc.belegtool")
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [str(pdf_path)])  # no compression browsed → no variants
    api.save(sid, bel)
    with pikepdf.open(bel) as pdf:
        assert not any(str(n).startswith("variant_") for n in pdf.attachments)


def test_engine_variants_auto_invalidate_on_content_change():
    eng = RealEngine()
    src = _make_pdf(2)
    eng.seed_variants(src, {150: {"jpg": b"X"}})
    assert eng.variants_for(src)                 # present for the seeded source
    assert eng.variants_for(_make_pdf(3)) == {}  # different bytes (an edit) → no stale hit


def test_document_path_is_remembered(tmp_path):
    bel = str(tmp_path / "doc.belegtool")
    api = CoreApi()
    sid = api.open()["session"]
    assert api.document_path(sid) is None       # a fresh doc has no path → Save prompts
    api.save(sid, bel)
    assert api.document_path(sid) == bel         # after a save, Speichern saves in place
    api2 = CoreApi()
    sid2 = api2.open(path=bel)["session"]
    assert api2.document_path(sid2) == bel        # opening binds the path too


def _seed_one_variant(api, sid):
    """Seed a (fake) compression alternative on the first leaf; return its source."""
    src = next(n for n in api._sessions[sid].document.root.iter()
               if not n.is_folder and n.original_data).original_data
    api._engine.seed_variants(src, {150: {"jpg": b"VARIANT-JPG"}})
    return src


def test_save_info_detects_alternatives(tmp_path):
    pdf_path = tmp_path / "src.pdf"
    pdf_path.write_bytes(_make_pdf(2))
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [str(pdf_path)])
    # nothing computed yet → no alternatives to store, no dialog
    assert api.save_info(sid) == {"ok": True, "has_alternatives": False, "count": 0}
    # a computed variant appears → the save dialog should be offered
    _seed_one_variant(api, sid)
    info = api.save_info(sid)
    assert info["ok"] and info["has_alternatives"] is True and info["count"] == 1


def test_applied_compression_offers_no_alternatives(tmp_path):
    """Once a node's compression is applied ("Lesbarkeit geprüft" → Compress), its
    other alternatives are dead (source dropped on save, re-compress blocked) → the
    save dialog must NOT be offered and nothing is embedded for it. Regression: a
    fully-committed document used to still prompt because the source is retained
    in memory until save and the variant memo was keyed off it."""
    import pikepdf
    pdf_path = tmp_path / "src.pdf"
    variant_pdf = _make_pdf(2)  # a real PDF with the source's page count (R7-M1 guard)
    with fitz.open(stream=variant_pdf) as larger:
        larger.embfile_add("x", bytes(range(256)) * 40)
        pdf_path.write_bytes(larger.tobytes())
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [str(pdf_path)])
    leaf = next(n for n in api._sessions[sid].document.root.iter()
                if not n.is_folder and n.original_data)
    api._engine.seed_variants(leaf.original_data, {150: {"jpg": variant_pdf}})

    # uncommitted node with a computed alternative → the dialog IS offered
    assert api.save_info(sid)["has_alternatives"] is True

    # apply the compression (uses the seeded variant deterministically) → is_compressed
    assert api.dispatch(sid, {"type": "Compress", "node_id": leaf.id,
                              "dpi": 150, "method": "jpg"})["ok"]

    # now compressed → no live alternatives to offer or embed
    assert api.save_info(sid) == {"ok": True, "has_alternatives": False, "count": 0}
    bel = str(tmp_path / "out.belegtool")
    assert api.save(sid, bel, store_alternatives=True)["ok"]
    with pikepdf.open(bel) as pdf:
        assert not any(str(n).startswith("variant_") for n in pdf.attachments)


def test_save_without_alternatives_skips_embed(tmp_path):
    import pikepdf
    pdf_path = tmp_path / "src.pdf"
    pdf_path.write_bytes(_make_pdf(2))
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [str(pdf_path)])
    _seed_one_variant(api, sid)

    # 'Original speichern' → no variant_ attachments despite a pending variant
    plain = str(tmp_path / "plain.belegtool")
    assert api.save(sid, plain, store_alternatives=False)["ok"]
    with pikepdf.open(plain) as pdf:
        assert not any(str(n).startswith("variant_") for n in pdf.attachments)

    # 'Wie geplant speichern' (default) → the alternative IS embedded
    full = str(tmp_path / "full.belegtool")
    assert api.save(sid, full, store_alternatives=True)["ok"]
    with pikepdf.open(full) as pdf:
        assert any(str(n).startswith("variant_") for n in pdf.attachments)


def test_unpack_rejects_deflate_bomb_without_allocating_it():
    # A hostile blob declares small but inflates on read. With the actual-read cap
    # the bomb is detected after at most cap+1 bytes — the whole blob is discarded.
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("150/jpg", b"\0" * (1024 * 1024))  # ~1 KB compressed, 1 MB unpacked
    assert variant_blobs.unpack(buf.getvalue(), max_total_bytes=1024) == {}


def test_unpack_running_total_cap_spans_entries():
    blob = variant_blobs.pack({150: {"jpg": b"a" * 600, "png": b"b" * 600}})
    assert variant_blobs.unpack(blob, max_total_bytes=1000) == {}    # 600+600 > 1000
    assert variant_blobs.unpack(blob, max_total_bytes=2000) != {}    # within budget


def test_unpack_rejects_too_many_entries():
    blob = variant_blobs.pack({150: {f"m{i}": b"x" for i in range(5)}})
    assert variant_blobs.unpack(blob, max_entries=4) == {}
    assert len(variant_blobs.unpack(blob, max_entries=5)[150]) == 5


def test_seed_variants_from_file_caps_attachment_count(tmp_path, monkeypatch):
    # More variant_* attachments than the cap → only the cap is processed on open.
    from services import variant_store
    pdf_a = tmp_path / "a.pdf"; pdf_a.write_bytes(_make_pdf(1))
    pdf_b = tmp_path / "b.pdf"; pdf_b.write_bytes(_make_pdf(2))
    bel = str(tmp_path / "doc.belegtool")
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [str(pdf_a)])
    api.import_paths(sid, [str(pdf_b)])
    for n in api._sessions[sid].document.root.iter():
        if not n.is_folder and n.original_data:
            api._engine.seed_variants(n.original_data, {150: {"jpg": b"V-" + n.id.encode()}})
    assert api.save(sid, bel)["ok"]

    monkeypatch.setattr(variant_store, "MAX_ATTACHMENTS", 1)
    from core.bridge import load_belegtool
    eng = RealEngine()
    document = load_belegtool(bel)
    seeded = variant_store.seed_variants_from_file(bel, document, eng)
    assert seeded == 1  # capped (2 attachments exist in the file)


def _build_doc_with_leaf(tmp_path):
    """One imported leaf, saved as a .belegtool. Returns (bel_path, leaf_id)."""
    pdf_path = tmp_path / "src.pdf"
    pdf_path.write_bytes(_make_pdf(1))
    bel = str(tmp_path / "doc.belegtool")
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [str(pdf_path)])
    leaf = next(n for n in api._sessions[sid].document.root.iter()
                if not n.is_folder and n.original_data)
    assert api.save(sid, bel)["ok"]
    return bel, leaf.id


def _attach_blob(bel, name, blob):
    import pikepdf
    with pikepdf.open(bel, allow_overwriting_input=True) as pdf:
        pdf.attachments[name] = pikepdf.AttachedFileSpec(
            pdf, blob, filename=name, mime_type="application/zip")
        variant_store._prepare_seal(pdf)
        pdf.save(bel)
    variant_store._seal_file(bel)  # as if our own save had written it


def test_seed_skips_flatedecode_bomb_attachment(tmp_path, monkeypatch):
    """A variant_* attachment whose DECODED embedded-file stream blows past the cap
    is skipped on open WITHOUT inflating it — pikepdf's read_bytes() would inflate
    the /FlateDecode stream one layer ABOVE variant_blobs.unpack's caps, so the
    bounded read in variant_store must catch it. Skipping is fail-safe, not fatal."""
    from core.bridge import load_belegtool
    from services import variant_store
    bel, leaf_id = _build_doc_with_leaf(tmp_path)
    # stored-ZIP of zeros: tiny as a /FlateDecode stream in the file, 1 MB decoded
    bomb = variant_blobs.pack({150: {"jpg": b"\0" * (1024 * 1024)}})
    _attach_blob(bel, "variant_" + leaf_id, bomb)
    document = load_belegtool(bel)

    # sanity: under the default budget the same attachment decodes + seeds fine
    assert variant_store.seed_variants_from_file(bel, document, RealEngine()) == 1

    monkeypatch.setattr(variant_store, "MAX_ATTACHMENT_BYTES", 64 * 1024)
    eng = RealEngine()
    assert variant_store.seed_variants_from_file(bel, document, eng) == 0  # skipped
    leaf = next(n for n in document.root.iter() if not n.is_folder and n.original_data)
    assert eng.variants_for(leaf.original_data) == {}  # nothing seeded → recomputes


def test_seed_total_budget_spans_attachments(tmp_path, monkeypatch):
    """The decoded-bytes budget is a RUNNING TOTAL across all variant_* attachments,
    so 500 small-but-bombed attachments can't accumulate past it."""
    from core.bridge import load_belegtool
    from services import variant_store
    pdf_a = tmp_path / "a.pdf"; pdf_a.write_bytes(_make_pdf(1))
    pdf_b = tmp_path / "b.pdf"; pdf_b.write_bytes(_make_pdf(2))
    bel = str(tmp_path / "doc.belegtool")
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [str(pdf_a)])
    api.import_paths(sid, [str(pdf_b)])
    for n in api._sessions[sid].document.root.iter():
        if not n.is_folder and n.original_data:
            api._engine.seed_variants(n.original_data, {150: {"jpg": b"V" * 600}})
    assert api.save(sid, bel)["ok"]
    document = load_belegtool(bel)

    assert variant_store.seed_variants_from_file(bel, document, RealEngine()) == 2

    monkeypatch.setattr(variant_store, "MAX_TOTAL_ATTACHMENT_BYTES", 1000)
    assert variant_store.seed_variants_from_file(bel, document, RealEngine()) == 1


def test_seed_clamps_inflight_decode_to_remaining_budget(tmp_path, monkeypatch):
    """The per-attachment decode cap is clamped to the REMAINING total budget, so a
    single in-flight decode can't transiently allocate the full per-attachment cap on
    top of the already-retained bytes (bounds the ~2x peak)."""
    from core.bridge import load_belegtool
    from services import variant_store
    pdf_a = tmp_path / "a.pdf"; pdf_a.write_bytes(_make_pdf(1))
    pdf_b = tmp_path / "b.pdf"; pdf_b.write_bytes(_make_pdf(2))
    bel = str(tmp_path / "doc.belegtool")
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [str(pdf_a)])
    api.import_paths(sid, [str(pdf_b)])
    for n in api._sessions[sid].document.root.iter():
        if not n.is_folder and n.original_data:
            api._engine.seed_variants(n.original_data, {150: {"jpg": b"V" * 600}})
    assert api.save(sid, bel)["ok"]
    document = load_belegtool(bel)

    caps = []
    real = variant_store._read_attachment_capped
    monkeypatch.setattr(variant_store, "_read_attachment_capped",
                        lambda fs, mb: caps.append(mb) or real(fs, mb))
    # per-attachment cap huge, total budget tiny → every decode cap must reflect the
    # SMALL remaining total budget, never the huge per-attachment cap (the 2x guard).
    monkeypatch.setattr(variant_store, "MAX_ATTACHMENT_BYTES", 10 ** 9)
    monkeypatch.setattr(variant_store, "MAX_TOTAL_ATTACHMENT_BYTES", 4000)
    variant_store.seed_variants_from_file(bel, document, RealEngine())
    assert caps and max(caps) <= 4000  # clamped to remaining budget, not 1e9


def test_an_attachment_over_the_limit_is_not_unpacked_any_further(monkeypatch):
    """Audit round 90: the last step (``flush``) has no limit of its own, so the bomb must be seen before it."""
    flushed = []

    class Inflater:
        def __init__(self):
            self._z = zlib.decompressobj()

        def __getattr__(self, name):
            return getattr(self._z, name)

        def flush(self):
            flushed.append(len(self._z.flush()))
            return b""
    pdf = pikepdf.new()
    stream = pdf.make_stream(zlib.compress(b"0" * 200_000, 9), Filter=pikepdf.Name.FlateDecode)
    monkeypatch.setattr(variant_store, "zlib", SimpleNamespace(decompressobj=Inflater, error=zlib.error))
    spec = SimpleNamespace(get_file=lambda: SimpleNamespace(obj=stream))
    assert variant_store._read_attachment_capped(spec, 1000) is None
    assert flushed == []


def test_versions_beyond_the_budget_of_one_file_are_left_out(tmp_path):
    bel, _ = _build_doc_with_leaf(tmp_path)
    source = _make_pdf(1)
    doc = SimpleNamespace(root=SimpleNamespace(iter=lambda: [
        SimpleNamespace(id=i, is_folder=False, is_compressed=False, original_data=source) for i in "abc"]))
    engine = SimpleNamespace(variants_for=lambda _data: {150: {"jpg": b"x" * 1000}})
    size = len(variant_blobs.pack({150: {"jpg": b"x" * 1000}}))
    assert variant_store.embed_variants(bel, doc, engine, budget_bytes=2 * size) == 2
    with pikepdf.open(bel) as pdf:
        assert sorted(k for k in pdf.attachments if k.startswith("variant_")) == ["variant_a", "variant_b"]


def test_read_attachment_capped_rejects_unexpected_encodings():
    """Reject branches of _read_attachment_capped: raw>cap, filter-array (double
    FlateDecode), non-Flate single filter, /DecodeParms present — each returns None
    (skip), never inflating an unexpected encoding blind. No filter → raw passthrough."""
    import types

    import pikepdf

    from services.variant_store import _read_attachment_capped

    class _Stream:
        def __init__(self, raw, d):
            self._raw, self._d = raw, d

        def read_raw_bytes(self):
            return self._raw

        def get(self, k, default=None):
            return self._d.get(k, default)

    def _fs(raw, d):
        return types.SimpleNamespace(
            get_file=lambda: types.SimpleNamespace(obj=_Stream(raw, d)))

    cap = 1024
    # raw larger than the cap → rejected before any decode
    assert _read_attachment_capped(_fs(b"\0" * (cap + 1), {}), cap) is None
    # double /FlateDecode (filter array) → never inflated blind
    arr = pikepdf.Array([pikepdf.Name.FlateDecode, pikepdf.Name.FlateDecode])
    assert _read_attachment_capped(_fs(b"x", {"/Filter": arr}), cap) is None
    # a non-Flate single filter → rejected
    assert _read_attachment_capped(
        _fs(b"x", {"/Filter": pikepdf.Name.ASCIIHexDecode}), cap) is None
    # /FlateDecode but with /DecodeParms present → rejected
    assert _read_attachment_capped(
        _fs(b"x", {"/Filter": pikepdf.Name.FlateDecode, "/DecodeParms": object()}), cap) is None
    # no /Filter at all → raw passed straight through
    assert _read_attachment_capped(_fs(b"hello", {}), cap) == b"hello"


def test_node_id_survives_save_reload(tmp_path):
    pdf_path = tmp_path / "src.pdf"
    pdf_path.write_bytes(_make_pdf(1))
    bel = str(tmp_path / "doc.belegtool")
    api = CoreApi()
    sid = api.open()["session"]
    resp = api.import_paths(sid, [str(pdf_path)])
    saved_id = _first_leaf(resp["tree"])["id"]
    api.save(sid, bel)
    api2 = CoreApi()
    sid2 = api2.open(path=bel)["session"]
    leaf = next(n for n in api2._sessions[sid2].document.root.iter() if not n.is_folder)
    assert leaf.id == saved_id  # uid persisted → attachments match


def test_seed_decoded_total_is_bounded_across_attachments(tmp_path, monkeypatch):
    """R1-01: unpack() capped each blob separately, so many tiny compressed blobs
    could decode to N x cap in the engine's unbounded persisted layer. The DECODED
    bytes are now a running budget across all attachments."""
    from core.bridge import load_belegtool
    from services import variant_blobs as vb
    from services import variant_store
    pdf_a = tmp_path / "a.pdf"; pdf_a.write_bytes(_make_pdf(1))
    pdf_b = tmp_path / "b.pdf"; pdf_b.write_bytes(_make_pdf(2))
    pdf_c = tmp_path / "c.pdf"; pdf_c.write_bytes(_make_pdf(3))
    bel = str(tmp_path / "doc.belegtool")
    api = CoreApi()
    sid = api.open()["session"]
    for p in (pdf_a, pdf_b, pdf_c):
        api.import_paths(sid, [str(p)])
    for n in api._sessions[sid].document.root.iter():
        if not n.is_folder and n.original_data:
            api._engine.seed_variants(n.original_data, {150: {"jpg": b"V" * 600}})
    assert api.save(sid, bel)["ok"]
    document = load_belegtool(bel)

    assert variant_store.seed_variants_from_file(bel, document, RealEngine()) == 3

    monkeypatch.setattr(vb, "MAX_TOTAL_BYTES", 1000)  # per-blob default; 600 fits once
    eng = RealEngine()
    seeded = variant_store.seed_variants_from_file(bel, document, eng)
    assert seeded == 1  # 600 + 600 > 1000 total decoded budget


# --- audit s3 (SV)
def _deflate_blob(n_bytes):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("150/jpg", b"\0" * n_bytes)
    return buf.getvalue()


def test_sv3_decoded_total_is_shared_across_attachments(tmp_path, monkeypatch):
    monkeypatch.setattr(variant_store, "MAX_TOTAL_DECODED_BYTES", 250_000, raising=False)
    path = str(tmp_path / "f.pdf")
    with pikepdf.new() as pdf:
        pdf.add_blank_page()
        for i in range(8):
            pdf.attachments[f"variant_n{i}"] = pikepdf.AttachedFileSpec(
                pdf, _deflate_blob(100_000), mime_type="application/zip")
        variant_store._prepare_seal(pdf)
        pdf.save(path)
    variant_store._seal_file(path)
    nodes = [SimpleNamespace(id=f"n{i}", is_folder=False, original_data=b"src%d" % i)
             for i in range(8)]
    doc = SimpleNamespace(root=SimpleNamespace(iter=lambda: iter(nodes)))
    retained = []
    engine = SimpleNamespace(seed_variants=lambda src, v: retained.append(
        sum(len(b) for m in v.values() for b in m.values())))
    variant_store.seed_variants_from_file(path, doc, engine)
    assert 0 < sum(retained) <= 250_000


# --- audit v3 (S)
def test_s5_corrupt_blob_unpack_returns_empty():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("150/jpg", b"hello world " * 100)
    raw = bytearray(buf.getvalue())
    i = raw.index(b"150/jpg") + len(b"150/jpg")
    for k in range(i + 4, i + 20):
        raw[k] ^= 0xFF
    assert variant_blobs.unpack(bytes(raw)) == {}


# --- audit R10/R11
def test_r10_embed_falls_back_in_place_when_replace_denied(tmp_path, monkeypatch):
    p = tmp_path / "a.belegtool"
    pdf = pikepdf.new(); pdf.add_blank_page(); pdf.save(p); pdf.close()
    monkeypatch.setattr(variant_store, "_collect_variant_blobs", lambda *a, **k: {"variant_x": b"zz"})

    def deny(*a, **k):
        raise PermissionError(5, "held open")
    monkeypatch.setattr(os, "replace", deny)
    assert variant_store.embed_variants(str(p), None, None) == 1
    with pikepdf.open(p) as q:
        assert "variant_x" in q.attachments
    assert not [f for f in os.listdir(tmp_path) if ".tmp-" in f]


# --- audit round 78: a stamp another program put on a page vanished when a stored variant was applied
def _saved_with_variant(tmp_path, through_lock):
    """A saved document with one entry and one stored variant; written the two ways a save can take."""
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(_make_pdf(1))
    api = CoreApi()
    sid = api.open()["session"]
    api.import_paths(sid, [str(pdf)])
    document = api._sessions[sid].document
    leaf = next(n for n in document.root.iter() if not n.is_folder)
    api._engine.seed_variants(leaf.original_data, {150: {"jpg": _make_pdf(1)[:200]}})
    bel = str(tmp_path / "a.belegtool")
    if through_lock:
        class Lock:
            path = bel
            read_all = staticmethod(lambda: b"")
            overwrite = staticmethod(lambda data: (tmp_path / "a.belegtool").write_bytes(data))
        api._save_through_lock(Lock, bel, document, True)
    else:
        assert api.save(sid, bel)["ok"]
    return bel


def _seeded(bel):
    from core.bridge import load_belegtool
    return variant_store.seed_variants_from_file(bel, load_belegtool(bel), RealEngine())


def _rewritten(pdf, bel):
    pdf.save(bel)


def _appended(pdf, bel):
    """An incremental update: our bytes stay, the change stands behind them."""
    with open(bel, "r+b") as f:
        data = f.read()
        f.write(data[data.rindex(b"startxref"):])


@pytest.mark.parametrize("through_lock", [False, True])
@pytest.mark.parametrize("change", [_rewritten, _appended])
def test_variants_of_a_file_another_program_changed_are_not_used(tmp_path, through_lock, change):
    bel = _saved_with_variant(tmp_path, through_lock)
    assert _seeded(bel) == 1  # untouched: no recomputing
    with pikepdf.open(bel, allow_overwriting_input=True) as pdf:
        pdf.pages[0].obj.Annots = pikepdf.Array([])
        change(pdf, bel)
    with pikepdf.open(bel) as pdf:
        assert any(n.startswith("variant_") for n in pdf.attachments)  # still there, but of older pages
    assert _seeded(bel) == 0


def test_the_seal_leaves_the_file_intact(tmp_path):
    bel = _saved_with_variant(tmp_path, False)
    with pikepdf.open(bel) as pdf:
        assert not pdf.check_pdf_syntax() and pdf.is_linearized
