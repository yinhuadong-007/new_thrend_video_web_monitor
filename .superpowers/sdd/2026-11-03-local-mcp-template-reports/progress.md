# SDD ledger — plan: docs/superpowers/plans/2026-11-03-local-mcp-template-reports.md

## Workspace and pre-flight

Ruling: the project is not a Git repository (`git rev-parse` fails), so no isolated Git worktree, Git commits, Git diff packages, or Git branch review can be created. Work will proceed in the user-provided project folder with file-based task briefs/reports and test evidence. Cost if wrong: rollback must use ordinary file history/backups rather than Git.

| Tasks / interface | Shared file or contract | Finding | Ruling |
| --- | --- | --- | --- |
| 1 → 2 | `crawl_url_snapshots`, `normalize_url`, `get_snapshot_urls` | Task 2 requires normalized snapshot rows produced by Task 1. | Sequential; complete and review Task 1 first. |
| 1 → 4 | site deletion / snapshot references | Task 1 must account for future report-source references, while Task 4 creates the table. | Task 1 will add defensive cleanup only when the future table exists; Task 4 will ensure foreign-key/cascade-compatible schema. |
| 2 → 4 | candidate batch ID | Task 4 validates the immutable batch produced in Task 2. | Sequential; use 15-minute expiry and persisted batch-item rows. |
| 3 → 5 | daily refresh | MCP tool wraps the service refresh method. | Sequential; no duplicate orchestration in MCP. |
| 4 → 5 → 6 | report read models | MCP and Flask consume the same list/detail repository methods. | Sequential; Flask remains read-only. |
| 1–7 | `service.py` | Several tasks extend a large existing service module. | Preserve existing conventions; reviewers assess each added interface before the next task. |

Ruling: Task 1 deletion coverage will be split safely: it must delete snapshots now; Task 4 will create report-source foreign keys with `ON DELETE CASCADE` so the later table has the required behavior. Cost if wrong: explicit deletion may be added during Task 4 review.

Ruling: Because no Git diff exists, each reviewer will inspect the bounded changed files listed in its task brief plus the implementer report, and may use focused read-only file comparison. Cost if wrong: review coverage is narrower than a commit-based diff package.

## Tasks

- [x] Task 1 — Persist complete successful sitemap snapshots
- [x] Task 2 — Select recent complete-snapshot candidates by `lastmod`
- [x] Task 3 — Refresh only sites missing a successful crawl today
- [x] Task 4 — Persist labels and validate Agent-authored template reports atomically
- [x] Task 5 — Expose controlled operations as local stdio MCP tools
- [x] Task 6 — Add read-only template report APIs and browser view
- [x] Task 7 — Document local operation and perform end-to-end verification

Task 1: complete (no Git commits; independent review clean). Evidence: focused RED, 33 service tests passing, 59 full-suite tests passing; reviewer approved snapshot transaction, normalization, migration, and deletion behavior.

Ruling: Task 2 may add the `tzdata` dependency to `requirements.txt` because this Windows Python installation lacks the IANA time-zone database required by the binding `ZoneInfo("Asia/Shanghai")` rule. Cost if wrong: one small runtime dependency; without it the required time rule cannot run reliably on this platform.

Task 2: complete (no Git commits; independent review clean). Evidence: 14 focused, 47 service, and 73 full-suite tests passing; reviewer approved snapshot selection, time handling, batches, and `tzdata` scope.

Task 3: complete (no Git commits; independent review clean). Evidence: 9 expected RED failures, 56 service and 82 full-suite tests passing; reviewer approved Shanghai day boundaries, retries, ordering, and disabled-site behavior.

Task 4: complete (no Git commits; independent review clean). Evidence: 27 expected RED failures, 83 service and 109 full-suite tests passing; reviewer approved atomic report persistence, validation, labels, ranking, and cleanup.

Task 5: complete (no Git commits; independent review clean). Evidence: 11 MCP tests, 94 MCP+service tests, 120 full-suite tests passing; reviewer approved exact tool surface and stdio-only behavior.

Task 6: complete (no Git commits; independent review clean). Evidence: 4 expected RED failures, 30 web and 124 full-suite tests passing; reviewer approved read-only APIs, isolated UI state, escaping, and stale-response protection.

Task 7: complete (no Git commits; independent review clean). Evidence: 125 tests and isolated stdio/Flask smoke passing; reviewer approved setup/workflow documentation and safe test coverage.

Task 1: fix round 1/5 (P2 addressed — normalized duplicate snapshots retain newest valid `lastmod`; no Git commits). Evidence: focused 30 tests and full suite 131 tests passing. External re-review was unavailable because of an account usage limit; controller performed read-only source/test inspection and reran those tests.
