# Task 5 report — Documentation and end-to-end verification

## Changes

- Added `test_two_sites_expose_separate_histories_and_new_url_details` to `tests/test_web.py`. It crawls two websites through the real Flask API with controlled Sitemap responses, checks independent first baselines and later new URL counts, verifies each website's history and detail URLs, and rejects cross-site detail access.
- Updated `README.md` in Chinese for startup, website configuration, `urlset` and `sitemapindex`, per-site baselines, single-site and all-site crawling, disabled/failing sites, history/filter/CSV, deletion confirmation and scope, existing Genematic data, and the manual-only schedule.

## TDD and verification

- Initial exact test after writing it: `py -m pytest tests/test_web.py::test_two_sites_expose_separate_histories_and_new_url_details -q` — 1 passed. Tasks 1–4 had already implemented the specified behavior, so no contrived failure was introduced.
- Final exact test: 1 passed.
- Full suite: `py -m pytest -q` — 38 passed.
- No production code changed and no commit was made; this directory is not a Git repository.
