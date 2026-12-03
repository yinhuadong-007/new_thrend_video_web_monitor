# Task 5 implementation report

## Status

Complete. Added the controlled local stdio MCP adapter. No Git operations, subagents, network listeners, Flask changes, frontend changes, or README changes were used. All project file edits used `apply_patch`.

## Files changed

- `sitemap_monitor/mcp_server.py` (new)
- `requirements.txt`
- `tests/test_mcp_server.py` (new)
- This report.

## Implementation

`create_mcp_server(database_path: Path | str = "data/monitor.db") -> FastMCP` creates one `SitemapMonitor` and a FastMCP instance named `sitemap-template-monitor`. It does not start a transport, crawl, or fetch anything. It registers exactly these tools:

1. `refresh_sites_if_needed()` forwards to the approved same-named service method.
2. `get_recent_template_candidates(days=3)` forwards to the approved service method.
3. `save_template_report(candidate_batch_id, summary, refresh_summary, labels, items)` forwards the Agent's supplied data unchanged to the approved service method.
4. `list_template_reports()` returns approved service metadata.
5. `get_template_report(report_id)` returns approved service detail, or null for a missing report.

Tool descriptions document the candidate batch lifetime, classification responsibility, permitted labels, exact source authorization fields, consecutive positions, and count/time ordering. Grouping, classification, refreshing, persistence, ranking validation, and all report semantics remain in the service. No `now` override, generic SQL, site edits, arbitrary crawl operation, filesystem tool, or additional tool was exposed.

`main()` parses `--database`, defaulting to `data/monitor.db`, and calls `.run(transport="stdio")`. The module guard is the only automatic startup entry point. There is no transport CLI option, HTTP/SSE app, or listener setup. Launch with:

```text
py -m sitemap_monitor.mcp_server --database data/monitor.db
```

## SDK choice and JSON/error handling

- Added the exact dependency range `mcp>=1,<2`; installed and verified `mcp 1.30.0` on Python 3.14.7. The official Python SDK repository was consulted; its current default branch documents v2, so implementation follows the installed 1.x API as required instead of adopting v2 interfaces.
- Used `mcp.server.fastmcp.FastMCP`, `list_tools()`, and the SDK's `mcp.shared.memory.create_connected_server_and_client_session()` for tests. The SDK accepts a FastMCP instance directly, so project tests do not access its private server or tool manager. In-memory sessions run MCP initialization and tool requests/responses without TCP binding.
- SDK 1.30 serializes plain `dict` return annotations into JSON text content. `list[dict]` and optional `dict` return annotations additionally use structured content with a `{"result": ...}` envelope. Both carry JSON-serializable data; tests decode the SDK-provided representation and check wire payload serialization using `json.dumps(..., allow_nan=False)`. No custom response envelope or duplicated service transformation was added.
- The installed SDK's `Tool.run()` wraps service exceptions as `ToolError("Error executing tool <name>: <message>")`; protocol responses set `isError=true` and retain the original service `ValueError` message. Tested unknown batches and invalid duplicate counts through actual MCP sessions. The adapter does not swallow errors or encode failures as successful reports.
- Used Pydantic's `StrictInt` annotations for `days` and `report_id` to prevent the SDK from coercing Boolean/string inputs into integer service arguments. Range validation stays in the service. Pydantic is already required by MCP; no separate dependency was introduced.

Installing the SDK produced normal pip notices about optional command scripts not being on PATH. This does not affect `py -m ...` execution, and no PATH settings were changed.

## RED/GREEN evidence

Before production implementation, created the exact-five-tools test and ran:

```text
py -m pytest tests/test_mcp_server.py -v
1 failed in 1.74s
```

The expected failure was `ModuleNotFoundError: No module named 'sitemap_monitor.mcp_server'` inside the test body (not a collection failure). This established that the required factory/tool surface was absent.

Added the remaining adapter and round-trip tests before implementation, then ran:

```text
py -m pytest tests/test_mcp_server.py -q
11 failed in 1.77s
```

All eleven failed on the absent MCP module, with no fixture/setup failures.

After implementation, an intermediate run reported `4 failed, 7 passed`: the test decoder incorrectly assumed that every SDK response had structured content. Inspection of registered output schemas and direct SDK call results identified plain dictionaries as JSON text content. Corrected the test decoder to accept both actual SDK representations. Also corrected the fixture's expected existing service `path_group` from `/templates` to `templates`; production service semantics were preserved. These were test/SDK assumptions, not changes to service behavior.

Final focused GREEN:

```text
py -m pytest tests/test_mcp_server.py -v
11 passed in 1.84s
```

## Coverage

- Exact five-tool registration, server name, input schema surface, default three-day candidate window, and JSON-serializable schemas.
- Refresh returns real refreshed/skipped/failed states, skips disabled sites, retries failed sites, and persists real crawl records. Only external sitemap fetching is replaced with deterministic fixture responses.
- Candidate batches use opaque distinct persisted IDs; default and requested one-day windows are preserved, as are raw candidate fields and reusable labels.
- Invalid days `0`, `31`, and `true` produce MCP errors.
- Unknown candidate batches and invalid duplicate counts return clear service messages as MCP tool errors, with no report or label writes.
- Real refresh -> candidate -> save -> reconnect -> list/detail round trip on a temporary SQLite database, including metadata, item order/count, notes, raw sources, reuse Boolean, and missing-report null behavior.
- Default/custom CLI database selection and explicit stdio dispatch. Tests replace only the transport-start method, then verify actual database initialization at the selected path.

## Final verification

```text
py -m pytest tests/test_mcp_server.py tests/test_sitemap_service.py -q
94 passed in 4.51s

py -m pytest -q
120 passed in 6.15s

py -m sitemap_monitor.mcp_server --help
exit 0; displays --database DATABASE
```

All final commands exited 0. No pytest warnings or failures. No TCP/network listener was started by these tests or checks.

## Concerns and limitations

- No blocking concerns found.
- SDK APIs were verified against installed 1.30.0; the requested broad `>=1,<2` requirement was retained. Much older 1.x versions may lack the in-memory test utility or structured output behavior used by the tests; normal fresh installation resolves a current compatible 1.x release.
- Existing service crawl/refresh behavior is synchronous. This adapter intentionally preserves it without adding a job queue, alternate transport, or concurrent-crawl policy.
- No real external sitemap fetch or Codex/Secure MCP Tunnel connection was performed in this scoped task. Tests exercise MCP protocol sessions in memory and verify CLI dispatch to stdio; host/tunnel configuration remains subsequent integration work.
