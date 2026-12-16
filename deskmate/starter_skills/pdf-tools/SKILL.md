---
name: pdf-tools
description: Read, extract, merge, split, rotate, fill or create PDF files. Use whenever a PDF is involved.
---

# PDF tools

Libraries (install as needed): `pypdf` (merge/split/rotate/forms), `pdfplumber` (text + tables),
`reportlab` (create PDFs). For scanned PDFs, text extraction returns nothing — say so and offer OCR
(`pip install ocrmypdf` needs Tesseract) only if the user wants it.

- Extract text: `pdfplumber.open(p)` → `page.extract_text()`; tables: `page.extract_tables()` → CSV.
- Merge: `PdfWriter()` + `writer.append(path)` for each, then `writer.write(out)`.
- Split / pick pages: `PdfReader(p).pages[i]` → add to a new `PdfWriter`.
- Rotate: `page.rotate(90)`.
- Fill forms: `writer.update_page_form_field_values(writer.pages[0], {"Name": "…"})`; list fields first with
  `reader.get_fields()`.
- Create: easiest is to write HTML/Markdown, then convert; or use reportlab's `SimpleDocTemplate` with
  `Paragraph`/`Table` flowables for reports.

Always write results to new files and report the paths.
