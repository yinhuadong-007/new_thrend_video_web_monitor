# Task 1 report: Persist complete successful sitemap snapshots

Status: complete.

## Implemented behavior

- Added the additive `crawl_url_snapshots` schema migration with columns `crawl_id`, `site_id`, `normalized_url`, `url`, `path_group`, `lastmod`, `changefreq`, `priority`, `captured_at` and primary key `(crawl_id, site_id, normalized_url)`.
- Every successful crawl now persists its complete normalized URL inventory, including baseline and previously seen URLs, in the existing `BEGIN IMMEDIATE` success transaction. Original URL and parsed metadata are retained.
- Snapshot insertion precedes the crawl success update. One completion timestamp supplies both snapshot `captured_at` and crawl `finished_at`. Transaction rollback removes snapshots and seen-URL changes when success cannot be recorded.
- Added `SitemapMonitor.get_snapshot_urls(crawl_id)` returning dictionaries with all snapshot columns, ordered by original URL; absent/historical/failed crawl IDs return an empty list.
- Added `SitemapMonitor.normalize_url(url)` using `urlsplit`/`urlunsplit`: lowercase host, preserve user information and ports, remove fragment, normalize empty/root paths and non-root trailing slashes, and remove case-insensitive `utm_*`, `fbclid`, `gclid`, `dclid`, `msclkid`, `mc_cid`, `mc_eid`, `igshid`, `yclid`, `_ga`, `_gl` query keys. Functional query parameters retain their original encoding, ordering, repeated keys, and blank values.
- Snapshot conflicts use the required normalized key and retain the first parsed entry for equivalent URLs. Existing raw URL baseline/new-URL counting remains unchanged.
- Site deletion now deletes the site's snapshots in the existing deletion transaction. Deletion during a fetch still leaves no orphan rows.
- No report, label, candidate batch, report source, or MCP behavior/tables were created. No Git commands were used.

## Red/green evidence

All commands ran from `D:\A_AI\instagram-genematic-ai` with Python 3.14.7 / pytest 9.1.1.

1. Before editing production code, added snapshot/normalization tests and ran:

   `py -m pytest tests/test_sitemap_service.py -k "snapshot" -v`

   Exit 1: **10 failed, 22 deselected**. All failures were expected missing-interface failures: `get_snapshot_urls` or `normalize_url` did not exist. This included both specifically required baseline and failed-crawl test names.

2. After implementation:

   `py -m pytest tests/test_sitemap_service.py -q`

   Exit 0: **32 passed in 1.19s**.

3. Added further transaction rollback coverage and a failed-index snapshot assertion; reran the required service command:

   `py -m pytest tests/test_sitemap_service.py -q`

   Exit 0: **33 passed in 1.31s**.

4. Ran the complete project suite:

   `py -m pytest -q`

   Exit 0: **59 passed in 4.45s**. No test failures or warnings appeared.

## Files changed

- `sitemap_monitor/service.py`: normalization and snapshot read APIs, additive migration, transactional persistence, deletion cleanup.
- `tests/test_sitemap_service.py`: required baseline/failure tests; metadata/timestamp checks; normalization cases; complete subsequent snapshot and normalization collision coverage; migration/reopen preservation; selective deletion; transaction rollback; expanded invalid/empty/failed-index/deletion-during-fetch coverage.
- `.superpowers/sdd/2026-11-03-local-mcp-template-reports/task-1-report.md`: this report.

## Self-review

- Checked each brief requirement against the implementation and tests.
- Confirmed the success transaction contains seen/new URL writes, snapshot writes, and final status update; the trigger-induced failure test verifies rollback rather than assuming it.
- Reviewed deletion ordering and existing site-deletion race guard; snapshots are removed before crawl/site rows and the existing guard prevents insertion after site deletion.
- Verified migration is idempotent and supports reopening an existing database without fabricating historical complete snapshots or changing baseline/history behavior.
- Checked case-sensitive path/query values, user information, ports, IPv6, duplicate query keys, blank values, fragments, trailing slashes, normalized URL collisions, and stable URL ordering.
- Existing service and full-project tests pass, including site CRUD/order, legacy migration, sitemap indexes, duplicate raw URLs, baseline/new URLs, HTTP routes, and CSV-related behavior exercised by the suite.

## Concerns and deliberate limits

- No blocking concerns identified.
- Historical crawls created before this migration have no complete snapshot; the existing data cannot reliably reconstruct one, so the migration leaves them empty.
- Distinct original URLs that normalize to the same required primary key share one snapshot row, with first parsed URL/metadata retained. Existing crawl counts remain based on raw URLs, so they can exceed normalized snapshot row counts.
- Normalization deliberately does not sort functional query parameters, rewrite paths/case, remove default ports, or infer tracking status for general parameters such as `ref`.

## Review fix, round 1/5: preserve newer metadata for normalized duplicates

The review reproduced a real loss: a stale `/templates/item/` entry preceded a recent `/templates/item` entry, and first-entry conflict handling discarded the recent `lastmod`, excluding a valid candidate. The earlier first-entry metadata policy described above is superseded by this fix.

Before snapshot insertion, `_record_success` now groups entries by normalized URL and selects the complete entry with the newest valid parsed `lastmod`. It reuses `_parse_lastmod`, so comparison uses actual UTC instants with the same Asia/Shanghai interpretation of date-only/timezone-less values as candidate selection. A valid timestamp replaces a missing/invalid timestamp; an older/missing/invalid timestamp cannot replace a newer valid timestamp. Equal timestamps or two unavailable timestamps retain the first entry for stability. URL, path group, lastmod, changefreq, and priority all come from the selected entry. Raw URL discovery/counting and transaction boundaries are unchanged.

Added six regression cases exercising stale-first/recent-second, missing-first/recent-second, invalid-first/recent-second, recent-first/stale-second, offset-aware chronological ordering that differs from lexical ordering, and recent-first/missing-second. Each verifies stored metadata, representative URL, completion timestamp, one candidate returned for the normalized identity on November 3, and unchanged raw total count.

Evidence from `D:\A_AI\instagram-genematic-ai`:

- Red: `py -m pytest tests/test_sitemap_service.py -k snapshot_normalized_duplicates -q` exited 1: **4 failed, 2 passed, 83 deselected**. Failures showed stale, missing, invalid, and chronologically older metadata retained.
- Green focused: the same command exited 0: **6 passed, 83 deselected in 0.37s**.
- Green service: `py -m pytest tests/test_sitemap_service.py -q` exited 0: **89 passed in 3.38s**.
- Green full suite: `py -m pytest -q` exited 0: **131 passed in 6.76s**.

Changed files: `sitemap_monitor/service.py`, `tests/test_sitemap_service.py`, and this report. Self-review checked whole-entry metadata consistency, stable equal-date selection, true chronological comparison, preservation of raw counters, and existing transaction rollback behavior. No blocking concerns. Previously stored snapshots are immutable historical records and are not retroactively repaired; the next successful crawl persists corrected metadata. No Git or subagents were used.
