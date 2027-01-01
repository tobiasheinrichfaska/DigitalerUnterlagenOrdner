# Beta Testing BelegTool 🧪

Thanks for helping test **BelegTool** (DigitalerUnterlagenOrdner) **v3.11.4** — a
Windows desktop app that collects PDFs, scans, photos, Office files, e-mails and
archives into one foldered tree, then compresses, previews and exports the whole
thing as a single bookmarked PDF with a table of contents.

> 🌍 **Many languages — and you can help polish them!** The language switcher
> (top-right) offers 22 entries. **Fully translated:** German (default),
> English (US) / English (UK), Français, Español, Català, Русский, Українська,
> Hrvatski, 한국어, Latina, the dialects **Boarisch, Plattdüütsch, Weanerisch**, and the
> best-effort **ייִדיש (Yiddish), Gàidhlig (Scottish Gaelic), Gaeilge (Irish),
> Cymraeg (Welsh)** — these last four are complete but **would genuinely benefit from
> a native eye**; the joke language **Minionese** 🍌 is complete too. A few are partial
> just for fun (**Quenya** & **Sindarin** Elvish and
> **tlhIngan Hol** / Klingon — these fall back to German). Texts of the newest
> features (redaction, DATEV, PDF tool) exist in German and English only so far; the other
> languages show them in German until the next translation round. If
> you speak one of the best-effort ones, please send corrections (see *Translations*
> below). Feedback in German is always welcome. 🇩🇪

**Requirements:** Windows **10 or 11**. For Word/Excel/PowerPoint import you also
need **Microsoft Office installed** — without it, importing PDFs, images, archives
and e-mails still works fine.

---

## 1. Get & run the app

### Microsoft Store (simplest — but check the version)
BelegTool is in the Microsoft Store: <https://apps.microsoft.com/detail/9PL4D25N00XD>
(no SmartScreen/antivirus warnings, automatic updates). Step-by-step guide in German:
[`docs/Installation_Microsoft_Store.pdf`](docs/Installation_Microsoft_Store.pdf).
⚠️ The Store build can be **older** than the version named above — the window title shows
the installed version. For testing the newest features use Path A.

