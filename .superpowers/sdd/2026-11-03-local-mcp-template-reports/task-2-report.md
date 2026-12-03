# Task 2 implementation report

Status: Complete.

## Behavior delivered

- Added `SitemapMonitor.get_recent_template_candidates(days: int = 3, now: datetime | None = None) -> dict`.
- Accepts integer days 1 through 30; rejects booleans, fractional values, strings, and values outside that range with `ValueError`.
- Selects the maximum successful crawl ID **with snapshot rows** independently for each enabled site. Later failed crawls and historical successes lacking snapshots do not hide the most recent usable snapshot.
- Uses an inclusive UTC interval of `days * 24` hours, defaulting to exactly 72 hours. ISO timestamps honor explicit UTC offsets. Date-only values are interpreted with `ZoneInfo("Asia/Shanghai")` at midnight. Timezone-less ISO datetimes and a timezone-less injected `now` also use Asia/Shanghai rather than the machine's local zone; this policy is documented in the method.
- Excludes missing, malformed, impossible, old, future, and UTC-conversion-overflow lastmod values.
- Matches case-insensitive source-URL substrings from exactly `template`, `templates`, `scenario`, `gallery`, `examples`, `trend`, and `trends`.
- Deduplicates within `(site_id, normalized_url)`, using Task 1 normalization, while retaining source URL, original lastmod, site ID/name, crawl ID, and path group. `label` is explicitly null at this stage.
- Returns a flat, unranked list. Identical normalized URLs from different sites remain separate records.
- Saves every result set, including empty sets, under a random opaque `secrets.token_urlsafe(32)` token. Adds `mcp_candidate_batches(id, created_at, expires_at, window_start, window_end)` and `mcp_candidate_batch_items(batch_id, site_id, normalized_url, crawl_id, url, lastmod)` using additive initialization.
- Batch expiry is documented as 15 minutes and saved as `created_at + 15 minutes`. The injected `now` controls both the window and batch clock. Selection and persistence share one SQLite write transaction so concurrent crawls cannot change the selected set mid-save.

## Changed files

1. `sitemap_monitor/service.py`: candidate selection, lastmod parsing, and two additive batch tables.
2. `tests/test_sitemap_service.py`: 14 candidate-focused cases (including parameterizations), controlled sitemap fixture helper, and supporting imports.
3. `requirements.txt`: added `tzdata>=2026.1` so Windows can resolve the required IANA zone.
4. This report.

All source/test edits used `apply_patch`. No Git commands, commits, or subagents were used. No labels, reports feature, MCP server, Flask routes, frontend, or Task 3 refresh method were added.

## Scope ruling

The first implementation run exposed a missing Windows timezone database. The parent explicitly authorized the necessary dependency change: “Proceed with the minimal `tzdata` runtime dependency addition in requirements.txt and install it only as needed for local verification.” `py -m pip install 'tzdata>=2026.1'` installed `tzdata-2026.6` successfully in the existing local Python used by the requested `py` test commands.

## RED evidence

Before production implementation:

```text
> py -m pytest tests/test_sitemap_service.py -k "recent_candidates or lastmod" -v
platform win32 -- Python 3.14.7, pytest-9.1.1
collected 47 items / 33 deselected / 14 selected

test_recent_candidates_use_latest_successful_snapshot_per_enabled_site FAILED
test_lastmod_date_only_uses_shanghai_midnight_at_inclusive_72_hour_boundary FAILED
test_recent_candidates_match_only_keyword_substrings_and_valid_lastmod FAILED
test_recent_candidates_preserve_raw_records_and_deduplicate_within_each_site FAILED
test_recent_candidates_persist_exact_batch_with_15_minute_expiry FAILED
test_recent_candidates_reject_invalid_days[0] FAILED
test_recent_candidates_reject_invalid_days[-1] FAILED
test_recent_candidates_reject_invalid_days[31] FAILED
test_recent_candidates_reject_invalid_days[1.5] FAILED
test_recent_candidates_reject_invalid_days[3] FAILED
test_recent_candidates_reject_invalid_days[True] FAILED
test_recent_candidates_use_requested_number_of_24_hour_periods[1-0] FAILED
test_recent_candidates_use_requested_number_of_24_hour_periods[2-1] FAILED
test_recent_candidates_use_requested_number_of_24_hour_periods[30-1] FAILED

AttributeError: 'SitemapMonitor' object has no attribute 'get_recent_template_candidates'
14 failed, 33 deselected in 1.24s
exit code 1
```

The missing API was the expected failure, including both required first-test scenarios.

First implementation verification: `4 failed, 10 passed, 33 deselected in 1.12s`, exit 1. All four failures traced to `ZoneInfoNotFoundError: 'No time zone found with key Asia/Shanghai'`, caused by `ModuleNotFoundError: No module named 'tzdata'`. Resolved through the authorized dependency addition, without substituting a fixed UTC offset.

Self-review added extreme valid ISO timestamps to the exclusion fixture before hardening conversion:

```text
> py -m pytest tests/test_sitemap_service.py -k "match_only_keyword" -v
value = '0001-01-01T00:00:00+08:00'
return parsed.astimezone(timezone.utc)
OverflowError: date value out of range
1 failed, 46 deselected in 0.34s
exit code 1
```

The parser now catches UTC conversion overflow and excludes the value. Both underflow and overflow timestamps remain covered.

## Final GREEN evidence

After the final source change:

```text
> py -m pytest tests/test_sitemap_service.py -k "recent_candidates or lastmod" -v
14 passed, 33 deselected in 0.50s
exit code 0

> py -m pytest tests/test_sitemap_service.py -q
47 passed in 1.43s
exit code 0

> py -m pytest -q
73 passed in 3.35s
exit code 0
```

All service and web tests passed with no test warnings. The only non-test notice was pip advertising an available pip update; no pip update was performed.

## Self-review

- Checked every requirement against the implementation and tests. Latest-per-site filtering is independent of site enablement and crawl failure ordering; snapshotless historical successes are skipped.
- Independently checked the 72-hour boundary: `2026-10-31` in Shanghai is `2026-10-30T16:00:00Z`, exactly 72 hours before `2026-11-02T16:00:00Z`. The test includes that boundary and excludes one second earlier and one second after the upper boundary.
- Verified all seven keyword forms, including mixed-case `trend` and `trends`, plus missing/invalid dates and non-keyword exclusions.
- Verified normalized tracking/fragment variants collapse within a site while the same normalized URL from another site remains a separate raw result.
- Verified persisted token uniqueness, exact saved item fields, window metadata, 15-minute expiry, and persistence after reopening the monitor.
- Exact candidate dictionaries and top-level keys prevent accidental grouped/ranked response structures.
- Reviewed transactional writes and additive schema initialization; existing crawl methods and site ordering were not modified. Full service and web regression coverage remains green.

## Concerns / integration notes

No blocking concerns.

- Install the updated requirements on other Windows environments before using date-only candidate selection.
- Expiry is persisted here; enforcing that expiry when consuming batch tokens belongs to the later batch-consuming methods. No batch-consumption API or cleanup scheduler was introduced in Task 2.
- Keyword matching deliberately examines the entire raw URL, consistent with the required substring rule; it does not attempt semantic classification or ranking.
- The returned `label` remains null until Task 4 adds the label storage/read path.
