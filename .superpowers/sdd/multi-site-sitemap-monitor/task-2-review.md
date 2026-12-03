# Task 2 review

## Verdicts

- **Spec compliance: Changes requested.** Index merging, site isolation, enabled-site filtering, and deduplication work for the covered cases. An index child with no valid URLs is accepted when another child supplies URLs, despite the requirement that an invalid child fail that site's crawl before URL persistence.
- **Code quality: Changes requested.** The implementation is straightforward and deduplicates before `_record_success`, but child validation is incomplete. The existing test suite does not cover this case.

## Findings

### Critical

None.

### Important

1. **An empty or wholly invalid child `urlset` does not fail the site crawl.** In `sitemap_monitor/service.py:85-88`, the index branch checks only `child_kind` and appends `child_urls` even when the list is empty. The `if not urls` check at line 98 only rejects the *combined* result. For an index containing a valid child with one URL and an empty second child, the crawl succeeds and persists the first URL. This conflicts with the requirement that any invalid child fail the site before URL persistence. Reject a child with no valid URLs before merging it, and test both an empty `urlset` and one whose `<url>` entries lack usable `<loc>` values alongside a valid sibling.

### Minor

None within Task 2's scope.

## Test evidence

- `py -m pytest tests/test_sitemap_service.py -q`: **16 passed**.
- `py -m pytest -q`: **19 passed**.
- Read-only reproduction with two index children, one valid and one empty: `crawl_site()` returned `success` with `total_urls == 1`. This confirms the gap despite the passing suite.

No project files were changed as part of this review other than this review document.
