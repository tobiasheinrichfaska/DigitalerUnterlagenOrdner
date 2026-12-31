# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Supply-chain guard (audit r7 S1/S3/S4): own git packages are pinned to a commit SHA, never a movable tag."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OWN = ("datev-dokab", "belegtool-archives", "belegtool-compress")
SHA_RE = re.compile(r"^(?P<name>[\w.-]+) @ git\+https://github\.com/tobiasheinrichfaska/(?P=name)\.git@[0-9a-f]{40}(\s+#.*)?$")


def test_own_packages_pinned_to_40_hex_sha():
    lines = [ln.strip() for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    for name in OWN:
        hits = [ln for ln in lines if ln.startswith(name + " @")]
        assert len(hits) == 1, name
        assert SHA_RE.match(hits[0]), f"{name} not pinned to a 40-hex SHA: {hits[0]}"


def test_every_git_requirement_is_sha_pinned():
    for ln in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if "git+" in ln and not ln.lstrip().startswith("#"):
            assert re.search(r"@[0-9a-f]{40}(\s|$)", ln), ln


def test_workflow_actions_pinned_to_sha():
    for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
        for ln in wf.read_text(encoding="utf-8").splitlines():
            m = re.search(r"\buses:\s*(\S+)", ln)
            if m and not m.group(1).startswith("./"):
                assert re.search(r"@[0-9a-f]{40}$", m.group(1)), f"{wf.name}: {ln.strip()}"


def test_build_ps1_uses_npm_ci():
    text = (ROOT / "build.ps1").read_text(encoding="utf-8")
    assert not re.search(r"^\s*npm install\b", text, re.M)


# --- dependency updates 2026-12
def test_cryptography_is_pinned_directly():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    assert [ln for ln in lines if re.match(r"cryptography==\d", ln)], "cryptography must be a direct pin"
