# Task 3 re-review — fix round 2

**PASS.** The restart regression is resolved. Database initialization now reuses the existing first site when the original Genematic site has been renamed, creating a seeded site only when the `sites` table is empty (`sitemap_monitor/service.py:155-171`). The legacy API retains the original site ID in `legacy_site_identity` (`sitemap_monitor/web.py:20-37,162-194`), so its history and subsequent crawls remain attached to the renamed site.

The regression test renames the site, restarts the app, asserts that no extra site exists, runs crawl-all, and verifies exactly the two intended sites were fetched (`tests/test_web.py:127-165`). Malformed numeric and out-of-range ports are still rejected by URL validation (`sitemap_monitor/web.py:51-59`) and the create/update tests.

Verification: `py -m pytest tests/test_web.py -q` → **17 passed**; `py -m pytest -q` → **35 passed**. No Critical, Important, or Minor findings in this review scope.
