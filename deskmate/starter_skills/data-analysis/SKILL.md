---
name: data-analysis
description: Analyse CSV/Excel/JSON data with pandas, make charts, and produce a readable report. Use for "analyse this data", trends, summaries, charts or dashboards.
---

# Data analysis

Tools: `pandas`, `matplotlib` (install if missing). Work in scripts, not in your head — never estimate numbers.

1. **Profile first**: load the file, print shape, columns, dtypes, `head()`, missing values, obvious issues
   (duplicates, bad dates, units). Tell the user about anything that changes the analysis.
2. **Clean** in a copy; keep the original untouched. Log what you changed.
3. **Answer the question** with groupbys/pivots; print the actual numbers you'll quote.
4. **Charts**: one idea per chart, labelled axes with units, readable fonts, no 3D/pie unless asked.
   Save PNGs (`dpi=150`) in a `charts/` folder.
5. **Report**: write `analysis.md` (or a self-contained `report.html` embedding the PNGs as base64) with
   key findings first, then method, then charts and tables.
6. Reply with 3–5 headline findings (with numbers) and the file paths.
