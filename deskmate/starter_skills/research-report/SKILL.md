---
name: research-report
description: Research a topic on the web and write a sourced report (comparison, market scan, literature review, buying guide). Use for "research", "compare", "find out about" requests that need several sources.
---

# Research report

1. **Plan**: write the 3–6 questions the report must answer into update_todos.
2. **Search wide, then deep**: several different web_search queries per question (vary wording, add the year
   for current topics). Open the best 2–4 results per question with fetch_url. Prefer primary sources
   (official sites, docs, papers, filings) over blogs and SEO lists.
3. **Check**: when sources disagree, look for a third and say which you trust and why. Note dates — say when
   information may be out of date.
4. **Write** `report-<topic>.md`:
   - TL;DR (3–5 bullets with the answer)
   - Sections per question; comparison tables where useful
   - Every factual claim followed by a source link `[Source](url)`
   - "Limitations" — what you couldn't verify
5. Reply with the TL;DR and the file path. Paraphrase sources; don't paste long quotes.
