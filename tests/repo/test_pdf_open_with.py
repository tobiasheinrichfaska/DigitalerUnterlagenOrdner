# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""BelegTool is offered under 'Open with' for PDFs, never set as the default program.

Manifest is parsed; the PowerShell installer cannot run here and is checked STATICALLY.
Windows behaviour is UNVERIFIED."""
import os
import re
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
UAP = "{http://schemas.microsoft.com/appx/manifest/uap/windows10}"


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _associations():
    root = ET.fromstring(_read("packaging", "AppxManifest.xml").encode("utf-8"))
    return {a.get("Name"): [t.text for t in a.iter(f"{UAP}FileType")]
            for a in root.iter(f"{UAP}FileTypeAssociation")}


def test_manifest_has_a_separate_pdf_association():
    assert _associations() == {"belegtool": [".belegtool"], "pdf": [".pdf"]}


def _script():
    return _read("packaging", "install-machinewide.ps1")


def _blocks():
    src = _script()
    start = src.index("if ($Uninstall)")
    end = src.index("return", start)
    return src[start:end], src[end:]


def test_installer_offers_pdf_only_via_open_with():
    _, install = _blocks()
    assert r"HKLM:\SOFTWARE\Classes\.pdf\OpenWithProgids" in _script()
    assert re.search(r"New-ItemProperty -Path \$PdfOpenWith -Name \$PdfProgId", install)
    assert "-Name '.pdf'" in install          # listed in the app's SupportedTypes


def test_installer_never_sets_or_wipes_the_pdf_default():
    src = _script()
    code = re.sub(r"<#.*?#>", "", src, flags=re.S)
    code = "\n".join(l for l in code.splitlines() if not l.lstrip().startswith("#"))
    assert "UserChoice" not in code
    # no write to the default value of .pdf, and the .pdf key is never created by force or removed
    assert not re.search(r"Set-Default\s+['\"][^'\"]*Classes\\\.pdf", code)
    assert not re.search(r"Set-(Default|ItemProperty)\s+(-Path\s+)?\$PdfOpenWith", code)
    assert not re.search(r"Remove-Item\s+[^\n]*(\$PdfOpenWith|Classes\\\.pdf)", code)
    assert not re.search(r"['\"]HKLM:\\SOFTWARE\\Classes\\\.pdf['\"]", code)
    # New-Item -Force on an EXISTING registry key deletes its values: only when it is missing
    for line in code.splitlines():
        if "New-Item " in line and "$PdfOpenWith" in line:
            assert "if (-not (Test-Path $PdfOpenWith))" in line


def test_uninstall_removes_only_our_pdf_entries():
    uninstall, _ = _blocks()
    assert re.search(r"Remove-ItemProperty -Path \$PdfOpenWith -Name \$PdfProgId", uninstall)
    assert r'"HKLM:\SOFTWARE\Classes\$PdfProgId"' in uninstall
