# Task 3 re-review package — fix round 1

## Scope

Re-review only Task 3's two prior Important findings:

1. `POST`/`PATCH /api/sites` rejects invalid HTTP(S) port authorities.
2. Legacy `/api/crawls` aliases stay bound to the migrated Genematic data after that site is renamed, including after application restart.

## Evidence

- Implementer report: `task-3-report.md`
- Implementation: `sitemap_monitor/web.py`
- Regression tests: `tests/test_web.py`
- Implementer reports: `py -m pytest tests/test_web.py -q` → 17 passed; `py -m pytest -q` → 35 passed.

The project is not a Git repository, so no diff is available. Review the current files against the Task 3 brief and the two findings above. Assess whether the persisted legacy identity is compatible with existing databases and whether the validation is consistently applied. Report only Critical, Important, or Minor findings with concrete file/line references; state PASS if none.
