# Task 6: Add read-only template report APIs and browser view

**Files:** `sitemap_monitor/web.py`, `sitemap_monitor/templates/index.html`, `sitemap_monitor/static/app.js`, `sitemap_monitor/static/styles.css`, `tests/test_web.py`.

**Interfaces:** add read-only `GET /api/template-reports`, `GET /api/template-reports/<int:report_id>` using approved list/detail methods.

## Requirements

1. TDD: fail API/DOM tests proving report list/detail with nested ranked sources and IDs `template-report-list`, `template-report-rows` exist. Run targeted web tests and record RED.
2. Flask routes must return report summaries/list and a detailed nested report; unknown ID is 404. Do not add web write/report-analysis/refresh routes.
3. Add a "模板报告" panel below monitoring: list generated time/window/refresh summary/count; newest report loads on initial page fetch; render rank, URL, duplicate-site count, latest lastmod, and expandable source sites. Empty state must say analysis runs in ChatGPT/Codex.
4. Keep report selection state isolated from all existing site/crawl/filter/export state. Add responsive styles and a Node script race test ensuring newest report selection wins on out-of-order responses.
5. Run full web and project tests; record GREEN.

## Constraints

- Read-only UI: never trigger Agent analysis or refresh.
- Preserve all existing page behavior and Chinese style.
- No README work here (Task 7); no Git; apply_patch only; do not dispatch agents.
