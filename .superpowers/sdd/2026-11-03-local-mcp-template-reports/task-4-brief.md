# Task 4: Persist labels and validate Agent-authored template reports atomically

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- Consume Task 2 candidate batches.
- Produce `save_template_report(candidate_batch_id: str, summary: str, refresh_summary: list[dict], labels: list[dict], items: list[dict], now: datetime | None = None) -> dict`.
- Produce `list_template_reports() -> list[dict]` and `get_template_report(report_id: int) -> dict | None`.

## Requirements

1. TDD first: add failing tests proving template labels are reused, `generic_tool`/`ignored` URLs are excluded, expired or foreign candidate sources reject without labels/reports, and ranking validation rolls back on failure. Record RED using `py -m pytest tests/test_sitemap_service.py -k "template_report or analysis_tag" -v`.

2. Add additive tables: `url_analysis_tags`, `template_reports`, `template_report_items`, `template_report_sources`. Use the design spec fields: reusable normalized URL labels (`template`, `generic_tool`, `ignored`), timestamps/note/source; report window/summary/refresh summary; ranked item normalized/display URL, duplicate count/latest lastmod/label state/note; source references with site/raw URL/lastmod/snapshot crawl ID. Use foreign keys/cascade-compatible deletes so Task 1 site deletion removes report sources without corrupting other sites' reports.

3. In one `BEGIN IMMEDIATE` transaction, validate unexpired candidate batch and exact persisted batch sources; validate label set; upsert labels; allow report items only for final `template` labels; validate each source site's uniqueness, declared duplicate-site count, and descending `(duplicate_site_count, latest_lastmod)` sort. Insert report/items/sources only after validation. On error, no tags/reports/partial data remain.

4. List/detail must provide report metadata, ordered items, and per-source site name/raw URL/lastmod/crawl ID for Flask/MCP consumers. Same normalized URL counts once per source site, two sites count two. Existing labeled candidates must return label from Task 2 query; generic/ignored candidates are still returned by Task 2 but excluded by Agent's report submission.

5. Add tests for cross-site counts, same-site duplicate rejection/deduplication, tag reuse, generic/ignored exclusion, expired/foreign batches, wrong count/order rejection/rollback, report detail audit sources, and site-deletion source cleanup. Run full service tests.

## Constraints

- Preserve all existing crawl/snapshot/candidate/refresh behavior.
- The Agent determines labels/groups/order; service only validates and persists; do not auto-classify or auto-group.
- Do not add MCP server, Flask routes, or frontend work.
- No Git; use apply_patch.
