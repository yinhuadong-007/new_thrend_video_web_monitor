# Task 3: Refresh only sites missing a successful crawl today

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- Produce `SitemapMonitor.refresh_sites_if_needed(now: datetime | None = None) -> list[dict]`.
- Consume existing `crawl_site(site_id: int) -> dict`, site card order, and crawl records.

## Requirements

1. Add failing tests first. A successful crawl finished today (Asia/Shanghai day) is returned as `{"site_id": id, "status": "skipped"}`; a stale site is crawled and returns `status: "refreshed"` plus an integer `crawl_id`; a site with only a failed crawl today must be retried. Run `py -m pytest tests/test_sitemap_service.py -k "refresh_sites" -v` and record RED.

2. Implement the method in user card order. For every enabled site, check Shanghai calendar-day boundaries against `crawls.finished_at`. If it has a successful finished crawl today, skip it. Otherwise call existing `crawl_site` exactly once, returning `refreshed` with crawl ID/status on success, or `failed` with the existing error message on failure.

3. A failure must never count as a today-successful crawl. Do not change `crawl_all`, manual individual crawl, baseline behavior, or legacy endpoints.

4. Add tests for a success immediately before Shanghai midnight requiring next-day refresh; disabled sites must make no fetch/crawl result. Run `py -m pytest tests/test_sitemap_service.py -q` and record green result.

## Constraints

- Preserve Task 1 snapshot writes and Task 2 candidate batches unchanged.
- Use `Asia/Shanghai`; do not rely on machine-local time zone.
- Do not add labels/reports, MCP, Flask routes, or frontend work.
- This project has no Git repository: do not create commits or use Git.
- Use `apply_patch` for source/test edits.
