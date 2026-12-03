# Task 6 implementation report

Status: complete.

## Changes

- `sitemap_monitor/web.py`: added only `GET /api/template-reports` and `GET /api/template-reports/<int:report_id>`, backed by the existing list/detail service methods. Unknown reports return a JSON 404. No report write, analysis, or refresh endpoint was added.
- `sitemap_monitor/templates/index.html`: added the read-only Chinese 模板报告 panel below monitoring, including `template-report-list` and `template-report-rows`, status text, and guidance to run analysis in ChatGPT/Codex.
- `sitemap_monitor/static/app.js`: independently loads report summaries on page initialization and opens the newest report. Displays generated time, window, refresh counts, item count, rank, URL, duplicate-site count, original latest lastmod, label reuse, analysis note, and expandable source sites with original URL/lastmod/snapshot time/crawl ID. Report requests use their own selection and sequence state. Stale detail successes and failures are ignored; loading/errors stay in the report panel. URLs and text are escaped, and non-HTTP(S) report/source URLs are not rendered as links.
- `sitemap_monitor/static/styles.css`: added report layout, list selection, expandable sources, focus treatment, and mobile single-column layout with bounded report history and horizontal table scrolling.
- `tests/test_web.py`: added API persistence/list/detail/source assertions, empty/missing/read-only endpoint checks, panel DOM checks, and a Node browser-script test covering initial newest selection, out-of-order successful responses, stale errors, current errors, source rendering/escaping, read-only requests, and unchanged site/crawl/filter/export state.

## TDD and verification

RED: `py -m pytest tests/test_web.py -k template_report -q` — **4 failed, 26 deselected**. Failures were the absent report API (404), absent panel IDs, and missing initial newest-report request.

GREEN:

- `py -m pytest tests/test_web.py -q` — **30 passed** in 2.07s. Both report and existing crawl Node race tests executed; no skips.
- `py -m pytest -q` — **124 passed** in 6.74s. No failures or skips.
- `node --check sitemap_monitor/static/app.js` — exit 0.

The `python` executable resolves to a nonfunctional Windows Store alias in this environment, so verification used the installed `py` launcher.

## Concerns and limits

No known failing checks. Responsive layout was inspected in the saved HTML/CSS; no interactive browser visual pass was performed. Initial report-list load failures show a local retry-by-refresh message; individual report failures can be retried by selecting the report again. Existing site, crawl, filter, export, form, and ordering behavior was preserved. No Git commands, README edits, or agent dispatch were performed.
