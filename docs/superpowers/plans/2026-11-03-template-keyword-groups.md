# Template Keyword Groups Implementation Plan

> 历史设计或实施记录：保留当时方案，不代表现行工作流。当前规则请参阅 [模板分析工作流程](../../template-analysis-workflow.md)。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Persist one canonical keyword name per template and show report items grouped by keyword across sites and languages.

**Architecture:** Extend the existing SQLite report item and reusable URL tag records. The service validates names, derives safe defaults for legacy rows, and returns grouped report data. The read-only UI renders groups with nested templates and sources.

**Tech Stack:** Python, SQLite, Flask, vanilla JavaScript, pytest.

**Spec:** `docs/superpowers/specs/2026-11-03-template-keyword-groups-design.md`

## Global Constraints

- Keep existing report and crawl history intact.
- Count distinct source site IDs per keyword group.
- Preserve every URL and source in a group.
- Old reports remain readable.

## Review Focus

- Multilingual URLs from one site do not inflate site count.
- Cross-site aliases can share one keyword.
- Unrelated near matches remain separate.
- Invalid keyword names roll back report writes.
- Legacy reports remain readable after migration.

---

### Task 1: Persist keyword labels

**Files:** `sitemap_monitor/service.py`, `sitemap_monitor/mcp_server.py`, `tests/test_sitemap_service.py`, `tests/test_mcp_server.py`

- [ ] Add failing tests for keyword persistence, cross-site reuse, invalid name rollback, and legacy defaults.
- [ ] Run focused tests and confirm expected failures.
- [ ] Add schema migration, save validation, update method for existing reports, and MCP exposure.
- [ ] Run focused tests, then full suite.

### Task 2: Group reports and render UI

**Files:** `sitemap_monitor/service.py`, `sitemap_monitor/templates/index.html`, `sitemap_monitor/static/app.js`, `sitemap_monitor/static/styles.css`, `tests/test_web.py`

- [ ] Add failing tests for distinct site counts, group ordering, and nested UI.
- [ ] Run focused tests and confirm expected failures.
- [ ] Return keyword groups from report API and render expandable groups.
- [ ] Run focused tests, then full suite.

### Task 3: Label current report and verify

**Files:** `README.md`, `data/monitor.db`

- [ ] Document the keyword workflow.
- [ ] Label all 604 current report items, curating cross-site aliases and language variants.
- [ ] Verify item coverage, group counts, API response, and browser view.
