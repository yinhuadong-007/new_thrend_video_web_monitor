# Task 3: Website-management and multi-site crawl APIs

Modify only `sitemap_monitor/web.py` and `tests/test_web.py`.

Add JSON APIs:

- `GET /api/sites`, `POST /api/sites`, `PATCH /api/sites/<site_id>`, `DELETE /api/sites/<site_id>`
- `POST /api/sites/<site_id>/crawls`, `POST /api/crawls/all`
- `GET /api/sites/<site_id>/crawls`, `GET /api/sites/<site_id>/crawls/<crawl_id>`, `GET /api/sites/<site_id>/crawls/<crawl_id>/export.csv`

Validate non-empty website names and absolute HTTP/HTTPS sitemap URLs. Return 400 JSON errors for invalid input and 404 for unknown site/crawl IDs. Site-specific CSV routes must reject crawls from a different site. Keep old `/api/crawls`, `/api/crawls/<id>`, and `/api/crawls/<id>/export.csv` as Genematic compatibility aliases. Test CRUD, validation, disabled-site exclusion from crawl-all, site-specific crawls/history/details/export isolation, and alias preservation.

Use TDD. Run `py -m pytest tests/test_web.py -q` and `py -m pytest -q`. Do not modify service or UI files, do not commit, and do not dispatch subagents. Save a report to `.superpowers/sdd/multi-site-sitemap-monitor/task-3-report.md`.
