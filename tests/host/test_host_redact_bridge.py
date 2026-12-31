# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The page reaches redaction only through ``HostApi`` (an explicit facade, not the whole CoreApi).
Regression: ``redact`` and ``forgo_original_backup`` were missing there, so the UI could not call them."""

import inspect

import host
from core.api import CoreApi


class _Rec:
    def __init__(self):
        self.calls = []

    def redact(self, *a):
        self.calls.append(("redact", a))
        return {"ok": False, "code": "needs_confirmation", "confirmation": "t"}

    def forgo_original_backup(self, *a):
        self.calls.append(("forgo", a))
        return {"ok": True}


def test_host_exposes_redact_with_the_core_signature_and_no_markers():
    ours = inspect.signature(host.HostApi.redact).parameters
    core = inspect.signature(CoreApi.redact).parameters
    assert list(ours)[1:] == list(core)[1:]
    assert "markers" not in ours and "confirmed" not in ours


def test_host_redact_and_forgo_delegate_to_the_core():
    core = _Rec()
    api = host.HostApi(core, uid="w1")
    regions = [[0, 0.1, 0.1, 0.5, 0.2]]
    assert api.redact("s", "n", regions, "copy", True, "tok")["code"] == "needs_confirmation"
    assert api.forgo_original_backup("s", True) == {"ok": True}
    assert core.calls == [("redact", ("s", "n", regions, "copy", True, "tok")), ("forgo", ("s", True))]


def test_redact_is_part_of_the_exposed_bridge_surface():
    names = {n for n, _m in inspect.getmembers(host.HostApi(CoreApi(), uid="w1"), inspect.ismethod) if not n.startswith("_")}
    assert {"redact", "forgo_original_backup"} <= names
