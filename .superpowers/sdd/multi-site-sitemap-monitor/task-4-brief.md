# Task 4 brief — Multi-site dashboard and website controls

Implement Task 4 from `docs/superpowers/plans/2026-09-23-multi-site-sitemap-monitor.md` exactly in the current non-Git workspace.

## Scope

- Modify only `sitemap_monitor/templates/index.html`, `sitemap_monitor/static/app.js`, `sitemap_monitor/static/styles.css`, and `tests/test_web.py` unless a directly-required small adjustment is unavoidable.
- Use test-driven development: add the specified failing page-control test first, run it, then implement.
- Build a nontechnical Chinese interface:
  - Site form: name + sitemap URL.
  - Cards for every configured site, each with status/counts and select, crawl, edit, enable/disable, delete actions.
  - Crawl-all button.
  - `window.confirm` immediately before deletion.
  - Per-selected-site history, filter, details, and CSV export using Task 3 APIs only.
  - Reset filters on site change; after crawl-all refresh site data and select first completed site.
  - Keep existing mobile table horizontal-overflow behavior and add responsive cards/form styling.
- Preserve the earlier fixes: never render objects as `[object Object]`; errors need clear user-facing text; buttons lock while their corresponding crawl runs.
- Do not alter service/API implementation or use external libraries.

## Acceptance checks

- `GET /` contains `site-form`, `site-name`, `site-sitemap-url`, `crawl-all-button`, and `site-cards` IDs.
- Existing history/detail/filter/export usage remains scoped to the selected site.
- Run `py -m pytest -q` and report outcome.
- Append a clear summary and TDD/test results to `task-4-report.md`.

No commits: the project is not a Git repository.
