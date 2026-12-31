# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""The test environment itself: sample files, import path, own profile and temp folder per process."""
import configparser
import os
import tempfile
from pathlib import Path

import pytest


# --- audit R9
ROOT = Path(__file__).resolve().parents[2]


def test_t2_create_valid_pdf_is_cwd_independent(tmp_path, monkeypatch):
    import helpers
    monkeypatch.chdir(tmp_path)
    assert helpers.create_valid_pdf(1).startswith(b"%PDF")
    assert helpers.SAMPLE_PDF.is_absolute()


def test_t2_lfs_pointer_fails_loudly_instead_of_blank_fallback(tmp_path, monkeypatch):
    import helpers
    ptr = tmp_path / "sample.pdf"
    ptr.write_bytes(b"version https://git-lfs.github.com/spec/v1\noid sha256:00\nsize 1\n")
    monkeypatch.setattr(helpers, "SAMPLE_PDF", ptr)
    with pytest.raises(pytest.fail.Exception, match="git lfs pull"):
        helpers.create_valid_pdf(1)


def test_t2_missing_sample_fails_loudly(tmp_path, monkeypatch):
    import helpers
    monkeypatch.setattr(helpers, "SAMPLE_PDF", tmp_path / "nope.pdf")
    with pytest.raises(pytest.fail.Exception, match="git lfs pull"):
        helpers.create_valid_pdf(1)


def test_t3_pytest_ini_puts_repo_root_on_pythonpath():
    cp = configparser.ConfigParser()
    cp.read(ROOT / "pytest.ini")
    assert cp["pytest"]["pythonpath"].strip() == "."


def test_t4_profile_dirs_are_isolated_from_the_real_home():
    tmp = Path(os.environ["PYTEST_DEBUG_TEMPROOT"]).resolve()
    for var in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        p = Path(os.environ[var]).resolve()
        assert tmp in p.parents or p == tmp, f"{var}={p} is not under the temp dir"


def test_t4_temp_dir_belongs_to_this_process_alone(tmp_path):
    """Two test processes sharing one temp dir delete each other's beleg_* folders (sweep test in test_core_api)."""
    home, tmp = Path(os.environ["HOME"]).resolve(), Path(tempfile.gettempdir()).resolve()
    assert home in tmp.parents, f"{tmp} is shared with other processes"
    for var in ("TMPDIR", "TEMP", "TMP"):  # subprocesses started by a test
        assert Path(os.environ[var]).resolve() == tmp
    assert home not in tmp_path.resolve().parents  # pytest keeps tmp_path of the last runs for debugging
