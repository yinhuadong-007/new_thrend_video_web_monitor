# 本地 MCP 模板归并报告 Implementation Plan

> 历史设计或实施记录：保留当时方案，不代表现行工作流。当前规则请参阅 [模板分析工作流程](../../template-analysis-workflow.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a local MCP service that refreshes missing daily sitemap crawls, gives the Agent recent full-sitemap template candidates, and persists Agent-ranked template reports for the Flask UI.

**Architecture:** Successful crawls will additionally persist a complete URL snapshot. A repository layer on `SitemapMonitor` will select each enabled site's latest successful snapshot, apply the 72-hour `lastmod` window, issue a short-lived candidate batch token, and atomically save labels plus Agent-created reports. A stdio MCP wrapper exposes only the refresh/query/report operations; the Flask UI is read-only for stored reports.

**Tech Stack:** Python 3, Flask, SQLite, standard-library XML/URL/date handling, `mcp` Python SDK, vanilla HTML/CSS/JavaScript, pytest.

**Spec:** `docs/superpowers/specs/2026-11-03-local-mcp-template-reports-design.md`

## Global Constraints

- Preserve existing site CRUD, baseline, seen-URL, new-URL, crawl history, CSV export, and card-order behavior.
- Use `Asia/Shanghai` for daily refresh checks and interpret date-only `lastmod` as Shanghai 00:00:00.
- Include URLs only when a parseable `lastmod` lies in the inclusive rolling 72-hour window; use each enabled site's latest successful complete snapshot.
- Template URL keywords are case-insensitive: `template`, `templates`, `scenario`, `gallery`, `examples`, `trend`, `trends`.
- The Agent, not the MCP service, decides labels and cross-site grouping. Only URL-level `generic_tool` and `ignored` labels are excluded.
- Same normalized URL counts once per site; report ranking is duplicate-site count descending, then latest `lastmod` descending.
- Refresh may reuse the existing controlled crawl flow; no MCP operation may arbitrarily alter sites, legacy crawl data, seen URLs, or new-URL records.
- MCP defaults to local stdio and must not listen on a network port. Codex uses local stdio; ChatGPT uses Secure MCP Tunnel.
- This repository has no Git metadata; do not add commit steps or rely on commits as checkpoints.

## Review Focus

- A date-only `lastmod` exactly 72 hours old is included after its required Shanghai-midnight conversion; cover this in Task 2.
- A site with a failed crawl today is retried on the next Agent query while a site with a successful crawl today is skipped; cover this in Task 3.
- A candidate batch token cannot authorize a report source outside its exact candidate set or after expiry; cover this in Task 4.
- Deleting a configured site removes every new snapshot/report-source row that references it, without affecting another site's reports; cover this in Task 1.
- An Agent submission that is tied on duplicate count but ordered with an older `lastmod` first is rejected atomically; cover this in Task 4.

---

## File Structure

- Modify: `sitemap_monitor/service.py` — schema migrations, full snapshot persistence, URL normalization, time-window selection, refresh, candidate-batch validation, labels, reports, and read models.
- Create: `sitemap_monitor/mcp_server.py` — local stdio MCP construction, validated tool input/output adapters, and module entry point.
- Modify: `sitemap_monitor/web.py` — read-only JSON endpoints for template report list/detail.
- Modify: `sitemap_monitor/templates/index.html` — a template-report list and result panel.
- Modify: `sitemap_monitor/static/app.js` — fetch/render/selection state for template reports without changing existing crawl UI state.
- Modify: `sitemap_monitor/static/styles.css` — responsive styling for report list, rank, source badges, and empty states.
- Modify: `tests/test_sitemap_service.py` — persistence, time, refresh, candidate, label, and report transaction tests.
- Modify: `tests/test_web.py` — report API and DOM-contract tests.
- Create: `tests/test_mcp_server.py` — MCP server tool-registration and adapter tests.
- Modify: `requirements.txt` — pin the supported `mcp` major version alongside Flask and pytest.
- Modify: `README.md` — explain reports and local Codex/ChatGPT Secure MCP Tunnel setup.

### Task 1: Persist complete successful sitemap snapshots

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- Produces: `SitemapMonitor.normalize_url(url: str) -> str`.
- Produces: `SitemapMonitor.get_snapshot_urls(crawl_id: int) -> list[dict]` for internal/report-repository use.
- Changes: `_record_success(crawl_id: int, site_id: int, urls: list[dict]) -> dict` to save each parsed URL into `crawl_url_snapshots` in the existing success transaction.

- [ ] **Step 1: Write failing snapshot persistence tests**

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

- [ ] **Step 2: Run the targeted tests to verify they fail**

Run: `py -m pytest tests/test_sitemap_service.py -k "snapshot" -v`

Expected: FAIL because the snapshot table/accessor does not exist.

- [ ] **Step 3: Add the `crawl_url_snapshots` migration and persistence**

Create `crawl_url_snapshots(crawl_id, site_id, normalized_url, url, path_group, lastmod, changefreq, priority, captured_at)` with `PRIMARY KEY (crawl_id, site_id, normalized_url)`. Add `normalize_url` using `urlsplit`/`urlunsplit`: lowercase host, remove fragment, remove conventional tracking query keys, normalize an empty path to `/`, and normalize non-root trailing slashes. Insert all successfully parsed URLs before updating the crawl to success, using its existing transaction and the crawl completion time as `captured_at`.

- [ ] **Step 4: Extend deletion and migration tests**

Add a test that deleting one site deletes its snapshots and only that site's `template_report_sources`; assert another site's snapshot/report sources remain. Keep the existing legacy tables unchanged and ensure a reopened database has the new table.

- [ ] **Step 5: Run service tests**

Run: `py -m pytest tests/test_sitemap_service.py -q`

Expected: PASS.

### Task 2: Select recent complete-snapshot candidates by `lastmod`

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- Consumes: `crawl_url_snapshots` and `SitemapMonitor.normalize_url` from Task 1.
- Produces: `SitemapMonitor.get_recent_template_candidates(days: int = 3, now: datetime | None = None) -> dict` returning `candidate_batch_id`, `window_start`, `window_end`, and raw `candidates`.

- [ ] **Step 1: Write failing time-window and keyword tests**

```python
def test_recent_candidates_use_only_each_sites_latest_successful_snapshot(tmp_path):
    # Seed two successful snapshots for one site; only the later crawl contributes.
    result = monitor.get_recent_template_candidates(now=SHANGHAI_NOW)
    assert {item["url"] for item in result["candidates"]} == {"https://site.test/trends/new"}

def test_date_only_lastmod_is_shanghai_midnight_and_72_hour_boundary_is_inclusive(tmp_path):
    result = monitor.get_recent_template_candidates(days=3, now=SHANGHAI_NOW)
    assert [item["url"] for item in result["candidates"]] == ["https://site.test/templates/boundary"]
```

- [ ] **Step 2: Run targeted candidate tests to verify they fail**

Run: `py -m pytest tests/test_sitemap_service.py -k "recent_candidates or lastmod" -v`

Expected: FAIL because the candidate method and `lastmod` rules do not exist.

- [ ] **Step 3: Implement candidate selection and candidate-batch storage**

Add `mcp_candidate_batches(id, created_at, expires_at, window_start, window_end)` and `mcp_candidate_batch_items(batch_id, site_id, normalized_url, crawl_id, url, lastmod)` tables. Parse ISO datetimes, treating a date-only value as `ZoneInfo("Asia/Shanghai")` midnight; reject invalid/missing timestamps. Select the maximum successful crawl ID for each enabled site that has snapshots, filter inclusively between `now - timedelta(hours=72)` and `now`, apply the exact keyword list, and deduplicate by `(site_id, normalized_url)`. Persist the resulting immutable source set with a generated opaque token and a documented 15-minute expiry.

- [ ] **Step 4: Add exclusion and normalization tests**

Test case-insensitive `trend`/`trends`, a non-keyword URL exclusion, invalid/missing `lastmod` exclusion, and two raw URLs normalizing to one source for a site. Assert the response is raw source rows rather than an already grouped/ranked report.

- [ ] **Step 5: Run service tests**

Run: `py -m pytest tests/test_sitemap_service.py -q`

Expected: PASS.

### Task 3: Refresh only sites missing a successful crawl today

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- Produces: `SitemapMonitor.refresh_sites_if_needed(now: datetime | None = None) -> list[dict]`.
- Consumes: `crawl_site(site_id: int) -> dict` and the existing `sites`/`crawls` schema.

- [ ] **Step 1: Write failing refresh-behavior tests**

```python
def test_refresh_sites_if_needed_skips_today_success_and_crawls_missing_sites(tmp_path):
    results = monitor.refresh_sites_if_needed(now=SHANGHAI_NOW)
    assert results[0] == {"site_id": successful["id"], "status": "skipped"}
    assert results[1]["site_id"] == stale["id"]
    assert results[1]["status"] == "refreshed"
    assert isinstance(results[1]["crawl_id"], int)

def test_refresh_retries_a_site_with_only_a_failed_crawl_today(tmp_path):
    assert monitor.refresh_sites_if_needed(now=SHANGHAI_NOW)[0]["status"] == "refreshed"
```

- [ ] **Step 2: Run refresh tests to verify they fail**

Run: `py -m pytest tests/test_sitemap_service.py -k "refresh_sites" -v`

Expected: FAIL because `refresh_sites_if_needed` does not exist.

- [ ] **Step 3: Implement `refresh_sites_if_needed`**

Use Shanghai calendar-day boundaries against `crawls.finished_at`. For every enabled site in user card order, return `skipped` when it has a successful crawl finished today; otherwise call the existing `crawl_site` once and return `refreshed` plus crawl summary on success or `failed` plus its error on failure. Do not make a failed crawl count as today-successful.

- [ ] **Step 4: Add time-zone/day-boundary and disabled-site tests**

Test a success just before Shanghai midnight does not suppress the next day's refresh, and verify disabled sites produce no fetch/crawl result.

- [ ] **Step 5: Run service tests**

Run: `py -m pytest tests/test_sitemap_service.py -q`

Expected: PASS.

### Task 4: Persist labels and validate Agent-authored template reports atomically

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- Consumes: candidate batch payload from `get_recent_template_candidates` (Task 2).
- Produces: `SitemapMonitor.save_template_report(candidate_batch_id: str, summary: str, refresh_summary: list[dict], labels: list[dict], items: list[dict], now: datetime | None = None) -> dict`.
- Produces: `SitemapMonitor.list_template_reports() -> list[dict]` and `SitemapMonitor.get_template_report(report_id: int) -> dict | None`.

- [ ] **Step 1: Write failing report transaction tests**

```python
def test_report_reuses_template_label_and_excludes_generic_tool_url(tmp_path):
    report = monitor.save_template_report(batch["candidate_batch_id"], "", [], labels, items)
    assert [item["normalized_url"] for item in report["items"]] == [template_url]
    assert monitor.get_recent_template_candidates()["candidates"][1]["label"] == "generic_tool"

def test_report_rejects_expired_or_foreign_candidate_source_without_writing_labels(tmp_path):
    with pytest.raises(ValueError, match="candidate batch"):
        monitor.save_template_report("expired-or-wrong", "", [], labels, items)
    assert monitor.list_template_reports() == []
```

- [ ] **Step 2: Run report tests to verify they fail**

Run: `py -m pytest tests/test_sitemap_service.py -k "template_report or analysis_tag" -v`

Expected: FAIL because report/tag methods and tables do not exist.

- [ ] **Step 3: Implement tag/report tables and atomic save**

Create `url_analysis_tags`, `template_reports`, `template_report_items`, and `template_report_sources` with the fields from the spec and foreign-key-style IDs/indexes appropriate for SQLite. Accept only labels `template`, `generic_tool`, `ignored`. In one `BEGIN IMMEDIATE` transaction validate batch expiry and all sources, upsert labels, reject a report item unless its final label is `template`, verify unique site sources and the declared count, verify the exact duplicate-count/descending-`lastmod` ordering, then insert report/items/sources.

- [ ] **Step 4: Add ranking, reuse, and rollback tests**

Test same-site duplicate sources contribute one count, identical URLs on two sites count two, template labels are returned/reused, generic/ignored URL labels never enter report items, and a tie with an older `lastmod` first raises without any partial tags/reports.

- [ ] **Step 5: Run service tests**

Run: `py -m pytest tests/test_sitemap_service.py -q`

Expected: PASS.

### Task 5: Expose the controlled operations as local stdio MCP tools

**Files:**
- Create: `sitemap_monitor/mcp_server.py`
- Modify: `requirements.txt`
- Create: `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: `SitemapMonitor.refresh_sites_if_needed`, `get_recent_template_candidates`, `save_template_report`, `list_template_reports`, and `get_template_report`.
- Produces: `create_mcp_server(database_path: Path | str = "data/monitor.db") -> FastMCP` and `main() -> None`.
- Tools: `refresh_sites_if_needed`, `get_recent_template_candidates`, `save_template_report`, `list_template_reports`, `get_template_report`.

- [ ] **Step 1: Write failing MCP construction and tool-shape tests**

```python
def test_local_mcp_registers_only_the_five_template_report_tools(tmp_path):
    server = create_mcp_server(tmp_path / "monitor.db")
    assert registered_tool_names(server) == {
        "refresh_sites_if_needed", "get_recent_template_candidates",
        "save_template_report", "list_template_reports", "get_template_report",
    }
```

- [ ] **Step 2: Run MCP tests to verify they fail**

Run: `py -m pytest tests/test_mcp_server.py -v`

Expected: FAIL because `sitemap_monitor.mcp_server` is absent.

- [ ] **Step 3: Add the MCP dependency and stdio adapter**

Add `mcp>=1,<2` to `requirements.txt`. Build a FastMCP server named `sitemap-template-monitor`; adapt tool input/output to JSON-serializable dicts; map repository `ValueError` to clear MCP tool errors. Accept a `--database` CLI option, default to `data/monitor.db`, and call the SDK's stdio run method only in `main`. Do not expose generic SQL, site editing, arbitrary crawls, or file operations.

- [ ] **Step 4: Add round-trip adapter tests**

Invoke the registered Python tool handlers with a temporary database to prove refresh output, candidate batch IDs, invalid report rejection, and report retrieval use the service layer; never start a TCP listener in tests.

- [ ] **Step 5: Run MCP and service tests**

Run: `py -m pytest tests/test_mcp_server.py tests/test_sitemap_service.py -q`

Expected: PASS.

### Task 6: Add read-only template report APIs and browser view

**Files:**
- Modify: `sitemap_monitor/web.py`
- Modify: `sitemap_monitor/templates/index.html`
- Modify: `sitemap_monitor/static/app.js`
- Modify: `sitemap_monitor/static/styles.css`
- Modify: `tests/test_web.py`

**Interfaces:**
- Consumes: `SitemapMonitor.list_template_reports() -> list[dict]`, `SitemapMonitor.get_template_report(report_id: int) -> dict | None`.
- Produces: `GET /api/template-reports` and `GET /api/template-reports/<int:report_id>`.

- [ ] **Step 1: Write failing API and DOM contract tests**

```python
def test_template_report_api_returns_list_and_nested_ranked_sources(tmp_path):
    client = create_app(seed_report_database(tmp_path)).test_client()
    assert client.get("/api/template-reports").status_code == 200
    assert client.get("/api/template-reports/1").json["items"][0]["sources"][0]["site_name"]

def test_index_includes_read_only_template_report_controls(tmp_path):
    page = create_app(tmp_path / "monitor.db").test_client().get("/").get_data(as_text=True)
    assert 'id="template-report-list"' in page
    assert 'id="template-report-rows"' in page
```

- [ ] **Step 2: Run web tests to verify they fail**

Run: `py -m pytest tests/test_web.py -k "template_report" -v`

Expected: FAIL because the routes and DOM IDs do not exist.

- [ ] **Step 3: Add the read-only Flask endpoints**

Return report summaries from `/api/template-reports`; return a single report with ranked items and source-site metadata from `/api/template-reports/<id>`; respond 404 for an unknown report. Do not add POST/PATCH/DELETE report routes to Flask.

- [ ] **Step 4: Build the report panel and client state**

Add a “模板报告” section below site monitoring: list generated time/window/refresh summary/item count, load the newest report after the initial page fetch, render rank, URL, duplicate-site count, latest `lastmod`, and expandable source sites. Render a clear empty state instructing the user to run analysis in ChatGPT/Codex. Keep all existing site selection, crawl filters, and export state isolated from this panel.

- [ ] **Step 5: Add responsive report styles and browser-script tests**

Style report list selection, rank badges, compact sources, and narrow-screen wrapping. Add a Node-backed script test that resolves report responses out of order and asserts the most recently selected report remains rendered.

- [ ] **Step 6: Run web tests**

Run: `py -m pytest tests/test_web.py -q`

Expected: PASS.

### Task 7: Document local operation and perform end-to-end verification

**Files:**
- Modify: `README.md`
- Modify: `tests/test_mcp_server.py`

**Interfaces:**
- Consumes: CLI entry point `py -m sitemap_monitor.mcp_server --database <path>` from Task 5 and report UI/API from Task 6.

- [ ] **Step 1: Write a documentation assertion test**

```python
def test_readme_documents_local_stdio_and_secure_tunnel_setup():
    readme = Path("README.md").read_text(encoding="utf-8")
    assert "sitemap_monitor.mcp_server" in readme
    assert "Secure MCP Tunnel" in readme
```

- [ ] **Step 2: Run the documentation test to verify it fails**

Run: `py -m pytest tests/test_mcp_server.py -k readme -v`

Expected: FAIL because the README lacks MCP setup guidance.

- [ ] **Step 3: Document the Agent workflow and both local connections**

Document the exact stdio command and project-relative database path for Codex, the Secure MCP Tunnel requirement/configuration reference for local ChatGPT, the five tool workflow (refresh → candidates → Agent labels/grouping/sort → save → report lookup), and the `lastmod`/72-hour/URL-level-exclusion rules. State that snapshots begin accumulating from the feature's first successful crawl and that the webpage is read-only for reports.

- [ ] **Step 4: Run the complete automated suite**

Run: `py -m pytest -q`

Expected: PASS with no failures.

- [ ] **Step 5: Perform a manual local smoke test**

Run: `py app.py`

Expected: the existing monitor opens at `http://127.0.0.1:5000`; after a seeded/test MCP report exists, its list/detail is visible in the new panel, while no UI button runs Agent analysis.

## Self-Review

- Spec coverage: Tasks 1–4 implement snapshots, daily refresh, lastmod candidate selection, URL tags, Agent report validation, sorting, and audit sources; Task 5 exposes only the agreed MCP tools; Task 6 implements the read-only website; Task 7 documents Codex/ChatGPT local setup and verifies the full system.
- Step scan: every task starts from an executable failing test, names its exact public interface, specifies a focused implementation, and has a concrete test command. No task relies on an undefined later interface.
- Type consistency: `get_recent_template_candidates` emits `candidate_batch_id`, which Task 4 requires in `save_template_report`, which Task 5 exposes unchanged. `list_template_reports` and `get_template_report` are created in Task 4 before Task 5/6 consume them.
- Review Focus: all five listed user-risk conditions are pinned to Tasks 1–4 with explicit test requirements.
- Proportion: the plan adds seven independently testable deliverables while retaining the existing service/web structure rather than introducing an unnecessary framework or deployment layer.
