---
name: meeting-notes
description: Turn a meeting transcript (from Deskmate's recorder or pasted text) into clear notes with summary, decisions and action items. Use when asked to summarise a meeting or write minutes.
---

# Meeting notes

Transcripts are automatic: no speaker names, some misheard words. Infer carefully; never invent owners or dates.

## Output format (Markdown, saved next to the transcript as "<name> - notes.md")
```
# <Meeting title> — notes
_<date> · <duration>_

## Summary
3–5 sentences: purpose, main outcomes.

## Decisions
- …

## Action items
| # | Action | Owner | Due |
|---|--------|-------|-----|
| 1 | … | (name if said, else "—") | (date if said, else "—") |

## Open questions / follow-ups
- …

## Key details
Numbers, names, links and anything someone said to remember.
```

## Tips
- If the transcript is long, read it in chunks (read_file with offset) and take notes as you go.
- Quote short exact phrases only when the wording matters (commitments, figures).
- In your reply, repeat the summary and the action-item table so the user sees them without opening the file.
