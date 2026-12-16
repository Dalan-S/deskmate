---
name: presentations
description: Make PowerPoint (.pptx) decks with clean layouts, real titles, bullet hierarchy, images and charts. Use for any slides / deck / presentation request.
---

# Presentations (.pptx)

Use `python-pptx` (install: `pip install python-pptx`).

## Content first
- Write the storyline: one message per slide, as the slide title (a full sentence beats a label).
- 3–5 bullets max per slide, ≤ 12 words each. Put detail in speaker notes (`slide.notes_slide.notes_text_frame.text`).

## Building
- 16:9: `prs.slide_width = Inches(13.333); prs.slide_height = Inches(7.5)`.
- Layouts: 0 = title, 1 = title + content, 5 = title only (for custom charts/images), 6 = blank.
- Consistent fonts/colours: set them in one helper function and reuse it.
- Images: `slide.shapes.add_picture(path, left, top, width=...)`. Make charts with matplotlib → PNG → insert,
  or native charts via `pptx.chart.data.CategoryChartData`.
- Leave margins (≥ 0.5 in) and don't overflow text boxes; split dense slides.

## Finish
- Re-open the file and list slide titles to verify. Tell the user the path and slide count.
- If the user wants to see it, render slides to images is not available by default — describe the deck instead.
