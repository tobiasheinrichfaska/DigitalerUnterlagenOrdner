# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Fast fake of the Engine port for redaction tests (no PDF work, deterministic bytes)."""

import hashlib


class FakeRedactEngine:
    def __init__(self, pages=3):
        self.pages = pages
        self.calls = []
        self.forgotten = []

    def page_count(self, b: bytes) -> int:
        return self.pages

    def redact(self, pdf_bytes, regions, rasterize_all=False, markers=()):
        self.calls.append((pdf_bytes, tuple(regions), rasterize_all, tuple(markers)))
        return b"REDACTED:" + hashlib.sha1(pdf_bytes).hexdigest().encode() + b":" + repr(tuple(regions)).encode()

    def forget(self, *sources):
        self.forgotten.extend(sources)
