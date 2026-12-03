# Task 4 report — Multi-site dashboard

## Changes

- Added a Chinese website configuration form, configured-site cards, and a crawl-all control.
- Cards show each site's latest status, URL and new URL counts, error details, and select/crawl/edit/enable-disable/delete actions. Deletion asks for `window.confirm` immediately before sending the DELETE request.
- Scoped history, crawl detail, filtering, and CSV download to the selected site's API routes. Site changes clear prior filter and detail state. After crawl-all, the first completed site is selected.
- Locked crawl controls during the corresponding operation and kept the mobile result table's horizontal overflow behavior.
- Escaped displayed sitemap data to avoid `[object Object]` and HTML injection from names, URLs, groups, or error strings.

## TDD and verification

- Added `test_index_includes_site_management_and_crawl_all_controls` before changing the page.
- Red: `py -m pytest tests/test_web.py::test_index_includes_site_management_and_crawl_all_controls -q` failed because `id="site-form"` was absent (1 failed).
- Green: `py -m pytest -q` passed (36 passed in 1.69s).
- `node --check sitemap_monitor/static/app.js` passed.

## Scope

Only `sitemap_monitor/templates/index.html`, `sitemap_monitor/static/app.js`, `sitemap_monitor/static/styles.css`, and `tests/test_web.py` were changed. No commit was made; this workspace is not a Git repository.

## Review fix round 1

- Added a browser-script regression test with intentionally reversed detail response order. It failed before the fix because the older request reset `selectedCrawlId` to `1` after the newer batch `2` had rendered.
- A detail request sequence now prevents superseded responses and errors from changing the selected batch, rows, summary, or CSV link. The history loader also checks its request and selection sequences before automatically opening the latest batch, so a manual selection made during loading wins.
- Focused regression: 1 passed. Full suite: `py -m pytest -q` → 37 passed in 1.81s. `node --check sitemap_monitor/static/app.js` passed.
