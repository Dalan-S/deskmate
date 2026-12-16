---
name: file-organizer
description: Safely organise, rename, de-duplicate or clean up folders of files. Use for "organise my downloads", "rename these files", "find duplicates".
---

# File organiser

Safety first — the user's files are irreplaceable.

1. **Survey**: list_files (recursive) and summarise counts by type, size and age before touching anything.
2. **Propose a plan** (folder structure + naming rule) and show a sample of 5–10 moves. For more than ~20 files,
   or anything outside the workspace, wait for the user's OK.
3. **Move, don't delete**: put would-be deletions in a `_to_review/` folder instead of deleting.
4. **Log every change** to `organize-log.csv` (old path, new path) so it can be undone; offer an undo script.
5. Duplicates: compare by size then SHA-256 hash; keep the oldest/best-named copy.
6. Use a Python script via run_command for bulk work (pathlib + shutil.move); handle name collisions by adding
   " (2)", never overwrite.
7. Finish with a summary: how many files moved, where, and where the log is.
