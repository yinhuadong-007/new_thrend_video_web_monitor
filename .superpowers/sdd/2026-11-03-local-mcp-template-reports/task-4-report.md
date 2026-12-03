# Task 4 implementation report

## Status

Complete. Implemented the service/database portion of atomic Agent-authored template reports. No MCP server, Flask routes, frontend changes, Git operations, or subagents were used. All file changes were made with `apply_patch`.

## Files changed

- `sitemap_monitor/service.py`
- `tests/test_sitemap_service.py`
- This report.

## Requirements implemented

### Additive storage

Added four tables without replacing existing crawl, snapshot, candidate, refresh, seen-URL, or new-URL data:

- `url_analysis_tags`: unique normalized URL, constrained `template` / `generic_tool` / `ignored` label, note, first/last analysis timestamps, and `agent` source.
- `template_reports`: batch reference, UTC creation timestamp, immutable batch window, `rules_version` (`"1"`), summary, and JSON refresh summary.
- `template_report_items`: report reference, one-based position, normalized/display URL, unique source-site count, latest source lastmod, Boolean label reuse state, and Agent note. Report positions and normalized URLs are independently unique within a report.
- `template_report_sources`: item reference, site, normalized/raw URL, exact source lastmod, and snapshot crawl ID. The primary key permits each site once per item. Foreign keys cascade from report items, sites, and complete snapshots; indexes support site and snapshot cleanup.

Enabled SQLite foreign-key enforcement on service connections. Existing site deletion first removes snapshots; snapshot cascades therefore remove their corresponding report source rows. Other sites' sources, report headers, and stored item ranking remain available. The full existing deletion/migration/crawl tests continue to pass.

### Atomic save and validation

Added `save_template_report(candidate_batch_id, summary, refresh_summary, labels, items, now=None)`.

Within one `BEGIN IMMEDIATE` transaction it:

1. Loads the candidate batch and validates creation/expiry and the persisted window (nonnegative, at most 30 days). Expiry is exclusive: exactly 15 minutes after creation is rejected.
2. Reads the exact persisted candidate source set.
3. Validates label membership in that batch, normalized/unique label URLs, accepted label values, and textual notes.
4. Upserts labels, preserving `first_analyzed_at` and updating `last_analyzed_at`, note, label, and source. Later errors roll these changes back.
5. Validates unique report URLs, consecutive one-based positions, and final `template` labels.
6. Requires exact source membership across `site_id`, `normalized_url`, `crawl_id`, `url`, and `lastmod`, and verifies that the site/snapshot source still exists. Each item's sources must include all persisted batch sources for that normalized URL; dropping a site to understate its count is rejected.
7. Rejects repeated source sites, incorrect duplicate counts, incorrect latest lastmod, descending-count violations, and descending-lastmod violations on equal counts. Date parsing reuses Task 2's UTC/Shanghai interpretation.
8. Derives `label_reused` from the previously persisted `template` label, validates it if supplied, then inserts report/items/sources only after every item passes validation.
9. Reads the saved detail in the transaction, then commits. Any validation or database insert error rolls back labels and all report tables together.

The service never classifies URLs, chooses groups, adds report items, or sorts the Agent's submission. Generic/ignored tags are persisted and returned in candidate queries, but cannot appear as report items. Empty reports are supported.

### Consumer interfaces

`labels` entries:

```json
{
  "normalized_url": "https://example.com/templates/shared",
  "label": "template",
  "analysis_note": "Optional Agent explanation"
}
```

`items` entries:

```json
{
  "position": 1,
  "normalized_url": "https://example.com/templates/shared",
  "display_url": "https://example.com/templates/shared",
  "duplicate_site_count": 1,
  "latest_lastmod": "2026-11-02T12:00:00Z",
  "analysis_note": "Optional Agent explanation",
  "sources": [
    {
      "site_id": 1,
      "normalized_url": "https://example.com/templates/shared",
      "crawl_id": 1,
      "url": "https://EXAMPLE.com/templates/shared/?utm_source=mail#top",
      "lastmod": "2026-11-02T12:00:00Z"
    }
  ]
}
```

`display_url` defaults to the normalized URL; item/label notes default to an empty string. `label_reused` may be omitted; if supplied it must agree with the service's derived Boolean. Source dictionaries may carry additional candidate metadata, but the five authorization fields above must match exactly.

`save_template_report` returns the complete report detail. Added:

- `list_template_reports()`: metadata records ordered by creation time descending, then ID descending, each including `id`, `candidate_batch_id`, `created_at`, window, `rules_version`, summary, decoded refresh summary, and `item_count`.
- `get_template_report(report_id)`: the same metadata plus position-ordered `items`; missing ID returns `None`. Items include IDs, stored ranking, normalized/display URL, note, Boolean reuse state, and sources with `site_id`, current `site_name`, normalized/raw URL, lastmod, snapshot crawl ID, and snapshot `captured_at`.

Candidate queries now join reusable URL tags. Tagged candidates remain present, with their label, so the Agent can directly reuse templates and exclude generic/ignored URLs.

## TDD evidence

Added the behavioral tests before any implementation. The first run used the exact requested command:

```text
py -m pytest tests/test_sitemap_service.py -k "template_report or analysis_tag" -v
```

RED result: **27 failed, 56 deselected**. All 27 failures were the expected missing `SitemapMonitor.save_template_report` API (`AttributeError`), demonstrating the new feature was absent; no fixture/setup failures occurred.

After implementation, the same command returned **27 passed, 56 deselected**.

New test coverage includes:

- Normalized duplicates in one sitemap count once, while identical normalized URLs from two sites count twice.
- Three-item count-first/time-second ordering and detailed report/source persistence across reopening the database.
- Template reuse and candidate visibility of all three labels; preserved first analysis timestamp and updated last timestamp/note/source.
- Generic/ignored report item rejection with no writes.
- Unknown/expired batch, foreign site, altered raw URL, altered lastmod, altered crawl ID, and altered normalized source URL rejection with no writes.
- Repeated source site, incorrect duplicate count, incorrect latest lastmod, older-first time ordering, lower-count-first ordering, duplicate position, duplicate report URL, and omitted source-site rejection with no writes.
- Invalid/foreign/duplicate/unnormalized/missing labels.
- A real SQLite insert-abort trigger after label updates/report/item insertion, proving transaction rollback restores an existing label and removes all attempted new tags/report rows.
- Site deletion removes only that site's report sources while another report remains unchanged; `PRAGMA foreign_key_check` is clean.
- Deleted candidate source rejection and successful empty report persistence.

## Final verification

```text
py -m pytest tests/test_sitemap_service.py -q
83 passed in 3.76s

py -m pytest -q
109 passed in 5.62s
```

Both commands exited 0 with no warnings or failures. Full project verification includes the existing web tests; no implementation outside this service task was required.

## Concerns and intentional semantics

- No blocking concerns found.
- Site deletion removes audit sources but intentionally preserves the saved report item's original count, latest lastmod, and rank as historical conclusions. A detail response can therefore contain fewer remaining source rows than its original duplicate count after deletion. Other sites' reports are not altered.
- Source site names are read from current site configuration; raw URLs, lastmod, crawl IDs, and captured times remain snapshot-backed.
- Candidate batches are reusable until expiry and are not consumed by save. No batch retention/cleanup policy was added; this task did not request one.
- The service requires all candidate sources for a submitted normalized URL and consecutive one-based positions. These validation rules were communicated to the parent for subsequent MCP/UI consumers.
