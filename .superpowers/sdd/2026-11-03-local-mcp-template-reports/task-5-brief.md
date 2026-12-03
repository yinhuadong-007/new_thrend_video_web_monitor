# Task 5: Expose controlled operations as local stdio MCP tools

**Files:**
- Create: `sitemap_monitor/mcp_server.py`
- Modify: `requirements.txt`
- Create: `tests/test_mcp_server.py`

**Interfaces:**
- Consume approved `SitemapMonitor` methods: `refresh_sites_if_needed`, `get_recent_template_candidates`, `save_template_report`, `list_template_reports`, `get_template_report`.
- Produce `create_mcp_server(database_path: Path | str = "data/monitor.db") -> FastMCP` and `main() -> None`.
- Register exactly five tools: `refresh_sites_if_needed`, `get_recent_template_candidates`, `save_template_report`, `list_template_reports`, `get_template_report`.

## Requirements

1. Write/record failing test asserting the server registers exactly the five tools. Use the installed SDK's testable API; tests must not bind/listen on TCP.
2. Add `mcp>=1,<2` to requirements. Implement a FastMCP server named `sitemap-template-monitor` and a `--database` CLI option defaulting to `data/monitor.db`.
3. Tool inputs/outputs must remain JSON serializable; propagate service `ValueError` as clear MCP tool errors. Only `main()` starts stdio transport. No generic SQL, site editing, arbitrary crawl, file operation, HTTP listener, or additional tool.
4. Add adapter/round-trip tests with a temp database for refresh output, candidate batch IDs, invalid report rejection, and report retrieval.
5. Run targeted MCP tests plus service tests and the full project test suite. Report RED/GREEN.

## Constraints

- Codex connects local stdio; ChatGPT later uses Secure MCP Tunnel. Never listen on a network port.
- Preserve approved service semantics; MCP must be a thin adapter, not duplicate grouping, labels, validation, or refresh logic.
- No Flask/frontend/README work in this task.
- No Git; use apply_patch and do not dispatch agents.
