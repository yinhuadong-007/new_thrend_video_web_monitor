# Multi-Site Sitemap Monitor Implementation Plan

> 历史设计或实施记录：保留当时方案，不代表现行工作流。当前规则请参阅 [模板分析工作流程](../../template-analysis-workflow.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Allow users to configure multiple sitemap URLs, crawl one or all enabled sites, and inspect daily newly discovered routes independently per site.

**Architecture:** Extend the existing SQLite schema with a `sites` table and a required `site_id` on all monitoring data. Keep sitemap downloading, parsing, baseline detection, and persistence in `SitemapMonitor`; add website-specific Flask APIs and a client-side site selector/dashboard. A SQLite migration preserves existing Genematic rows by attaching them to a generated Genematic site.

**Tech Stack:** Python 3.14, Flask 3, SQLite, standard-library XML/HTTP parser, browser JavaScript/CSS, pytest.

**Spec:** `docs/superpowers/specs/2026-09-23-multi-site-sitemap-monitor-design.md`

## Global Constraints

- Website configuration is always a user-provided name plus a full sitemap URL.
- Sitemap input supports standard `<urlset>` and `<sitemapindex>` XML roots.
- URL baselines, history, CSV export, filters, and errors are isolated by `site_id`.
- Existing monitoring data migrates into a `Genematic` site without data loss.
- A failed site must not prevent other enabled sites from completing in a crawl-all run.
- The repository is not a Git checkout; do not add commit steps.

## Review Focus

- Existing databases with tracked Genematic URLs must retain their counts and URL details after migration.
- Identical URLs from different configured sites must be independently eligible as new.
- A sitemap index with one malformed or inaccessible child must make only that site fail and leave its baseline unchanged.
- Disabled sites must not be included in crawl-all results.
- Deleting a site must require browser confirmation and remove only the chosen site's rows.

---

### Task 1: Site-aware SQLite migration and service model

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- Produces `Site` dictionaries: `{"id": int, "name": str, "sitemap_url": str, "enabled": bool, "created_at": str, "updated_at": str}`.
- Produces `SitemapMonitor.list_sites() -> list[dict]`, `create_site(name, sitemap_url) -> dict`, `update_site(site_id, name, sitemap_url, enabled) -> dict | None`, and `delete_site(site_id) -> bool`.
- Produces `crawl_site(site_id) -> dict` and `crawl_all() -> list[dict]`; every crawl dictionary includes `site_id`.

- [ ] **Step 1: Write failing migration and isolation tests**

```python
def test_existing_rows_are_migrated_to_a_genematic_site(tmp_path):
    legacy = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    legacy.crawl()
    migrated = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    site = migrated.list_sites()[0]
    assert site["name"] == "Genematic"
    assert migrated.list_crawls(site["id"])[0]["total_urls"] == 2


def test_same_url_is_new_once_per_site(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=lambda _: SITEMAP)
    alpha = monitor.create_site("Alpha", "https://alpha.example/sitemap.xml")
    beta = monitor.create_site("Beta", "https://beta.example/sitemap.xml")
    monitor.crawl_site(alpha["id"])
    monitor.crawl_site(beta["id"])
    assert monitor.crawl_site(alpha["id"])["new_urls"] == 0
    assert monitor.crawl_site(beta["id"])["new_urls"] == 0
```

- [ ] **Step 2: Run the new tests and verify they fail**

Run: `py -m pytest tests/test_sitemap_service.py -q`

Expected: FAIL because site-aware migration and site methods do not exist.

- [ ] **Step 3: Implement schema migration and site-scoped queries**

```python
def _migrate_to_site_schema(self, connection: sqlite3.Connection) -> None:
    # Create `sites`; insert Genematic once for a legacy database.
    # Rebuild `seen_urls` with PRIMARY KEY (site_id, url).
    # Add site_id to crawls/new_url_details and populate every legacy row.
    # Preserve crawl IDs so existing detail links remain valid.
```

Add `site_id` to every insert/select in `crawls`, `seen_urls`, and `new_url_details`. Refactor the current `crawl()` logic into `crawl_site(site_id)` so it retrieves the configured sitemap URL and only reads/writes that site's baseline. Keep `crawl()` as a compatibility wrapper that targets the first Genematic site when it exists.

- [ ] **Step 4: Run service tests and verify they pass**

Run: `py -m pytest tests/test_sitemap_service.py -q`

Expected: PASS with migrated rows preserved and URL identity isolated per site.

### Task 2: Sitemap index parsing and resilient crawl-all

**Files:**
- Modify: `sitemap_monitor/service.py`
- Modify: `tests/test_sitemap_service.py`

**Interfaces:**
- `SitemapMonitor._parse_sitemap(payload) -> tuple[str, list[dict] | list[str]]`, where the kind is `"urls"` or `"index"`.
- `SitemapMonitor.crawl_all() -> list[dict]`, ordered by the enabled site list.

- [ ] **Step 1: Write failing parser and partial-failure tests**

```python
def test_sitemap_index_merges_child_sitemaps(tmp_path):
    payloads = {
        "https://site.test/index.xml": INDEX_XML,
        "https://site.test/one.xml": URLSET_ONE,
        "https://site.test/two.xml": URLSET_TWO,
    }
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=payloads.__getitem__)
    site = monitor.create_site("Site", "https://site.test/index.xml")
    assert monitor.crawl_site(site["id"])["total_urls"] == 3


def test_crawl_all_continues_after_one_site_fails(tmp_path):
    monitor = SitemapMonitor(tmp_path / "monitor.db", fetch=fetch_with_one_failure)
    failed = monitor.create_site("Bad", "https://bad.test/sitemap.xml")
    good = monitor.create_site("Good", "https://good.test/sitemap.xml")
    results = monitor.crawl_all()
    assert {result["site_id"] for result in results} == {failed["id"], good["id"]}
    assert next(result for result in results if result["site_id"] == good["id"])["status"] == "success"
```

- [ ] **Step 2: Run the tests and verify they fail**

Run: `py -m pytest tests/test_sitemap_service.py -q`

Expected: FAIL because sitemap-index and crawl-all behavior are absent.

- [ ] **Step 3: Implement recursive index input handling and crawl-all**

Parse either root element in the Sitemap 0.9 namespace. For `sitemapindex`, obtain each child `<loc>`, fetch it through the existing fetch dependency, require a `urlset` child response, and concatenate URLs before database mutation. Make the site batch fail before persistence when any child is invalid. Iterate `list_sites(enabled_only=True)` in `crawl_all`, calling `crawl_site` within its own error boundary so every enabled site returns a result.

- [ ] **Step 4: Run service tests and verify they pass**

Run: `py -m pytest tests/test_sitemap_service.py -q`

Expected: PASS for sitemap indexes, disabled-site exclusion, and independent failures.

### Task 3: Website-management and multi-site crawl APIs

**Files:**
- Modify: `sitemap_monitor/web.py`
- Modify: `tests/test_web.py`

**Interfaces:**
- `GET /api/sites`, `POST /api/sites`, `PATCH /api/sites/<site_id>`, `DELETE /api/sites/<site_id>`.
- `POST /api/sites/<site_id>/crawls`, `POST /api/crawls/all`.
- `GET /api/sites/<site_id>/crawls`, `GET /api/sites/<site_id>/crawls/<crawl_id>`, and `GET /api/sites/<site_id>/crawls/<crawl_id>/export.csv`.

- [ ] **Step 1: Write failing API contract tests**

```python
def test_site_crud_and_crawl_all_endpoints(tmp_path):
    app = create_app(tmp_path / "monitor.db", fetch=fixture_fetch)
    client = app.test_client()
    created = client.post("/api/sites", json={"name": "Example", "sitemap_url": "https://example.test/sitemap.xml"})
    assert created.status_code == 201
    site_id = created.json["id"]
    assert client.patch(f"/api/sites/{site_id}", json={"enabled": False}).json["enabled"] is False
    assert client.post("/api/crawls/all").json == []
    assert client.delete(f"/api/sites/{site_id}").status_code == 204
```

- [ ] **Step 2: Run API tests and verify they fail**

Run: `py -m pytest tests/test_web.py -q`

Expected: FAIL with missing endpoints.

- [ ] **Step 3: Implement validation and Flask routes**

Validate a non-empty name and absolute `http`/`https` sitemap URL before calling service methods; return `400` with `{ "error": "..." }` for invalid input and `404` for unknown IDs. Keep old `/api/crawls` routes as aliases for the migrated Genematic site so existing local links continue to work. Update CSV export to require the crawl's `site_id` to match the route's site ID.

- [ ] **Step 4: Run API tests and verify they pass**

Run: `py -m pytest tests/test_web.py -q`

Expected: PASS for create, update, disabled-site crawl-all exclusion, deletion, and site-isolated export.

### Task 4: Multi-site dashboard and website controls

**Files:**
- Modify: `sitemap_monitor/templates/index.html`
- Modify: `sitemap_monitor/static/app.js`
- Modify: `sitemap_monitor/static/styles.css`
- Modify: `tests/test_web.py`

**Interfaces:**
- Browser state: `selectedSiteId`, `selectedCrawlId`, `currentDetails`.
- UI functions: `loadSites()`, `selectSite(siteId)`, `crawlSite(siteId)`, `crawlAll()`, `renderSiteCards(sites)`, `renderRows(crawl)`.

- [ ] **Step 1: Write a failing page-control test**

```python
def test_index_includes_site_management_and_crawl_all_controls(tmp_path):
    page = create_app(tmp_path / "monitor.db").test_client().get("/").get_data(as_text=True)
    assert 'id="site-form"' in page
    assert 'id="site-name"' in page
    assert 'id="site-sitemap-url"' in page
    assert 'id="crawl-all-button"' in page
    assert 'id="site-cards"' in page
```

- [ ] **Step 2: Run the page test and verify it fails**

Run: `py -m pytest tests/test_web.py::test_index_includes_site_management_and_crawl_all_controls -q`

Expected: FAIL because the single-site template has no website controls.

- [ ] **Step 3: Implement site administration and result views**

Add a website form (name and sitemap URL), a site card area, and an all-sites crawl button. Render one card per site with status, URL count, new URL count, and actions for selecting, crawling, editing, toggling, and deleting. Use `window.confirm` immediately before the DELETE request. After crawl-all, refresh cards and select the first completed site. Scope current history, filtering, details, and CSV link state to `selectedSiteId`; reset filters when changing sites. Add responsive styling for the configuration form and cards without removing the existing mobile table overflow behavior.

- [ ] **Step 4: Run the page test and full test suite**

Run: `py -m pytest -q`

Expected: PASS with all previous single-site behavior still covered.

### Task 5: Documentation and end-to-end verification

**Files:**
- Modify: `README.md`
- Modify: `tests/test_web.py`

**Interfaces:**
- Document the website configuration workflow and expected first-crawl baseline behavior per website.

- [ ] **Step 1: Write a failing end-to-end site-isolation test**

```python
def test_two_sites_expose_separate_histories_and_new_url_details(tmp_path):
    app = create_app(tmp_path / "monitor.db", fetch=fixture_fetch)
    client = app.test_client()
    alpha = client.post("/api/sites", json={"name": "Alpha", "sitemap_url": "https://alpha.test/sitemap.xml"}).json
    beta = client.post("/api/sites", json={"name": "Beta", "sitemap_url": "https://beta.test/sitemap.xml"}).json
    client.post(f"/api/sites/{alpha['id']}/crawls")
    client.post(f"/api/sites/{beta['id']}/crawls")
    assert client.get(f"/api/sites/{alpha['id']}/crawls").json != client.get(f"/api/sites/{beta['id']}/crawls").json
```

- [ ] **Step 2: Run the end-to-end test and verify it fails before completing missing behavior**

Run: `py -m pytest tests/test_web.py::test_two_sites_expose_separate_histories_and_new_url_details -q`

Expected: FAIL until all site-scoped routes and storage queries are complete.

- [ ] **Step 3: Update user documentation**

Explain how to add a site, what counts as a per-site first baseline, how crawl-all treats disabled and failing sites, how to switch website history, and the consequence of deleting a configured website.

- [ ] **Step 4: Run final verification**

Run: `py -m pytest -q`

Expected: PASS with no failures.
