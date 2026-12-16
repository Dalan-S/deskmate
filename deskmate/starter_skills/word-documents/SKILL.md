---
name: word-documents
description: Create or edit Word (.docx) files — reports, letters, memos — with real headings, tables and styles. Use whenever the user wants a .docx or "a Word document".
---

# Word documents (.docx)

Use the `python-docx` library via run_command. Install once if missing: `pip install python-docx`.

## Creating
1. Draft the content first (outline → full text). Don't start with formatting.
2. Write a script `make_doc.py` in the workspace with write_file, then run it.
3. Use real structure so the document navigates well:
   - `doc.add_heading(text, level=1..3)` for headings (never bold body text as a fake heading)
   - `doc.add_paragraph(text, style="List Bullet")` / `"List Number"` for lists
   - `doc.add_table(rows, cols, style="Light Grid Accent 1")` for tables; header row bold
   - Page margins: `section.left_margin = Inches(1)`
   - Body font: `doc.styles["Normal"].font.name = "Calibri"`, size `Pt(11)`
4. Save as a clear file name, e.g. `Quarterly report - 2026-Q4.docx`.

## Editing an existing .docx
- Read it with read_file (gives the text). To change it, open with `Document(path)`, edit paragraphs/runs
  in place (preserve run formatting), and save to a NEW file name unless told to overwrite.

## Checking
- Re-open the saved file and print headings + paragraph count to confirm it worked.
- Tell the user the file path and a one-line summary of the contents.
