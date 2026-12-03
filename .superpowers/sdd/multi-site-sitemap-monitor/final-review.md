# Final independent review

Result: FAIL — 2 Important findings; no Critical findings.

## Important: deleting an in-flight site leaves orphan monitoring data

- Files: `sitemap_monitor/static/app.js:89-91`, `sitemap_monitor/service.py:64-69`, `sitemap_monitor/service.py:244-260`.
- The UI leaves Delete enabled while a crawl is downloading. The service removes the site's rows, but the in-flight crawl subsequently inserts into `seen_urls` without checking that the site and crawl still exist. There are no foreign-key constraints to prevent those writes. The final `get_crawl(crawl_id)` returns `None`, producing an internal error rather than a coherent cancellation or rejection.
- Reproduced using a temporary database, a blocking fake fetch and two Flask clients: start `POST /api/sites/1/crawls`, wait for fetch entry, send `DELETE /api/sites/1` (204), then release fetch. Crawl response is 201 with failed status and `unsupported operand type(s) for |: 'NoneType' and 'dict'`; sites count is 0 but `seen_urls` still contains `(1, 'https://example.com/page')`.
- This violates the promised removal of all selected-site data and is reachable through normal controls. Serialize/reject deletion against active crawls or transactionally guard the completion write, including crawl-all; give the user a clear outcome. A UI lock is useful but should not be the only protection for concurrent tabs. Add a deterministic blocked-fetch regression test asserting no orphan rows.

## Important: deleting the last website does not survive restart

- File: `sitemap_monitor/service.py:155-169`.
- Initialization treats an intentionally empty, already-migrated `sites` table as a fresh database and unconditionally inserts an enabled Genematic site. Consequently a deleted configuration silently returns and is included in the next crawl-all.
- Reproduced independently: create app on a temporary database -> `[(1, 'Genematic')]`; delete site 1 -> 204 and sites `[]`; instantiate the app again on the same database -> `[(2, 'Genematic', True)]`.
- Seed only on initial creation/legacy migration, preserving the valid empty state on later starts. Keep any explicitly invoked legacy-crawl restoration behavior separate. Add a restart regression for deleting all websites, and ensure app initialization/legacy identity lookup also handles the empty set.

## Verification

- Read the approved design and plan, service, APIs, frontend, templates/styles, launcher, README and tests.
- `py -m pytest -q`: **38 passed in 1.71s**.
- Ran the two temporary-database probes above; both findings reproduced. The first probe also encountered Windows temporary-directory cleanup failure from still-live SQLite connections after printing its assertions; the reproduction data was confined to a temporary directory. The second probe exited successfully.
- No product code or real monitoring data was modified. No real website requests were made during this review.
