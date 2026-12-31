# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The client list: cached for a short time per connection; without it nothing is filed."""
import pytest

from core.api import CoreApi


# --- acceptance findings AC-1/2/4/5, IO-6
# --- AC-4 -------------------------------------------------------------------
class _Svc:
    def __init__(self, clients=None, fail=False):
        self.clients, self.fail, self.filed = clients, fail, []

    def list_clients(self):
        if self.fail:
            raise RuntimeError("down")
        return self.clients

    def file_document(self, *a, **k):
        self.filed.append(k)
        return {"ok": True, "provenance": {"doc_guid": "g", "file_id": 1, "structure_item_id": 2,
                                           "correspondence_partner_guid": k.get("client_guid")}}


def _core(svc):
    core = CoreApi()
    core._datev_mode = True
    core._datev_service = svc
    return core


@pytest.mark.parametrize("svc", [_Svc(clients=[]), _Svc(fail=True)])
def test_no_client_list_means_no_datev_filing(svc, tmp_path):
    import fitz
    d = fitz.open(); d.new_page(); d.save(str(tmp_path / "a.pdf"))
    core = _core(svc)
    sid = core.open()["session"]
    core.import_paths(sid, [str(tmp_path / "a.pdf")], None, None)
    r1 = core.datev_file(sid, client_guid="c1", description="d")
    r2 = core.datev_export(sid, client_guid="c1", description="d")
    for r in (r1, r2):
        assert r["ok"] is False and r["error"]
    assert svc.filed == []


# --- IO-6 -------------------------------------------------------------------
def test_set_datev_mode_reports_settings_write_failure(monkeypatch):
    import infra.settings as st

    def boom(**kw):
        raise OSError("disk full")
    monkeypatch.setattr(st, "update_settings", boom)
    core = CoreApi()
    core._datev_mode = False
    r = core.set_datev_mode(True)
    assert r["ok"] is False and r["error"]
    assert core._datev_mode is False


# --- backend round 2026-11-28
# --- R12-6 ------------------------------------------------------------------
class _ClientsSvc:
    def __init__(self, clients=None, fail=False):
        self.calls = 0
        self.clients = clients if clients is not None else [{"guid": "g", "number": "1", "name": "M"}]
        self.fail = fail

    def list_clients(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError("down")
        return self.clients

    def status(self):
        return {"ok": True, "connected": True}


def _datev_core(svc):
    core = CoreApi()
    core._datev_mode = True
    core._datev_service = svc
    return core


def test_list_clients_is_cached_within_ttl():
    svc = _ClientsSvc()
    core = _datev_core(svc)
    assert core.datev_clients()["clients"] == svc.clients
    assert core._datev_require_clients(svc) is None
    core.datev_clients()
    assert svc.calls == 1


def test_list_clients_cache_expires(monkeypatch):
    svc = _ClientsSvc()
    core = _datev_core(svc)
    core.datev_clients()
    core._datev_clients_ttl = 0.0
    core.datev_clients()
    assert svc.calls == 2


def test_list_clients_cache_invalidated_by_mode_toggle_and_epoch(monkeypatch):
    svc = _ClientsSvc()
    core = _datev_core(svc)
    core.datev_clients()
    core._datev_connect_epoch += 1               # reconnect / toggle supersedes the epoch
    core.datev_clients()
    assert svc.calls == 2
    monkeypatch.setattr("infra.settings.update_settings", lambda **k: None)
    core.set_datev_mode(False)
    assert core._datev_clients_cache is None


def test_list_clients_failure_and_empty_are_not_cached():
    svc = _ClientsSvc(fail=True)
    core = _datev_core(svc)
    assert core.datev_clients()["ok"] is False
    svc.fail = False
    assert core.datev_clients()["ok"] is True
    svc2 = _ClientsSvc(clients=[])
    core2 = _datev_core(svc2)
    core2.datev_clients(); core2.datev_clients()
    assert svc2.calls == 2


# --- mutation audit R20
class _NamedClientsSvc:
    def __init__(self, name):
        self.clients = [{"guid": name, "number": "1", "name": name}]
        self.calls = 0

    def list_clients(self):
        self.calls += 1
        return self.clients

    def status(self):
        return {"ok": True, "connected": True}


def test_a17_clients_cache_is_per_service_object():
    """A new service object (reconnect) must never be served the OLD service's Mandanten,
    even within the TTL and without an epoch bump."""
    a, b = _NamedClientsSvc("A"), _NamedClientsSvc("B")
    core = CoreApi()
    core._datev_mode = True
    core._datev_service = a
    assert core.datev_clients()["clients"][0]["guid"] == "A"
    core._datev_service = b
    assert core.datev_clients()["clients"][0]["guid"] == "B" and b.calls == 1
