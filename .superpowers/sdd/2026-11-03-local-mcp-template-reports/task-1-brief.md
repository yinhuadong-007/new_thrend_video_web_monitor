# Task 1: Persist complete successful sitemap snapshots

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- Produce `SitemapMonitor.normalize_url(url: str) -> str`.
- Produce `SitemapMonitor.get_snapshot_urls(crawl_id: int) -> list[dict]` for internal/report-repository use.
- Change `_record_success(crawl_id: int, site_id: int, urls: list[dict]) -> dict` to save each parsed URL into `crawl_url_snapshots` in the existing success transaction.

## Requirements

1. First write focused failing tests:

```python
def test_successful_baseline_persists_every_sitemap_url_in_its_snapshot(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: TWO_URL_SITEMAP)
    crawl = monitor.crawl()
    assert [row["url"] for row in monitor.get_snapshot_urls(crawl["id"])] == [
        "https://genematic.ai/", "https://genematic.ai/templates/one"
    ]

def test_failed_crawl_writes_no_snapshot_rows(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: "not xml")
    assert monitor.crawl()["status"] == "failed"
    assert monitor.get_snapshot_urls(1) == []
```

Run `py -m pytest tests/test_sitemap_service.py -k "snapshot" -v` and record the expected initial failure.

2. Add schema migration for `crawl_url_snapshots(crawl_id, site_id, normalized_url, url, path_group, lastmod, changefreq, priority, captured_at)` with primary key `(crawl_id, site_id, normalized_url)`.

3. Implement URL normalization using `urlsplit`/`urlunsplit`: lowercase host, remove fragment, remove conventional marketing tracking query keys, normalize empty path to `/`, normalize non-root trailing slashes. Insert all successfully parsed URLs before the crawl success update, within the existing transaction; use crawl completion time for `captured_at`.

4. Add `get_snapshot_urls` with stable URL ordering for tests. Failed/non-XML/empty crawls must write no snapshot rows. Existing baseline/new-URL behavior must remain unchanged.

5. Add a migration/reopen test. Add deletion coverage: deleting a site deletes its snapshots. Future `template_report_sources` does not exist yet; do not create report tables in this task.

6. Run `py -m pytest tests/test_sitemap_service.py -q`; all service tests must pass.

## Constraints

- Preserve existing site CRUD, baseline, seen-URL, new-URL, crawl history, CSV export, and card-order behavior.
- This project has no Git repository: do not create commits or use Git.
- Use `apply_patch` for source/test edits.
- Do not create a report/label/candidate-batch table in this task.
