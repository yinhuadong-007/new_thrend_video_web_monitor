# Task 3 report

## Changes

- Added JSON site listing, creation, partial update, and deletion in `sitemap_monitor/web.py`.
- Added non-empty website-name, absolute HTTP/HTTPS sitemap-URL, boolean `enabled`, and JSON-object validation. Invalid input and duplicate names return JSON 400 responses; unknown sites and crawls return JSON 404 responses.
- Added per-site crawl creation, history, detail, and CSV export, plus crawl-all. Site-specific detail and export check crawl ownership.
- Kept `/api/crawls`, `/api/crawls/<id>`, and `/api/crawls/<id>/export.csv` as Genematic-only compatibility aliases. The old POST route still calls the Genematic crawl.
- Added API tests in `tests/test_web.py` for CRUD, validation, disabled-site exclusion, crawl ownership and CSV isolation, and compatibility aliases.

## TDD and verification

1. After adding tests and before implementation, `py -m pytest tests/test_web.py -q` exited 1: **9 failed, 3 passed**. New routes returned 404; tests requiring creation then failed during setup because the route was absent.
2. After implementation, `py -m pytest tests/test_web.py -q` exited 0: **12 passed in 1.30s**.
3. Full suite, `py -m pytest -q`, exited 0: **30 passed in 1.71s**.

## Concerns

- The service has no direct site lookup or site-filtered crawl query, so the web layer currently filters `list_sites()` and `list_crawls()` in memory. This is appropriate for the current scope but may need service support if histories become large.
- `D:\A_AI\instagram-genematic-ai` is not a Git repository (`git status --short` reported `fatal: not a git repository`), so no Git diff or status verification was available. No commit was attempted.

## Review fix round 1

- Port validation now reads the parsed URL's `port` property, which raises `ValueError` for nonnumeric or out-of-range HTTP(S) ports. Both site creation and update return JSON 400 for these values.
- Legacy crawl routes now use a persisted site ID in `legacy_site_identity`, rather than resolving the mutable `Genematic` name. The first binding uses the original seeded site (ID 1), with a name fallback when that ID has been removed. Existing databases are initialized on first opening by this web version. Legacy POST crawls that ID and rebinds only if the original site has been deleted and the service recreates it.
- Added regression coverage for both malformed ports on POST/PATCH and for old list/detail/export/POST aliases after renaming the seeded site and restarting the app.
- TDD red run, `py -m pytest tests/test_web.py -q`, exited 1: **5 failed, 12 passed in 0.94s**. The invalid-port cases returned 201/200, and legacy history was empty after rename.
- Final targeted run, `py -m pytest tests/test_web.py -q`, exited 0: **17 passed in 0.95s**.
- Final full run, `py -m pytest -q`, exited 0: **35 passed in 1.50s**.

Remaining scope note: after a renamed site is reopened, `SitemapMonitor` itself seeds a new site named `Genematic` during initialization. The compatibility aliases remain bound to the original site through the web-layer identity record, so they do not crawl the new row. Removing the service-generated row would require a service-layer change outside Task 3.

## Review fix round 2

- Service-layer scope was expanded to resolve the remaining initialization regression. `SitemapMonitor._initialize_database` now seeds the default Genematic site only when `sites` is empty. When sites already exist, it uses the named Genematic site if present, otherwise the earliest site ID for any legacy schema migration still needing a `site_id`.
- Extended the web regression test to rename the original site, restart the app, assert the site list contains only the original and an intentionally added site, then assert crawl-all fetches exactly those two enabled sites. The test also verifies the legacy aliases remain bound to the original site after restart.
- TDD red run, `py -m pytest tests/test_web.py::test_legacy_aliases_follow_seeded_site_after_rename_and_restart -q`, exited 1: **1 failed in 0.47s**; the restarted site list contained IDs `{1, 2, 3}` instead of `{1, 2}`.
- Targeted green run of the same command exited 0: **1 passed in 0.36s**.
- Full suite, `py -m pytest -q`, exited 0: **35 passed in 1.85s**. This includes the existing fresh-database and legacy-database migration tests.

The round-1 service reseeding concern above is resolved by this change. No UI files were modified and no commit was made.
