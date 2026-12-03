# Task 1: Site-aware SQLite migration and service model

Read this first; it is the full task requirements.

Modify `sitemap_monitor/service.py` and `tests/test_sitemap_service.py`.

Produce site dictionaries with `id`, `name`, `sitemap_url`, `enabled`, `created_at`, and `updated_at`. Implement `list_sites()`, `create_site(name, sitemap_url)`, `update_site(site_id, name, sitemap_url, enabled)`, `delete_site(site_id)`, `crawl_site(site_id)`, and `crawl_all()`; every crawl result must include `site_id`.

Add `sites`; migrate existing `crawls`, `seen_urls`, and `new_url_details` to site-aware storage. Migration must create a `Genematic` site and associate all old rows without losing crawl IDs or detail rows. URL identity must be unique by `(site_id, url)`, so the same URL can be independently tracked by two sites. Existing `crawl()` must remain as a compatibility wrapper targeting Genematic.

Use test-driven development. Add tests for legacy migration preservation and site-isolated URL tracking. Run `py -m pytest tests/test_sitemap_service.py -q` after implementation. Do not touch web/UI files, do not create a Git commit, and do not dispatch subagents.
