---
name: spreadsheets
description: Build or edit Excel (.xlsx) workbooks with formulas, formatting, charts and multiple sheets. Use for budgets, trackers, financial models and any "Excel"/"spreadsheet" request.
---

# Spreadsheets (.xlsx)

Use `openpyxl` (install: `pip install openpyxl`; add `pandas` for data crunching).

## Rules for good workbooks
- Keep inputs, calculations and outputs clearly separated (an "Inputs" area or sheet).
- Use real Excel formulas (`ws["D2"] = "=B2*C2"`) instead of hard-coded results, so the user can change inputs.
- Header row: bold, filled (`PatternFill("solid", fgColor="DDE7F0")`), frozen (`ws.freeze_panes = "A2"`).
- Number formats: currency `'"$"#,##0.00'`, percent `'0.0%'`, dates `'yyyy-mm-dd'`.
- Set column widths (`ws.column_dimensions["A"].width = 24`).
- Add an Excel table (`openpyxl.worksheet.table.Table`) for lists so filters/sorting work.
- Charts: `openpyxl.chart.BarChart/LineChart` with a `Reference` to the data range.

## Process
1. Plan sheets and columns. 2. Write `build_xlsx.py`, run it. 3. Verify by re-loading with
   `load_workbook(path)` and printing sheet names, dimensions and a few formulas.
4. Formulas compute when opened in Excel — mention that values show after opening.

## Reading
- `pandas.read_excel(path, sheet_name=None)` to inspect all sheets; summarise shape and columns first.