### Path A — Prebuilt download (easiest, no Python/Node)
1. Download **`BelegTool-v3.11.4-win64.zip`** from the
   [**latest release**](https://github.com/tobiasheinrichfaska/DigitalerUnterlagenOrdner/releases/latest).
2. Unzip it anywhere.
3. Double-click **`BelegTool\BelegTool.exe`**. That's it — no installation.
   - To open a saved file directly: `BelegTool.exe yourfile.belegtool`.
   - *Windows SmartScreen* may warn on first run (unsigned app) → **More info → Run anyway**.

#### ⚠️ App errors with a ".NET / Python.Runtime / clr" message — unblock the files
If you see *"Failed to resolve Python.Runtime.Loader.Initialize …"* (or a similar
pythonnet/.NET error), the usual cause is **Windows' "Mark of the Web"**: downloaded files
are flagged *"from the internet"*, and **.NET then refuses to load the bundled
`Python.Runtime.dll`**. This happens **even if you have no antivirus** — the file is present
and not infected. Fix by **unblocking the files**:
1. **Best — before extracting:** right-click the downloaded `.zip` → **Properties** → tick
   **Unblock** (de: *Zulassen* / *Blockierung aufheben*) → **OK** → then unzip.
2. **Already extracted** — in PowerShell, inside the BelegTool folder:
   ```powershell
   Get-ChildItem -Recurse . | Unblock-File
   ```
3. Extract to a normal **local** folder like `C:\BelegTool` — not under `C:\Program Files` (write-protected for the unzipped build), not on a network or removable drive, and not in a roaming/redirected profile folder such as Downloads on a terminal server (startup takes ~13 s there instead of ~3 s). The Microsoft Store/MSIX install is unaffected.

(From v3.9.4 the app detects this and shows the unblock hint instead of a raw traceback.)

#### ⚠️ Antivirus quarantines it (Norton, etc.)
The beta is **not code-signed yet**, so some antivirus tools (e.g. **Norton CyberCapture**)
may sandbox or quarantine files (often `Python.Runtime.dll`). It's a **false alarm**, not
malware: restore the quarantined files and add an **exclusion** for the BelegTool folder
(Norton → *Security History/Quarantine* → restore; *Settings → Antivirus → Exclusions*).

The signed Microsoft Store version (see above) does not show these warnings. **Please don't
file these as bugs** — they're known limitations of the unsigned zip.

### Path B — From source
1. Install **Python 3.12 or newer** and **Git** (both on PATH) and **Node.js**. *(CI tests 3.12, 3.13 and 3.14; the official prebuilt `.exe` is built with 3.13, see `build.ps1`.)*
2. In the project folder:
   ```powershell
   pip install -r requirements.txt
   cd webui
   npm install
   npm run build
   cd ..
   python host.py
   ```

---

## 2. Sample files to test with

Every manual test comes with its own sample files: the tester kit
[`manual_tests/testpakete/`](manual_tests/testpakete/) has one folder per test case,
each with the instruction PDF and a `Beispieldateien` folder (PDFs, scans, images, mails,
archives, Office files, ready-made `.belegtool` documents — all invented data). Start with
`00_Start_hier.pdf`. Bring your own files too — real-world scans and an Outlook `.msg`
are the most valuable additions.

> Getting the kit: GitHub's "Download ZIP" delivers Git-LFS pointer files instead of the
> PDFs. Clone the repository with Git LFS installed, or ask for the kit as a zip.

---

## 3. Recommended test path

Walk through the manual tests in [`manual_tests/`](manual_tests/README.md) — they are
written in **German** (the app's source language) and cover 12 areas, from installation
(`00`) through import, tree editing, preview/compression, export, the PDF tool, the
DATEV mode (`10`, needs a DATEV workstation) and redaction (`11`). Each test is self-contained; a good first
pass is `01_import`, `02_tree_operations` and `04_export_persistence`.

> Tests marked **„erst ab Version … testbar"** need at least that version — tick
> „Nicht durchführbar" if your build is older (typical for the Store build).

Core workflows to make sure you exercise: **import** (several formats),
**tree view** (folders, move, rename), **split / merge / compress**,
**TOC export** (export a multi-folder tree, open the PDF, check the table of
contents and bookmarks), and **save & reload** a `.belegtool` file.

---

## 4. Known gaps and intended behaviour — please DON'T report these as bugs

1. **Compression is irreversible after saving.** Once you apply compression to a
   node and save, the original source is dropped — you can't undo it later, and
   the option shows *"bereits komprimiert (keine Quelle)"*. This is by design.
2. **TIFF and RTF import is limited.** A multi-page TIFF imports only its first page (no warning); `.rtf` is imported as plain text.
3. **A node open in the PDF tool is locked.** Changing it, undo and redo are refused ("Dieser Eintrag wird gerade im PDF-Tool bearbeitet …") until you close the PDF tool. The PDF tool refuses multi-sheet or structured documents (open them in the organizer).
4. **"Save as…" breaks the DATEV link** (the copy is unlinked, the original stays linked), and the PDF tool hides "Write back to DATEV" for a checked-out document (save locally, check in via DATEV). The main window keeps the button; for a checked-out document it only saves the local working copy and says so.
5. **Save in a tag-view window, an unsaved document or a file opened damaged always asks for a name** (Save as).
6. **Open + Save on a plain `.pdf`** asks before it replaces that file and first writes a backup copy next to it (`<file>.original.bak`; after a redaction you can skip the backup). A `.pdf` with more than one page opens as a new, unsaved document, so Save asks for a name.

> Large exports now offer a split: the export dialog lets you split into multiple
> PDFs by page count and break level (top-level folders / any folder boundary / mid-document), so a
> big tree no longer has to be one giant file.

---

## 5. What feedback we want, and where it goes

| What | How | Template |
|---|---|---|
| 🐞 **Bugs** — something broken/wrong | New issue | *Bug report* |
| 🧪 **Impressions & UX** — confusion, gut feel, "would you use it?" | New issue | *Beta feedback* |
| 💡 **Feature ideas** | New issue | *Feature request* |
| 🌐 **Translations** — wrong/missing UI text in a language (esp. the partial ones above) | New issue or Discussions | *Beta feedback* |
| 💬 **Questions / not-sure-if-a-bug / general chat** | [Discussions](https://github.com/tobiasheinrichfaska/DigitalerUnterlagenOrdner/discussions) | — |

Open an issue at the project's **Issues** tab and pick the matching form, or start
a thread under **Discussions**. The forms ask for your app version, install method
(prebuilt vs. source), Windows version, and whether Office is installed — having
those up front saves a round-trip.

**Thank you — every report genuinely helps.** 🙏
