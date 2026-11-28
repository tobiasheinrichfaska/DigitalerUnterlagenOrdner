# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Headless Edge hung on random pages while printing the tester kit (2026-11-28)."""

import subprocess
from pathlib import Path

import pytest

from scripts.testkit import pdf


def _fake_edge(monkeypatch, hangs):
    profiles = []

    def run(cmd, **kwargs):
        profiles.append(next(a for a in cmd if a.startswith("--user-data-dir=")))
        if len(profiles) <= hangs:
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        Path(next(a for a in cmd if a.startswith("--print-to-pdf=")).split("=", 1)[1]).write_bytes(b"%PDF")

    monkeypatch.setattr(pdf.subprocess, "run", run)
    return profiles


def test_a_hanging_print_is_retried_with_a_fresh_profile(tmp_path, monkeypatch):
    profiles = _fake_edge(monkeypatch, hangs=1)
    pdf._print(Path("edge"), tmp_path / "a.html", tmp_path / "a.pdf", tmp_path / "profile")
    assert (tmp_path / "a.pdf").is_file()
    assert len(profiles) == 2 and profiles[0] != profiles[1]


def test_a_print_that_always_hangs_still_fails(tmp_path, monkeypatch):
    profiles = _fake_edge(monkeypatch, hangs=99)
    with pytest.raises(subprocess.TimeoutExpired):
        pdf._print(Path("edge"), tmp_path / "a.html", tmp_path / "a.pdf", tmp_path / "profile")
    assert len(profiles) == 3
