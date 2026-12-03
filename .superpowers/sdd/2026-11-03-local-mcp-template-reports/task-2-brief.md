# Task 2: Select recent complete-snapshot candidates by `lastmod`

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- Consume `crawl_url_snapshots` and `SitemapMonitor.normalize_url` from Task 1.
- Produce `SitemapMonitor.get_recent_template_candidates(days: int = 3, now: datetime | None = None) -> dict` returning `candidate_batch_id`, `window_start`, `window_end`, and raw `candidates`.

## Requirements

1. First add failing tests for: latest successful snapshot only per enabled site; a date-only `lastmod` at the 72-hour boundary included after Asia/Shanghai-midnight interpretation. Run `py -m pytest tests/test_sitemap_service.py -k "recent_candidates or lastmod" -v` and record RED output.

2. Add `mcp_candidate_batches(id, created_at, expires_at, window_start, window_end)` and `mcp_candidate_batch_items(batch_id, site_id, normalized_url, crawl_id, url, lastmod)` tables.

3. Implement candidate selection:
   - validate `days` in 1–30; default 3;
   - parse ISO timestamps; date-only `lastmod` means `ZoneInfo("Asia/Shanghai")` 00:00:00;
   - inclusive window `now - timedelta(hours=72)` through `now` for `days=3` (the parameter uses `days * 24` hours);
   - choose max successful crawl ID with snapshots for each enabled site;
   - exclude missing/invalid/out-of-window timestamps;
   - match case-insensitive keyword substrings exactly from: `template`, `templates`, `scenario`, `gallery`, `examples`, `trend`, `trends`;
   - deduplicate by `(site_id, normalized_url)` but return raw source records, never cross-site groups/rankings.

4. Persist the exact result set under a generated opaque candidate batch token with a documented 15-minute expiry. Return raw/normalized URL, site ID/name, crawl ID, lastmod, path group, existing label if any (there will be no tags table yet, so label is null/absent until Task 4), plus `candidate_batch_id`, `window_start`, `window_end`.

5. Add tests for case-insensitive `trend`/`trends`, non-keyword exclusion, invalid/missing lastmod exclusion, normalized duplicate collapse within one site, and result being ungrouped/unranked. Existing crawl behavior must stay unchanged.

6. Run `py -m pytest tests/test_sitemap_service.py -q`; all service tests must pass.

## Constraints

- Preserve existing site CRUD, baseline, seen-URL, new-URL, crawl history, CSV export, and card-order behavior.
- Do not add Agent labels/reports, MCP server, Flask routes, or frontend work in this task.
- This project has no Git repository: do not create commits or use Git.
- Use `apply_patch` for source/test edits.
