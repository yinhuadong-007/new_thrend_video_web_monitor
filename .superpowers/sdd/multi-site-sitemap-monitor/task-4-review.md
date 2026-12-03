# Task 4 review

## Result

Spec: FAIL (one Important interaction defect). Quality: FAIL pending fix.

## Important

1. Rapid history selection can show the wrong batch. `sitemap_monitor/static/app.js:144-151` accepts every completed `selectCrawl` response as long as the site ID still matches. If the user clicks batch A and then batch B for the same site, and B's detail request resolves first, A's slower response later overwrites the summary, rows, active history item, and CSV target. The final display no longer reflects the user's latest selection. `loadHistory` at lines 129-141 can also auto-select the latest record after a same-site manual selection and overwrite it. Track the latest history/detail request or intended crawl ID, and discard responses superseded by a later selection. Add a regression test or browser-level check with intentionally reordered responses.

## Verified

- `py -m pytest -q`: 36 passed.
- `node --check sitemap_monitor/static/app.js`: passed.
- Management, card, single/all crawl, deletion confirmation, site-scoped paths, filter reset, CSV path, HTML escaping, and mobile table overflow are wired as specified in the static review.
- No product code was edited in this review.
