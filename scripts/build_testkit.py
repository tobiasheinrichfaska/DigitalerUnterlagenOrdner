# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""Build the human-tester kit from manual_tests/*.md.

    python scripts/build_testkit.py            # sample files + the PDFs whose source changed
    python scripts/build_testkit.py --all      # print every PDF again (after a change to scripts/testkit/pdf.py)
    python scripts/build_testkit.py --check    # validate the sources only
    python scripts/build_testkit.py --no-pdf   # sample files only (no Edge needed)

Writes one folder per test case under manual_tests/testpakete/ (instruction PDF plus a
"Beispieldateien" folder), the overview 00_Start_hier.pdf, and the Microsoft Store
installation guide (docs/Installation_Microsoft_Store.pdf, copied into the kit).
The kit folder is owned by this script: files it did not write are removed.
"""

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.testkit import cases, page, pdf  # noqa: E402
from scripts.testkit.samples import SAMPLES  # noqa: E402
from version_info import VERSION  # noqa: E402

MANUAL = ROOT / "manual_tests"
KIT = MANUAL / "testpakete"
# What each PDF was printed from. Lets a test tell a stale PDF from a current one
# without needing a browser (tests/repo/test_testkit.py).
MANIFEST = MANUAL / "testpakete.manifest.json"
SCRATCH = ROOT / ".tmp" / "testkit"
OVERVIEW_SRC = MANUAL / "README.md"
OVERVIEW_CUT = "<!-- testkit:entwickler -->"  # the README continues with maintainer notes
GUIDE_SRC = ROOT / "docs" / "installation-microsoft-store.md"
GUIDE_PDF = ROOT / "docs" / "Installation_Microsoft_Store.pdf"
OVERVIEW_NAME = "00_Start_hier.pdf"
GUIDE_NAME = "00_Installation_Microsoft_Store.pdf"
SAMPLE_DIR = "Beispieldateien"


@dataclass(frozen=True)
class Doc:
    name: str  # scratch file stem
    html: str
    pdf: Path
    title: str


def case_folder(area: cases.Area, case: cases.Case) -> Path:
    return KIT / area.folder_name / case.folder_name


def documents(areas: List[cases.Area]) -> List[Doc]:
    """Every PDF of the kit with the HTML it is printed from."""
    docs = [Doc(f"{area.number}_{case.id}", page.case_page(area, case, SAMPLES, VERSION),
                case_folder(area, case) / case.pdf_name, f"{case.id} – {case.title}")
            for area in areas for case in area.cases]
    overview = OVERVIEW_SRC.read_text(encoding="utf-8").split(OVERVIEW_CUT)[0]
    docs.append(Doc("00_overview",
                    page.document_page("Manuelle Tests – Start hier", overview, VERSION, "Manuelle Tests",
                                       extra_html=page.index_html(areas, SAMPLES)),
                    KIT / OVERVIEW_NAME, "BelegTool – Manuelle Tests"))
    docs.append(Doc("00_guide",
                    page.document_page("Installation aus dem Microsoft Store",
                                       GUIDE_SRC.read_text(encoding="utf-8"), VERSION, "Installation"),
                    GUIDE_PDF, "BelegTool – Installation aus dem Microsoft Store"))
    return docs


def _digest(doc: Doc) -> str:
    return hashlib.sha256(doc.html.encode("utf-8")).hexdigest()


def manifest(docs: List[Doc], root: Path = ROOT) -> Dict[str, str]:
    return {doc.pdf.relative_to(root).as_posix(): _digest(doc) for doc in docs}


def _is_pdf(path: Path) -> bool:
    """False for a missing file and for a Git LFS pointer."""
    if not path.is_file():
        return False
    with path.open("rb") as handle:
        return handle.read(5) == b"%PDF-"


def outdated(docs: List[Doc], recorded: Dict[str, str], root: Path = ROOT) -> List[Doc]:
    """The PDFs to print: source changed since the recorded print, or no readable PDF on disk.
    (Edge prints some pages differently each time; reprinting them all only makes noise in Git.)"""
    return [doc for doc in docs
            if recorded.get(doc.pdf.relative_to(root).as_posix()) != _digest(doc) or not _is_pdf(doc.pdf)]


def _record(entries: Dict[str, str]) -> None:
    MANIFEST.write_text(json.dumps(entries, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def print_outdated(docs: List[Doc], scratch: Path, everything: bool = False, root: Path = ROOT) -> int:
    """Print what is outdated (or everything) and record it. The entries go BEFORE the print:
    a run that dies half way must not leave a broken PDF that counts as current."""
    recorded = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() and not everything else {}
    to_print = outdated(docs, recorded, root)
    stale = {doc.pdf.relative_to(root).as_posix() for doc in to_print}
    if stale:
        _record({name: digest for name, digest in recorded.items() if name not in stale})
    pdf.print_all([(_write(scratch / "html" / f"{doc.name}.html", doc.html.encode("utf-8")), doc.pdf, doc.title)
                   for doc in to_print], scratch)
    _record(manifest(docs, root))
    return len(to_print)


def _write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _prune(root: Path, keep) -> int:
    """Remove everything under ``root`` that this run did not produce."""
    removed = 0
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_file() and path not in keep:
            path.unlink()
            removed += 1
        elif path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    return removed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="nur die Quellen prüfen")
    parser.add_argument("--no-pdf", action="store_true", help="keine PDFs drucken")
    parser.add_argument("--all", action="store_true", help="alle PDFs neu drucken, nicht nur die geänderten")
    args = parser.parse_args(argv)

    areas = cases.load_areas(MANUAL)
    problems = cases.validate(areas, SAMPLES)
    for problem in problems:
        print("FEHLER:", problem)
    for name in cases.unused_samples(areas, SAMPLES):
        print("Hinweis: Beispieldatei wird von keinem Test benutzt:", name)
    total = sum(len(area.cases) for area in areas)
    print(f"{len(areas)} Bereiche, {total} Testfälle, {len(SAMPLES)} Beispieldateien im Katalog")
    if problems:
        return 1
    if args.check:
        return 0

    built = {name: sample.build() for name, sample in SAMPLES.items()}
    written = {_write(case_folder(area, case) / SAMPLE_DIR / name, built[name])
               for area in areas for case in area.cases for name in case.samples}
    if args.no_pdf:
        print(f"{len(written)} Beispieldateien geschrieben; PDFs übersprungen (--no-pdf)")
        return 0

    docs = documents(areas)
    printed = print_outdated(docs, SCRATCH, everything=args.all)
    written.update(doc.pdf for doc in docs if KIT in doc.pdf.parents)
    written.add(_write(KIT / GUIDE_NAME, GUIDE_PDF.read_bytes()))
    removed = _prune(KIT, written)
    size = sum(path.stat().st_size for path in written) / 1024 / 1024
    print(f"{printed} von {len(docs)} PDFs gedruckt, {len(written)} Dateien im Testpaket ({size:.1f} MB), {removed} veraltete entfernt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
