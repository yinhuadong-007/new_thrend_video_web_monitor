# Task 1 report

## Changes

- Added site records and CRUD methods, site-specific and enabled-site batch crawls, and a Genematic compatibility crawl.
- Migrated legacy crawl, seen-URL, and detail rows to the Genematic site while preserving crawl IDs and detail data.
- Scoped URL identity and baseline detection to each site; crawl results now include `site_id`.
- Added tests for migration preservation, independent URL tracking, enabled-site batch crawling, site updates and deletion, and compatibility crawling after deleting the default site.

## Tests

- `py -m pytest tests/test_sitemap_service.py -q` → `9 passed in 0.37s` (exit 0).
- `py -m pytest -q` → `12 passed in 0.66s` (exit 0).
- New tests were run before implementation and failed for the missing site methods; the default-site deletion test failed before its fix.

## Concerns

None identified within the requested service scope.

## Final review fixes

- A crawl now rechecks the site and crawl row under a SQLite write transaction before saving URLs. If deletion completed during fetch, it returns a clear failed result and saves no monitoring rows. Crawl creation also validates site existence in its write transaction; crawl-all skips sites deleted after listing.
- Initialization seeds Genematic only for a new database or legacy-table migration. An intentionally empty, migrated site list remains empty after restart. The web legacy-site lookup handles that empty state and records the identity when an explicit legacy crawl restores Genematic.
- Regression tests reproduced both findings before the fix: four targeted tests failed (`FFFF`), including an in-flight blocked-fetch deletion and restart with no sites. After the fix, all four passed.
- Final verification: `py -m pytest -q` → `42 passed in 1.98s` (exit 0).
- Remaining concerns: none identified.
